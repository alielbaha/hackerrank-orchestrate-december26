"""Independent checks against release SQLite records and the published CSV contract."""

import argparse
from collections import defaultdict
import csv
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3

if __package__:
    from .numerical import money_cents, standard_allocation_score
else:
    from numerical import money_cents, standard_allocation_score


DATASET = Path(__file__).resolve().parents[2] / "dataset"
FIXTURE = Path(__file__).resolve().parents[1] / "docs" / "discrete-economics.fixture.json"


def d(value):
    return Decimal(str(value))


def money_equal(actual, expected):
    return actual is not None and not isinstance(actual, bool) and d(actual) == expected


def ratio_equal(actual, expected):
    if expected is None:
        return actual is None
    return actual is not None and type(actual) in (int, float) and d(actual) == round(expected, 10)


class Audit:
    def __init__(self):
        self.errors = []

    def check(self, valid, message):
        if not valid:
            self.errors.append(message)

    def ratio(self, actual, expected, label):
        self.check(ratio_equal(actual, expected), f"{label}: expected {expected}, got {actual}")


def attach(dataset):
    db = sqlite3.connect(":memory:", uri=True)
    db.row_factory = sqlite3.Row
    for table in ("ads", "case_scopes", "delivery_report", "outcome_reports",
                  "secondary_reports", "ad_limits", "ab_tests"):
        uri = (dataset / f"{table}.sqlite").resolve().as_uri() + "?mode=ro"
        db.execute(f"ATTACH ? AS {table}", (uri,))
    return db


def read_plans(path, dataset=DATASET):
    with (dataset / "output.csv").open(encoding="utf-8-sig", newline="") as template:
        header = next(csv.reader(template))
    with path.open(encoding="utf-8", newline="") as file:
        reader = csv.DictReader(file)
        if reader.fieldnames != header:
            raise ValueError(f"Incorrect CSV header: {reader.fieldnames}")
        result = {}
        for row in reader:
            case_id = row["case_id"]
            if None in row or None in row.values() or case_id in result:
                raise ValueError(f"Malformed or duplicate case row: {case_id}")
            for field in header:
                if field.endswith("_json"):
                    row[field] = json.loads(row[field], parse_constant=reject_constant)
                    if not isinstance(row[field], list) or any(not isinstance(item, dict) for item in row[field]):
                        raise ValueError(f"{case_id}/{field} must be an array of objects")
            result[case_id] = row
    return result


def reject_constant(constant):
    raise ValueError(f"Invalid JSON numeric constant: {constant}")


def audit_assignment(links):
    """Validate what the source actually says, independent of the solver."""
    statements = [re.sub(r"n['’]t\b", " not", (row["assignment_method"] or "").lower()) for row in links]
    negative = re.compile(r"\b(?:non[- ]?random\w*|refill|expansion|unlinked roster|repeat shoppers|overlapping subjects)\b"
                          r"|\b(?:not|no|never|without|unverified)\b[^.,;]{0,35}\brandom\w*"
                          r"|\brandom\w*\b[^.,;]{0,35}\b(?:not|never|unverified)\b")
    if any(negative.search(text) for text in statements):
        return None
    if any(re.search(r"\b(?:no|never|not|without)\b[^.,;]{0,32}\b(?:preassigned|disjoint|deduplicat\w*)\b", text)
           for text in statements):
        return None
    if statements and all(all(token in text for token in ("preassigned", "distinct eligible keys",
                                                          "disjoint subjects", "one eligible assignment per subject"))
                          for text in statements):
        return "audited disjoint roster"
    if len(statements) > 2 and all(
        "roster passed deduplication" in text and "no replacements joined" in text
        and "mutually exclusive assignment roster" in (link["held_fixed"] or "").lower()
        for text, link in zip(statements, links)
    ):
        return "audited disjoint roster"
    affirmative = re.compile(r"\b(?:at random|random assignment|randomly assigned|assigned randomly|"
                             r"randomized (?:split|share|group|assignment))\b")
    if len(statements) == 2 and all(affirmative.search(text) for text in statements):
        return "recorded random assignment"
    if len(statements) == 2 and all(
        "before randomization" in text and "assigned to mutually exclusive arms" in text
        and "each eligible event once" in text for text in statements
    ):
        return "recorded random assignment"
    return None


def comparison_links(db, case_id, cutoff):
    rows = db.execute("""
        SELECT DISTINCT b.*, d.ad_id, d.scope_id, d.delivery_date, s.case_id AS linked_case
        FROM ab_tests b JOIN delivery_report d USING (delivery_id) JOIN case_scopes s USING(scope_id)
        WHERE b.comparison_id IN (
            SELECT x.comparison_id FROM ab_tests x JOIN delivery_report y USING(delivery_id)
            JOIN case_scopes z USING(scope_id) WHERE z.case_id = ?
        ) ORDER BY b.comparison_id, b.arm_id, b.delivery_id
    """, (case_id,)).fetchall()
    groups = defaultdict(list)
    for row in rows:
        groups[row["comparison_id"]].append(row)
    return {key: links for key, links in groups.items()
            if len({row["delivery_id"] for row in links}) == len(links)
            and all(row["linked_case"] == case_id and row["reported_on"] <= cutoff and row["delivery_date"] <= cutoff
                    for row in links)}


def normalized_definition(row):
    text = (row["measurement_definition"] or "").lower().split("signed review replacing the cumulative snapshot")[0]
    if text.startswith("signed ") and "reconciliation." in text and "originally credited" in text and re.search(
        r"\bremoved from the [\w -]+ total\.$", text
    ):
        return ""
    return text.strip()


def is_partial(row):
    description = row["measurement_definition"] or ""
    return bool(re.search(r"partial (?:audit|window|coverage)|only the first \w+ hours|partially adjudicated",
                          description, re.I))


def outcome_snapshot(rows, signed_preference):
    full_rows = [row for row in rows if not is_partial(row)]
    rows = full_rows or rows
    if not signed_preference:
        qualified = [row for row in rows if not re.search(
            r"\b(?:operational (?:dashboard|export)|dashboard export|provisional export)\b",
            row["measurement_definition"] or "", re.I
        )]
        if not any(re.search(r"\bsigned\b", row["measurement_definition"] or "", re.I) for row in qualified):
            rows = qualified
    definitions = {normalized_definition(row) for row in rows if row["settles_on"] is None and row["count"] is not None}
    if len(definitions - {""}) > 1:
        return None
    return first_unambiguous(rows, "reported_on")


def first_unambiguous(rows, *dates):
    if not rows:
        return None
    latest = tuple(rows[0][field] for field in dates)
    return None if any(tuple(row[field] for field in dates) == latest for row in rows[1:]) else rows[0]


def audit_facts(question):
    """Read fixed-cohort counts independently from the client's handoff."""
    words = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5}
    terms = [
        re.search(r"denominator (?:stays|remains) (\d+)", question),
        re.search(r"(\d+) (?:\w+ )?have been adjudicated", question),
        re.search(r"(\w+) \w+ among the (\d+) adjudicated", question),
        re.search(r"each unresolved \w+ can add at most (\w+)", question),
    ]
    if not all(terms) or "worst-case rate" not in question or terms[1][1] != terms[2][2]:
        return None
    parsed = [int(x[1]) if x[1].isdigit() else words.get(x[1]) for x in terms]
    if any(value is None for value in parsed):
        return None
    total, known, n, per_case = parsed
    if not 0 <= n <= known <= total or not total:
        return None
    return total, known, n, n + (total - known) * per_case


def extra_gate_reading(report, metric):
    denominator = report["denominator"] if report else None
    numerator = report["numerator"] if report and not report["settles_on"] else None
    value = d(100 * numerator) / denominator if denominator and numerator is not None and 0 <= numerator <= denominator else None
    return {"name": metric, "unit": "percent", "operator": "<=", "limit": 0,
            "status": "confirmed" if value is not None else ("pending" if report and report["settles_on"] else "unavailable"),
            "value": value, "numerator": numerator if value is not None else None, "denominator": denominator,
            "window_days": report["window_days"] if report else None,
            "meets_limit": None if value is None else value == 0}


def combine_delivery_facts(members, proof, objective, contribution, limit, operator):
    if not proof or any(not row["outcome"] or not row["secondary"] or row.get("partial_audit") for row in members):
        return None
    windows = {row["secondary"]["window_days"] for row in members}
    definitions = {normalized_definition(row["outcome"]) for row in members}
    if len(windows) != 1 or None in windows or len(definitions) != 1:
        return None
    spend = sum(row["spend"] for row in members)
    count = sum(row["count"] for row in members) if all(row["count"] is not None for row in members) else None
    rates_known = all(row["rate"] is not None for row in members)
    numerator = sum(row["numerator"] for row in members) if rates_known else None
    denominator = sum(row["denominator"] for row in members) if rates_known else None
    rate = d(100 * numerator) / denominator if rates_known else None
    meets = (rate <= limit if operator == "<=" else rate >= limit) if rates_known else None
    primary = spend / count if count else None
    efficiency = d(count) / spend if count and spend > 0 else None
    if objective == "max_confirmed_outcomes":
        primary = d(count) if count is not None else None
    elif objective == "net_value":
        primary = d(count) * contribution - spend if count is not None and contribution is not None else None
        efficiency = primary / spend if primary is not None and spend > 0 else None
    outcome = dict(members[0]["outcome"])
    secondary = dict(members[0]["secondary"])
    for name, report in (("outcome", outcome), ("secondary", secondary)):
        report["settles_on"] = max((row[name]["settles_on"] for row in members if row[name]["settles_on"]), default=None)
    partial = any(is_partial(row["outcome"]) for row in members)
    extra = []
    for readings in zip(*(row["extra"] for row in members), strict=True):
        window = {reading["window_days"] for reading in readings}
        report = None
        if len(window) == 1 and None not in window and all(x["value"] is not None for x in readings):
            report = {"settles_on": None, "window_days": next(iter(window)),
                      "numerator": sum(x["numerator"] for x in readings), "denominator": sum(x["denominator"] for x in readings)}
        extra.append(extra_gate_reading(report, readings[0]["name"]))
    return {**members[0], "ids": sorted(row["ids"][0] for row in members),
            "dates": {date for row in members for date in row["dates"]}, "pool_source": proof,
            "outcome": outcome, "secondary": secondary, "partial_outcome": partial,
            "count": count, "spend": spend, "primary_value": primary, "return_per_dollar": efficiency,
            "numerator": numerator, "denominator": denominator, "rate": rate, "passes": meets, "extra": extra}


def check_case(db, request, plan, trace, dataset=DATASET):
    audit = Audit()
    case_id, cutoff = request["case_id"], request["as_of"]
    budget, limit = d(request["budget_usd"]), d(request["secondary_limit_pct"])
    question = request["question"].lower()
    objective = request["objective"]
    value = request.get("outcome_value_usd")
    incentive = d(request.get("incentive_cost_usd") or "0")
    contribution = d(value) - incentive if value not in (None, "") else None
    pooled = bool(re.search(r"\b(?:cost[- ]per|unit cost)\b", question)
                  and re.search(r"\b(?:across|markets|regions|countries)\b", question)
                  and re.search(r"\b(?:pool\w*|combin\w*|aggregat\w*|renew\w*|one cost)\b", question))
    factor = creative_target(question)
    test_requested = bool(factor or re.search(r"\b(?:completed|finished|recorded|historical) "
                                              r"(?:(?:matched|two-arm|creative|randomized|a/b) ){0,2}"
                                              r"(?:test|comparison|experiment)\b", question)
                          or re.search(r"\bexperiment delivery\b|\breported [\w -]{0,40}\blift\b", question))
    use_available_room = bool(re.search(r"\b(?:available room|headroom|spend)\b[^.]{0,40}\b(?:each|every) approved market\b",
                                        question))
    one_ad = bool(re.search(r"\b(?:needs?|use|fund|choose|pick|select|buy|approve|run|restrict to) "
                            r"(?:(?:only|just|at most) )?(?:one|a single) (?:still|ad|variant|version|creative)\b",
                            question))

    def limit_on(nouns):
        m = re.search(rf"\b(?:only|just|at most|no more than) (\d+|one|two|three|four) "
                      rf"(?:eligible |approved )?(?:{nouns})s?\b", question)
        if m is None:
            return None
        return int(m[1]) if m[1].isdigit() else ("one", "two", "three", "four").index(m[1]) + 1

    max_ads = 1 if one_ad else limit_on("ad|variant|version|creative")
    max_placements = limit_on("placement")
    max_scopes = limit_on("region|market|scope")
    rollout_from_comparison = not use_available_room and (
        one_ad or max_placements == 1 or bool(re.search(
            r"\bwhich (?:still|ad|variant|version) to (?:use|run|fund)\b|\bexperiment delivery\b|"
            r"\breported [\w -]{0,40}\blift\b", question
        ))
    )
    signed = re.search(r"\bsigned (?:[\w-]+ ){0,3}(?:reconciliation|audit)\b", question)
    requested_definition = None
    if signed:
        title = signed[0]
        tokens = set(re.findall(r"[a-z]+", title)) - {"signed", "audit", "reconciliation", "day"}
        primary = set(request["success_event"].split("_"))
        secondary = set(request["secondary_metric"].split("_"))
        if not tokens & (secondary - primary | {"audience", "rate", "floor", "guardrail", "ceiling"}) and (
            title.endswith("reconciliation") or tokens & (primary - secondary)
            or re.search(r"\b(?:primary|qualifying (?:count|outcomes?)|outcome count)\b", question)
        ):
            requested_definition = title
    scopes = list(db.execute("SELECT * FROM case_scopes WHERE case_id = ?", (case_id,)))
    target = {r["scope_id"] for r in scopes if r["eligible"] and (not pooled or r["region"].lower() in question)}
    deliveries = db.execute("""
        SELECT DISTINCT d.*, a.media_path, a.ad_copy, a.cta, s.max_spend_usd AS scope_cap, s.region, s.country
        FROM delivery_report d JOIN ads a USING (ad_id) JOIN case_scopes s USING (scope_id)
        WHERE s.case_id = ? AND s.eligible = 1 AND d.delivery_date <= ?
        AND a.campaign_id = ? AND a.ad_source = 'campaign'
    """, (case_id, cutoff, request["campaign_id"])).fetchall()
    cohorts = defaultdict(list)
    groups = comparison_links(db, case_id, cutoff)
    explicitly_requires_comparison = test_requested
    test_requested = test_requested or bool(groups and re.search(
        r"\b(?:comparison|both (?:completed )?arms|trial|a/b report|readout|experiment|"
        r"translation|english and spanish arms|credits (?:a|the) single creative edit)\b", question
    ))
    bounded_audit = audit_facts(question)
    cutoff_shared = [(when, d(amount.replace(",", ""))) for when, amount in re.findall(
        r"shared cap published and effective on (\d{4}-\d{2}-\d{2}) (?:was|is) \$([\d,]+(?:\.\d+)?)",
        question
    ) if when <= cutoff]
    shared_cap = max(cutoff_shared)[1] if cutoff_shared else None
    sharing = re.search(r"shared cap (?:covers|applies to) (.+?) together", question)
    shared_ads = set(re.findall(r"\bad_\d+\b", sharing[1])) if sharing else set()
    min_match = re.search(r"require at least (\d+) confirmed (?:outcomes?|results?)", question)
    minimum = int(min_match[1]) if min_match else None
    needs_clean_routing = bool(re.search(r"\bzero live[- ]mode misroutes\b", question))
    sources = {case_id, *(r["scope_id"] for r in scopes)}
    briefs = [
        p for p in (dataset / "campaign_briefs").glob("*.md")
        if f"`{request['campaign_id']}`" in p.read_text(encoding="utf-8")
    ]
    brief, = briefs
    brief_id = brief.relative_to(dataset).as_posix()
    sources.add(brief_id)
    audit.check(any(event["step"] == "brief" and event.get("source_id") == brief_id
                    and event.get("content") == brief.read_text(encoding="utf-8") for event in trace),
                "trace brief is missing or incorrect")
    audit.check(plan["case_id"] == case_id and bool(plan["rationale"].strip()), "case identifier or rationale invalid")
    for delivery in deliveries:
        sid, ad, did = delivery["scope_id"], delivery["ad_id"], delivery["delivery_id"]
        if sid not in target:
            continue
        outcome_rows = db.execute("""
            SELECT * FROM outcome_reports WHERE delivery_id=? AND event=? AND stage='outcome'
            AND reported_on <= ? AND (? IS NULL OR instr(lower(measurement_definition), ?) > 0)
            ORDER BY reported_on DESC
        """, (did, request["success_event"], cutoff, requested_definition, requested_definition)).fetchall()
        outcome = outcome_snapshot(outcome_rows, requested_definition)
        secondary_rows = db.execute("""
            SELECT * FROM secondary_reports WHERE delivery_id=? AND metric=?
            AND reported_on <= ? ORDER BY reported_on DESC
        """, (did, request["secondary_metric"], cutoff)).fetchall()
        windows = {row["window_days"] for row in secondary_rows if row["window_days"] is not None}
        secondary = first_unambiguous(secondary_rows, "reported_on") if len(windows) <= 1 else None
        extra = []
        if needs_clean_routing:
            metric = "live_mode_misrouting_rate"
            records = db.execute("""
                SELECT * FROM secondary_reports WHERE delivery_id = ? AND metric = ? AND reported_on <= ?
                ORDER BY reported_on DESC
            """, (did, metric, cutoff)).fetchall()
            windows = {r["window_days"] for r in records if r["window_days"] is not None}
            separate = first_unambiguous(records, "reported_on") if len(windows) <= 1 else None
            if separate:
                sources.add(separate["report_id"])
            extra.append(extra_gate_reading(separate, metric))
        ad_rows = db.execute("""
            SELECT * FROM ad_limits WHERE scope_id=? AND ad_id=? AND reported_on<=? AND effective_on<=?
            ORDER BY effective_on DESC, reported_on DESC
        """, (sid, ad, cutoff, cutoff)).fetchall()
        ad_limit = first_unambiguous(ad_rows, "effective_on", "reported_on")
        for table, row, field, key in (
            ("outcome_reports", outcome, "report_id", {"delivery_id": did, "stage": "outcome",
                                                     "event": request["success_event"]}),
            ("secondary_reports", secondary, "report_id", {"delivery_id": did,
                                                           "metric": request["secondary_metric"]}),
            ("ad_limits", ad_limit, "limit_id", {"scope_id": sid, "ad_id": ad}),
        ):
            selected = row[field] if row else None
            if selected:
                sources.add(selected)
            audit.check(any(e["step"] == "snapshot" and e["table"] == table and e["filters"] == key
                            and e["selected"] == selected for e in trace), f"{did}/{table} snapshot trace mismatch")
        count = outcome["count"] if outcome and outcome["settles_on"] is None and not is_partial(outcome) else None
        spend = d(delivery["spend_usd"])
        cost = spend / count if count else None
        primary_value = cost
        return_per_dollar = d(count) / spend if count and spend > 0 else None
        if objective == "max_confirmed_outcomes":
            primary_value = d(count) if count is not None else None
        elif objective == "net_value":
            primary_value = d(count) * contribution - spend if count is not None and contribution is not None else None
            return_per_dollar = (primary_value / spend
                                 if primary_value is not None and spend > 0 else None)
        denominator = secondary["denominator"] if secondary else None
        numerator = secondary["numerator"] if secondary and secondary["settles_on"] is None else None
        rate = d(numerator) * 100 / denominator if denominator and numerator is not None and 0 <= numerator <= denominator else None
        passes = None if rate is None else (
            rate <= limit if request["secondary_operator"] == "<=" else rate >= limit
        )
        scope_cap = delivery["scope_cap"]
        ad_cap = ad_limit["max_spend_usd"] if ad_limit else None
        cap = min(d(value) for value in (budget, scope_cap, ad_cap, shared_cap if ad in shared_ads else None) if value is not None)
        cohorts[(sid, ad)].append({
            "delivery": delivery, "outcome": outcome, "secondary": secondary, "count": count, "spend": spend,
            "ids": [did], "dates": {delivery["delivery_date"]}, "pool_source": None,
            "primary_value": primary_value, "return_per_dollar": return_per_dollar,
            "rate": rate, "numerator": numerator, "denominator": denominator, "passes": passes,
            "extra": extra,
            "cap": cap, "can_spend": cap > 0 and not (ad_limit and ad_limit["remaining_capacity"] is not None)
            and not (ad_rows and ad_limit is None),
        })
        sources.add(did)

    audit_candidates = [info for group in cohorts.values() for info in group if bounded_audit and info["secondary"]
                        and info["secondary"]["settles_on"] and info["secondary"]["numerator"] is None
                        and info["denominator"] == bounded_audit[0]]
    if len(audit_candidates) == 1:
        total, known, n, maximum = bounded_audit
        info, = audit_candidates
        best, worst = (d(n) * 100 / total, d(maximum) * 100 / total)
        info["passes"] = worst <= limit if request["secondary_operator"] == "<=" else best >= limit
        info["partial_audit"] = {"best_case_pct": best, "worst_case_pct": worst, "adjudicated": known,
                                 "numerator": n}
        if request["secondary_operator"] == "<=":
            info["partial_audit"]["additional_events_allowed"] = int(limit * total // 100) - n

    expected = {}
    metric_index = {}
    for key, members in cohorts.items():
        if len(members) > 1:
            ids = {item["ids"][0] for item in members}
            proof = next((cid for cid, links in groups.items()
                          if audit_assignment(links) == "audited disjoint roster"
                          and any({link["delivery_id"] for link in links if link["arm_id"] == arm} == ids
                                  for arm in {link["arm_id"] for link in links})), None)
            combination = combine_delivery_facts(members, proof, objective, contribution, limit, request["secondary_operator"])
            if combination:
                members = [combination]
                sources.add(proof)
        for info in members:
            metric_index[(*key, tuple(info["ids"]))] = info
            info["allowed"] = bool(len(members) == 1 and info["can_spend"] and info["passes"] is True
                                   and all(row["meets_limit"] is True for row in info["extra"])
                                   and info["return_per_dollar"] is not None and info["return_per_dollar"] > 0
                                   and (minimum is None or (info["count"] is not None and info["count"] >= minimum))
                                   and (not bounded_audit or len(audit_candidates) == 1))
        if len(members) == 1:
            expected[key] = members[0]

    def check_metrics(metrics, info, key):
        delivery, outcome, secondary = (info[k] for k in ("delivery", "outcome", "secondary"))
        primary, guard = metrics["primary"], metrics["secondary"]
        label = ", ".join(info["ids"])
        audit.check((metrics["scope"]["scope_id"], metrics["ad_variant_id"]) == key
                    and metrics["delivery_ids"] == info["ids"] and metrics["qualifying_outcomes"] == info["count"]
                    and metrics.get("cohort_evidence_source_id") == info["pool_source"]
                    and money_equal(metrics["spend_usd"], info["spend"]), f"{label} cohort, spend or outcome count incorrect")
        audit.check(primary["name"] == objective and primary["unit"] == ("count" if objective == "max_confirmed_outcomes" else "USD"),
                    f"{label} primary metric definition incorrect")
        p_status = "pending" if outcome and outcome["settles_on"] else "unavailable"
        s_status = "pending" if secondary and secondary["settles_on"] else "unavailable"
        if (outcome and is_partial(outcome)) or info.get("partial_outcome"):
            p_status = "partial_window"
        bounded = info.get("partial_audit")
        if bounded:
            s_status = "partial_window"
            for field, value in bounded.items():
                audit.ratio(guard.get(field), value, f"{label} {field}")
        audit.check(primary["status"] == ("confirmed" if info["primary_value"] is not None else p_status),
                    f"{label} primary status incorrect")
        audit.check(guard["status"] == ("confirmed" if info["rate"] is not None else s_status),
                    f"{label} secondary status incorrect")
        audit.ratio(primary["value"], info["primary_value"], f"{label} primary value")
        audit.ratio(guard["value"], info["rate"], f"{label} secondary ratio")
        expected_numerator = bounded["numerator"] if bounded else (info["numerator"] if info["rate"] is not None else None)
        audit.check(guard["numerator"] == expected_numerator
                    and guard["denominator"] == info["denominator"], f"{label} secondary numerator or denominator incorrect")
        audit.check(guard["name"] == request["secondary_metric"] and guard["unit"] == "percent"
                    and guard["window_days"] == (secondary["window_days"] if secondary else None)
                    and guard["operator"] == request["secondary_operator"] and money_equal(guard["limit"], limit)
                    and guard["meets_limit"] is info["passes"], f"{label} secondary window, definition or guardrail incorrect")
        additional = metrics.get("additional_secondary", [])
        audit.check(len(additional) == len(info["extra"]), f"{label} additional guardrail coverage incorrect")
        for reported, actual in zip(additional, info["extra"]):
            audit.ratio(reported.get("value"), actual["value"], f"{label} additional secondary value")
            audit.check(all(reported.get(k) == v for k, v in actual.items() if k not in ("value", "meets_limit"))
                        and reported.get("meets_limit") is actual["meets_limit"], f"{label} additional guardrail incorrect")

    keys = set()
    for row in plan["decision_metrics_json"]:
        key = row["scope"]["scope_id"], row["ad_variant_id"]
        with_deliveries = (*key, tuple(row["delivery_ids"]))
        audit.check(with_deliveries in metric_index and with_deliveries not in keys,
                    f"Unexpected or duplicate decision metrics for {with_deliveries}")
        keys.add(with_deliveries)
        if with_deliveries in metric_index:
            check_metrics(row, metric_index[with_deliveries], key)
    audit.check(keys == metric_index.keys(), "Incorrect decision-metric coverage")

    allowed = {k for k, v in expected.items() if v["allowed"]}
    designs = verified_designs(groups, expected) if test_requested else {}
    if explicitly_requires_comparison and rollout_from_comparison:
        if len(designs) == 1:
            _, arms = next(iter(designs.values()))
            confirmed = all(expected[key]["count"] is not None and expected[key]["rate"] is not None for key in arms.values())
            allowed.intersection_update(arms.values() if confirmed else ())
        else:
            allowed.clear()
    if pooled:
        options = []
        for ad in sorted({key[1] for key in allowed}):
            group = {key for key in allowed if key[1] == ad}
            countries = {expected[k]["delivery"]["country"] for k in group}
            definitions = {expected[k]["outcome"]["measurement_definition"] for k in group}
            if {key[0] for key in group} == target and len(countries) == len(target) and len(definitions) == 1:
                total_spend = sum(expected[k]["spend"] for k in group)
                outcomes = sum(expected[k]["count"] for k in group)
                options.append((total_spend / outcomes, ad, group, total_spend, outcomes))
        if options:
            audit.check("per person across the campaign" in brief.read_text(encoding="utf-8").lower(),
                        "Pooled outcome lacks a campaign-wide person deduplication definition")
            pooled_cost, ad, allowed, total_spend, outcomes = min(options)
            compare_forms = bool(re.search(r"\bform[- ]submissions?\b", question))
            forms = 0
            delivery_ids = set()
            delivery_ids = {did for key in allowed for did in expected[key]["ids"]}
            for did in delivery_ids if compare_forms else ():
                report = db.execute("""
                    SELECT * FROM outcome_reports WHERE delivery_id=? AND stage='funnel'
                    AND event LIKE '%form%submi%' AND reported_on<=?
                    ORDER BY reported_on DESC LIMIT 1
                """, (did, cutoff)).fetchone()
                forms += report["count"]
                sources.add(report["report_id"])
            sources.add(ad)
            pool, = [event for event in trace if event["step"] == "pooled_renewal"]
            audit.check(pool["ad_variant_id"] == ad and set(pool["delivery_ids"]) == delivery_ids
                        and money_equal(pool["spend_usd"], total_spend) and pool["qualifying_outcomes"] == outcomes
                        and (not compare_forms or pool["form_submissions"] == forms),
                        "Pooled cohort, spend, outcome or form count differs")
            audit.ratio(pool["cost_per_outcome"], pooled_cost, "Pooled cost per outcome")
            audit.ratio(pool.get("cost_per_form"), total_spend / forms if forms else None, "Pooled cost per form")
            audit.check(str(outcomes) in plan["rationale"] and (not compare_forms or str(forms) in plan["rationale"])
                        and f"${pooled_cost:.2f}" in plan["rationale"], "Rationale omits pooled results")
        else:
            allowed = set()

    expected_cents, accepts = standard_allocation_score(
        allowed, expected, budget, shared_ads, shared_cap, objective, max_ads=max_ads, max_placements=max_placements,
        max_scopes=max_scopes, use_available_room=use_available_room
    )
    actual_amounts = {}
    for row in plan["allocations_json"]:
        key = row["scope"]["scope_id"], row["ad_variant_id"]
        amount = row["allocation_usd"]
        audit.check(key in allowed and key not in actual_amounts and type(amount) in (int, float) and d(amount) > 0,
                    f"Invalid allocation candidate or amount for {key}")
        actual_amounts[key] = d(amount)
        if key in allowed and objective != "cost_per_outcome":
            info = expected[key]
            audit.ratio(row.get("projected_qualifying_outcomes"), d(amount) * info["count"] / info["spend"],
                        f"{key} projected qualifying outcomes")
            if objective == "net_value":
                audit.ratio(row.get("projected_net_value_usd"), d(amount) * info["return_per_dollar"],
                            f"{key} projected net value")
    audit.check(accepts({key: money_cents(amount) for key, amount in actual_amounts.items()}),
                f"Allocation amounts differ from a feasible optimum: one optimum in cents is {expected_cents}")
    audit.check(money_equal(plan["unallocated_budget_usd"], budget - sum(actual_amounts.values())),
                "Unallocated budget or budget balance incorrect")

    if test_requested:
        check_test(audit, designs, groups, request, factor, plan, trace, dataset, expected, sources, check_metrics)
    elif "test is awaiting approval" in question and re.search(r"\bcreative question is [‘“]", question):
        draft = [test for test in plan["comparisons_json"] if test.get("approval_status") == "awaiting approval"]
        if plan["allocations_json"]:
            audit.check(len(draft) == 1, "Missing future draft comparison")
            if len(draft) == 1:
                control = [key for key in actual_amounts if draft[0]["scope"] == {"scope_id": key[0]}
                           and draft[0]["arms"][0] == f"{key[1]} as delivered"]
                audit.check(len(control) == 1 and draft[0]["status"] == "proposed" and
                            draft[0]["comparison_id"] is None and "After approval" in draft[0]["decision_rule"],
                            "Draft comparison does not use a funded control or waits for approval incorrectly")
                sources.update(ad for _, ad in control)
        else:
            audit.check(not draft, "Draft comparison lacks an eligible control")
    else:
        audit.check(not plan["comparisons_json"] and not plan["creative_recommendations_json"],
                    "Unexpected comparison or creative output")
    cited = {r["source_id"] for r in plan["evidence_refs_json"] if r["detail"].strip()}
    audit.check(cited == sources, f"Unexpected, future or missing evidence: {sorted(cited ^ sources)}")
    for event in trace:
        if event["step"] == "query" and event["date_field"]:
            audit.check(all(row[event["date_field"]] <= cutoff for row in event["rows"]),
                        f"Future row in {event['table']} trace")
    decision, = [event["output"] for event in trace if event["step"] == "decision"]
    audit.check(all(plan[key] == value for key, value in decision.items() if key != "unallocated_budget_usd")
                and d(plan["unallocated_budget_usd"]) == d(decision["unallocated_budget_usd"]),
                "Trace decision disagrees with CSV")
    return audit.errors


def creative_target(question):
    if not re.search(r"\b(?:isolate|test only|vary only|hold (?:all )?else fixed)\b", question):
        return None
    terms = {
        "cup count": r"\b(?:(?:single|one|two)[- ]cup|cup[- ]count|number of cups)\b",
        "featured flavor": r"\bflavou?r\b",
        "in image copy": r"\b(?:in[- ]image|on[- ]image) (?:copy|text)\b",
        "image layout": r"\bimage layout\b", "caption": r"\bcaption\b",
        "CTA label": r"\b(?:cta|call to action)\b",
    }
    matches = [factor for factor, pattern in terms.items() if re.search(pattern, question)]
    return matches[0] if len(matches) == 1 else None


def verified_designs(groups, expected):
    designs = {}
    for comparison_id, links in groups.items():
        method = audit_assignment(links)
        if method is None:
            continue
        linked_arms = defaultdict(list)
        for link in links:
            linked_arms[link["arm_id"]].append(link)
        arms = {}
        for arm, arm_links in sorted(linked_arms.items()):
            keys = {(link["scope_id"], link["ad_id"]) for link in arm_links}
            ids = {link["delivery_id"] for link in arm_links}
            if len(keys) == 1:
                key, = keys
                if key in expected and set(expected[key]["ids"]) == ids:
                    arms[arm] = key
        if len(arms) != 2 or len(linked_arms) != 2:
            continue
        first_key, second_key = arms.values()
        first, second = (expected[key] for key in (first_key, second_key))
        windows = {item["secondary"]["window_days"] for item in (first, second) if item["secondary"]}
        definitions = {normalized_definition(item["outcome"]) for item in (first, second) if item["outcome"]}
        if (first_key[0] == second_key[0] and first_key[1] != second_key[1] and first["spend"] == second["spend"]
                and first["dates"] == second["dates"] and len(windows) <= 1 and len(definitions) <= 1):
            designs[comparison_id] = (method, arms)
    return designs


def check_test(audit, designs, groups, request, factor, plan, trace, dataset, expected, sources, check_metrics):
    analyzed_rows = [row for row in plan["comparisons_json"] if row["status"] == "analyzed"]
    audit.check(len(analyzed_rows) == len(designs) and {row["comparison_id"] for row in analyzed_rows} == designs.keys(),
                "Missing or invalid source comparison")
    for analyzed in analyzed_rows:
        comparison = analyzed["comparison_id"]
        if comparison in designs:
            method, arms = designs[comparison]
            check_test_arms(audit, comparison, method, arms, groups[comparison], request, factor, analyzed,
                            plan, trace, dataset,
                            expected, sources, check_metrics)
    for cid, links in groups.items():
        if any(re.search(r"\b(?:audience expansion|refill (?:delivery|block)|overlapping subjects|unlinked roster)\b",
                         link["assignment_method"] or "", re.I) for link in links):
            sources.add(cid)
    if not designs:
        audit.check(not plan["comparisons_json"] and not plan["creative_recommendations_json"],
                    "Unsupported comparison or creative recommendation")


def check_test_arms(audit, comparison, method, arms, links, request, factor, analyzed, plan, trace, dataset,
                    expected, sources, check_metrics):
    sources.add(comparison)
    audit.check(any(event["step"] == "completed_comparison" and event["result"]["comparison_id"] == comparison
                    and event["assignment"] == method for event in trace), "Comparison assignment evidence mismatch")
    visual_notes = json.loads((Path(__file__).resolve().parents[1] / "still_observations.json")
                              .read_text(encoding="utf-8"))
    audit.check(analyzed["comparison_id"] == comparison and analyzed["arms"] == list(arms),
                "Invalid comparison arms or comparison ID")
    audit.check(len(analyzed["arm_results"]) == len(arms), "Incomplete arm results")
    observed = {}
    factors = {}
    for (arm, key), result in zip(arms.items(), analyzed["arm_results"]):
        audit.check(result["arm_id"] == arm, "Invalid comparison arm result label")
        item = expected[key]
        check_metrics(result, item, key)
        observed[arm] = item
        delivery = item["delivery"]
        media = delivery["media_path"]
        labels = {"caption": delivery["ad_copy"] or "", "CTA label": delivery["cta"] or ""}
        sources.add(key[1])
        if media and (dataset / media).is_file():
            digest = sha256((dataset / media).read_bytes()).hexdigest()
            observation = visual_notes.get(digest)
            if observation:
                event = [e for e in trace if e["step"] == "inspect_still" and e["ad_id"] == key[1]]
                audit.check(any(e["sha256"] == digest and e["path"] == media
                                and e["observation"] == observation for e in event),
                            f"Unverified still observation for {key[1]}")
                labels.update({key.replace("_", " "): value for key, value in observation.items() if key != "detail"})
                sources.add(media)
        factors[arm] = labels

    if len(observed) != 2:
        return
    audit.check(len({item["spend"] for item in observed.values()}) == 1
                and len({item["secondary"]["window_days"] for item in observed.values() if item["secondary"]}) <= 1
                and len({normalized_definition(item["outcome"]) for item in observed.values() if item["outcome"]}) <= 1,
                "Comparison spend, window or outcome definitions mismatch")
    contrast = analyzed["observed_difference"]
    if all(item["count"] is not None for item in observed.values()):
        high, low = sorted(observed, key=lambda arm: (-observed[arm]["count"], arm))
        delta = observed[high]["count"] - observed[low]["count"]
        audit.check(isinstance(contrast, dict) and contrast["higher_arm_id"] == high
                    and contrast["reference_arm_id"] == low and contrast["additional_qualifying_outcomes"] == delta,
                    "Comparison contrast incorrect")
        if isinstance(contrast, dict):
            lift = d(delta) * 100 / observed[low]["count"] if observed[low]["count"] else None
            audit.ratio(contrast["relative_lift_pct"], lift, "Comparison lift")
    else:
        audit.check(contrast is None, "Comparison uses an unsettled outcome")

    first, second = factors.values()
    varied = {label for label in first.keys() & second.keys() if first[label] != second[label]}
    if len({item["delivery"]["media_path"] for item in observed.values()}) > 1:
        varied.add("media asset")
    fixed_evidence = {"audience", "market", "placement", "delivery date", "arm spend"}
    fixed_evidence.update({"caption", "CTA label"} - varied)
    notes = [(link["held_fixed"] or "").lower() for link in links]
    fixed_evidence.update(term for term in ("destination", "offer") if all(term in note for note in notes))
    languages = analyzed.get("language_metadata")
    language_record = all("copy language" in (link["changed_element"] or "").lower() for link in links)
    if language_record and "caption" in varied:
        varied.remove("caption")
        varied.add("copy language")
        audit.check(isinstance(languages, dict) and set(languages) == arms.keys(),
                    "Missing arm-level copy and audience language")
    old, new = first["caption"], second["caption"]
    prefix_change = bool(old and new and (old.endswith("\n" + new) or new.endswith("\n" + old)))
    isolation = len(varied) == 1 and all("same media" in note or "media asset" in note for note in notes) and (
        (method == "audited disjoint roster" and prefix_change)
        or (language_record and languages and all(values.get("copy_language") for values in languages.values()))
    )
    audit.check(analyzed.get("creative_attribution") in ({"isolated"} if isolation else {"whole_variants", "unverified"}),
                "Unsupported creative causal attribution")
    audit.check(set(analyzed["varied"]) == varied, "Comparison reports unsupported creative changes")
    audit.check(set(analyzed["held_fixed"]) == fixed_evidence, "Comparison reports unsupported fixed creative conditions")
    if factor:
        audit.check("cannot attribute" in analyzed["finding"], "Comparison makes an unsupported attribution")

    funded = {a["ad_variant_id"] for a in plan["allocations_json"]}
    winner = next((key[1] for key in arms.values() if key[1] in funded), None)
    proposed_rows = [row for row in plan["comparisons_json"] if row["status"] == "proposed"]
    recommendations = plan["creative_recommendations_json"]
    if winner is None or factor is None or factor not in varied:
        audit.check(not proposed_rows and not recommendations, "Follow-up lacks a supported comparison factor")
        return
    if len(proposed_rows) != 1 or len(recommendations) != 1:
        audit.check(False, "Missing or duplicate creative follow-up")
        return
    proposed, = proposed_rows
    recommendation, = recommendations
    audit.check(recommendation["ad_variant_id"] == winner and recommendation["element"] == factor,
                "Creative recommendation references the wrong asset or factor")
    fixed = " ".join(proposed["held_fixed"]).lower()
    switch = proposed["decision_rule"].lower()
    feedback = {"cost_per_outcome": "lowers cost", "max_confirmed_outcomes": "confirmed outcome count",
                "net_value": "increases net contribution"}[request["objective"]]
    threshold = f"{request['secondary_operator']} {d(request['secondary_limit_pct']).normalize():f}%"
    metric_label = request["secondary_metric"].removesuffix("_rate").replace("_", " ")
    audit.check(proposed["comparison_id"] is None and len(set(proposed["arms"])) == 2
                and proposed["varied"] == [factor]
                and all(control in fixed for control in ("offer", "audience", "placement", "arm spend"))
                and "mutually exclusive" in proposed["assignment"] and "random" in proposed["assignment"].lower()
                and "settle" in switch and feedback in switch and metric_label in switch and threshold in switch,
                "Follow-up fails to isolate the requested creative factor or has an invalid decision rule")


def check_economics(fixture, result):
    audit = Audit()
    candidates = []
    seen = set()
    budget, max_rate, incentive = map(d, (fixture["budget_usd"], fixture["secondary_limit_pct"],
                                         fixture["incentive_cost_usd"]))
    options = {row["id"]: row for row in fixture["options"]}
    for row in result["options"]:
        option = options[row["id"]]
        audit.check(row["id"] not in seen, "Duplicate booking alternative")
        seen.add(row["id"])
        quote, spend, count = map(d, (option["quote_usd"], option["historical_spend_usd"], option["historical_outcomes"]))
        whole = int(quote * count // spend)
        total = whole * d(option["gross_value_per_outcome_usd"]) - (quote + whole * incentive)
        n, denom = option["secondary_numerator"], option["secondary_denominator"]
        rate = d(100 * n) / denom if n is not None and denom else None
        passes = rate is not None and (rate <= max_rate if fixture["secondary_operator"] == "<=" else rate >= max_rate)
        eligible = quote == budget and passes
        audit.check(row["projected_whole_outcomes"] == whole, f"{row['id']} incorrect flooring of projected outcomes")
        audit.check(money_equal(row["net_value_usd"], total) and money_equal(row["quote_usd"], quote),
                    f"{row['id']} net contribution or quote incorrect")
        audit.ratio(row["secondary_pct"], rate, f"{row['id']} secondary rate")
        audit.check(row["meets_limit"] is (passes if rate is not None else None) and row["eligible"] is eligible,
                    f"{row['id']} inclusive threshold or booking eligibility incorrect")
        if eligible and total > 0:
            candidates.append((-total, row["id"]))
    audit.check(seen == options.keys(), "Missing booking alternatives")
    winner = min(candidates)[1] if candidates else None
    audit.check(result["booking"] == winner and money_equal(result["unallocated_usd"], 0 if winner else budget),
                "Wrong exclusive booking or no-spend decision")
    return audit.errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", nargs="+", required=True)
    parser.add_argument("--out", type=Path, default=Path("development/phase2"))
    args = parser.parse_args()
    with (DATASET / "sample_marketing_requests.csv").open(encoding="utf-8-sig", newline="") as file:
        requests = {r["case_id"]: r for r in csv.DictReader(file) if r["case_id"] in args.cases}
    plans = read_plans(args.out / "output.csv")
    if set(plans) != set(requests) or set(plans) != set(args.cases):
        raise ValueError("CSV case IDs must match the requested development cases")
    trace = [json.loads(line) for line in (args.out / "trace.jsonl").read_text(encoding="utf-8").splitlines()]
    db = attach(DATASET)
    try:
        verdicts = {
            cid: check_case(db, request, plans[cid], [event for event in trace if event["case_id"] == cid])
            for cid, request in requests.items()
        }
    finally:
        db.close()
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    economics = json.loads((args.out / "economics.json").read_text(encoding="utf-8"))
    verdicts["synthetic_economics"] = check_economics(fixture, economics)
    report = {cid: {"verdict": "FAIL" if errors else "PASS", "findings": errors}
              for cid, errors in verdicts.items()}
    (args.out / "verdicts.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    for label, errors in verdicts.items():
        print(f"{label}: " + ("; ".join(errors) if errors else "PASS"))
    return int(any(verdicts.values()))


if __name__ == "__main__":
    raise SystemExit(main())
