"""Independently review serialized plans and their evidence against the release records."""

from argparse import ArgumentParser
from collections import defaultdict
from contextlib import closing
import csv
from decimal import Decimal
from hashlib import file_digest
from fractions import Fraction
import json
from pathlib import Path
import re

from .common import Audit, DATASET, attach, d, read_plans
from .numerical import money_cents, standard_allocation_score
from .semantic import audit_scored_plan


DATABASE_IDS = {
    "ads": "ad_id", "case_scopes": "scope_id", "delivery_report": "delivery_id",
    "outcome_reports": "report_id", "secondary_reports": "report_id", "ad_limits": "limit_id",
    "ab_tests": "comparison_id", "video_segment_metrics": "segment_report_id",
}
STATUSES = {"confirmed", "pending", "unavailable", "partial_window", "projected"}
INACTIVE = object()


def independent_clearance(program, conditions):
    """Recheck the truth of the recorded authority without using the solver's evaluator."""
    nodes = {row["id"]: row for row in program["nodes"]}
    leaves = {name: {"SATISFIED": True, "CONTRADICTED": False, "NOT_APPLICABLE": INACTIVE}.get(row["status"])
              for name, row in conditions.items()}

    def resolve(name, parents=frozenset(), permission=False):
        if name in leaves:
            return leaves[name]
        if name in parents or name not in nodes:
            raise ValueError("Invalid or cyclic authority expression")
        node = nodes[name]
        mode = node["op"]
        if permission and mode in {"if", "unless"}:
            raise ValueError("Permission encoded as optional")
        children = [resolve(child, parents | {name}, permission) for child in node["children"]]
        if mode == "not":
            return not children[0] if type(children[0]) is bool else children[0]
        if mode in {"if", "unless"}:
            trigger, guard = children
            target = mode == "if"
            return guard if trigger is target else None if trigger is None else INACTIVE
        active = [value for value in children if value is not INACTIVE]
        if not active:
            return INACTIVE
        if mode == "all":
            return False if False in active else None if None in active else True
        if mode == "any":
            return True if True in active else None if None in active else False
        raise ValueError("Unknown authority operator")

    authorities = [resolve(row["root"], permission=row["mode"] == "permission")
                   for row in program["authorities"] if row["mode"] in {"requirement", "permission"}]
    if any(row["mode"] == "unsupported" for row in program["authorities"]):
        return False
    return not authorities or (True in authorities and all(value is True or value is INACTIVE for value in authorities))


def digest(path):
    with path.open("rb") as file:
        return file_digest(file, "sha256").hexdigest()


def metric_check(audit, metric):
    audit.check(metric["status"] in STATUSES and isinstance(metric["unit"], str)
                and isinstance(metric["name"], str) and bool(metric["name"].strip()), "Invalid metric identity")
    value = metric["value"]
    audit.check(value is None or type(value) in (int, float) and d(value).is_finite(), "Invalid metric value")
    if metric["status"] in {"pending", "unavailable"}:
        audit.check(value is None, "An unsettled or unavailable metric has a reported value")


def verify_queries(audit, db, trace, cutoff, case_id):
    for event in trace:
        if event["step"] != "query":
            continue
        table = event["table"]
        if table not in DATABASE_IDS:
            audit.check(False, f"Unknown retrieval table {table}")
            continue
        identifier = DATABASE_IDS[table]
        for row in event["rows"]:
            matched = db.execute(f"SELECT * FROM {table} WHERE {identifier}=?", (row[identifier],))
            audit.check(any(dict(source) == row for source in matched), f"Modified database record {row[identifier]}")
            if table == "case_scopes":
                audit.check(row["case_id"] == case_id, "Scope retrieved for a different request")
            if event["date_field"]:
                audit.check(row[event["date_field"]] <= cutoff, f"Post-cutoff record {row[identifier]}")


def verify_metrics(audit, db, request, plan, trace):
    cutoff = request["as_of"]
    case_id = request["case_id"]
    snapshots = {(event["table"], event["filters"].get("delivery_id"), event["filters"].get("metric")):
                 event["selected"] for event in trace if event["step"] == "snapshot"
                 and event["table"] in {"outcome_reports", "secondary_reports"}}
    cited = {item["source_id"] for item in plan["evidence_refs_json"]}
    for metric in plan["decision_metrics_json"]:
        ad_id, scope_id = metric["ad_variant_id"], metric["scope"]["scope_id"]
        primary, secondary = metric["primary"], metric["secondary"]
        metric_check(audit, primary)
        metric_check(audit, secondary)
        audit.check(primary["name"] == request["objective"] and secondary["name"] == request["secondary_metric"]
                    and secondary["operator"] == request["secondary_operator"]
                    and d(secondary["limit"]) == d(request["secondary_limit_pct"]),
                    f"Wrong objective or guardrail for {ad_id}/{scope_id}")
        deliveries = metric["delivery_ids"]
        audit.check(bool(deliveries) and len(set(deliveries)) == len(deliveries), "Missing or duplicate delivery cohort")
        spend = Decimal(0)
        outcomes, reviews = [], []
        for did in deliveries:
            delivery = db.execute("""SELECT d.*, s.case_id, a.campaign_id, a.ad_source FROM delivery_report d
                                   JOIN case_scopes s USING (scope_id) JOIN ads a USING (ad_id) WHERE delivery_id=?""",
                                  (did,)).fetchone()
            audit.check(delivery and delivery["case_id"] == case_id and delivery["scope_id"] == scope_id
                        and delivery["ad_id"] == ad_id and delivery["delivery_date"] <= cutoff
                        and delivery["campaign_id"] == request["campaign_id"] and delivery["ad_source"] == "campaign",
                        f"Delivery {did} is out of scope or unavailable at the cutoff")
            if not delivery:
                continue
            spend += d(delivery["spend_usd"])
            for table, measure, store in (("outcome_reports", None, outcomes),
                                          ("secondary_reports", secondary["name"], reviews)):
                source_id = snapshots.get((table, did, measure))
                if source_id:
                    record = db.execute(f"SELECT * FROM {table} WHERE report_id=?", (source_id,)).fetchone()
                    audit.check(record and record["delivery_id"] == did and record["reported_on"] <= cutoff
                                and source_id in cited, f"Missing or unbound selected report {source_id}")
                    if record:
                        store.append(record)
        audit.check(spend == d(metric["spend_usd"]), f"Delivery spend differs for {ad_id}/{scope_id}")
        if len(outcomes) == len(deliveries):
            if all(row["count"] is not None and not row["settles_on"] for row in outcomes):
                count = sum(row["count"] for row in outcomes)
                if primary["status"] != "partial_window":
                    audit.check(metric["qualifying_outcomes"] == count, f"Confirmed outcomes differ for {ad_id}/{scope_id}")
            else:
                audit.check(metric["qualifying_outcomes"] is None, f"Unsettled qualifying outcomes used for {ad_id}/{scope_id}")
        elif metric["qualifying_outcomes"] is not None:
            audit.check(False, f"Qualifying outcomes lack a selected source for {ad_id}/{scope_id}")
        count = metric["qualifying_outcomes"]
        if primary["status"] == "confirmed":
            if primary["name"] == "cost_per_outcome" and count:
                audit.ratio(primary["value"], spend / count, f"Cost per outcome for {ad_id}/{scope_id}")
            if primary["name"] == "max_confirmed_outcomes":
                audit.check(primary["value"] == count, f"Count objective differs for {ad_id}/{scope_id}")
        if secondary["status"] == "confirmed":
            complete = (len(reviews) == len(deliveries) and all(row["metric"] == secondary["name"]
                        and row["denominator"] and row["numerator"] is not None and not row["settles_on"]
                        for row in reviews))
            audit.check(complete, f"Secondary count has no settled matching report for {ad_id}/{scope_id}")
            if complete:
                n = sum(row["numerator"] for row in reviews)
                denominator = sum(row["denominator"] for row in reviews)
                rate, limit = d(n) * 100 / denominator, d(secondary["limit"])
                passes = rate <= limit if secondary["operator"] == "<=" else rate >= limit
                audit.ratio(secondary["value"], rate, f"Secondary rate for {ad_id}/{scope_id}")
                audit.check(secondary["meets_limit"] is passes, f"Secondary threshold differs for {ad_id}/{scope_id}")


def verify_proofs(audit, db, dataset, request, plan, trace):
    approvals = {(row["scope_id"], row["ad_id"]): row for row in trace if row["step"] == "placement_authorization"}
    proofs = {(row["scope_id"], row["ad_id"]): row for row in trace if row["step"] == "creative_conditions"}
    observed = defaultdict(list)
    for row in trace:
        if row["step"] == "creative_observations":
            observed[row["scope_id"], row["ad_id"]].append(row)
    for allocation in plan["allocations_json"]:
        key = allocation["scope"]["scope_id"], allocation["ad_variant_id"]
        authorization = approvals.get(key)
        proof = proofs.get(key)
        audit.check(bool(authorization and proof and authorization["status"] == "verified"
                         and proof["authority_confirmed"] and proof["cutoff"] == request["as_of"]
                         and proof["result"]["status"] in {"SATISFIED", "NOT_APPLICABLE"}),
                    f"Funded placement lacks current verified authority {key}")
        if not proof:
            continue
        metric = next((metric for metric in plan["decision_metrics_json"]
                       if key == (metric["scope"]["scope_id"], metric["ad_variant_id"])), {})
        audit.check(set(proof["delivery_ids"]) == set(metric.get("delivery_ids", ())), "Creative delivery cohort differs")
        sources = {request["case_id"]: request["question"]}
        for source in set(proof["source_ids"]) - sources.keys():
            row = db.execute("""SELECT limit_id, reason FROM ad_limits WHERE scope_id=? AND ad_id=?
                              AND effective_on<=? AND reported_on<=? ORDER BY effective_on DESC, reported_on DESC LIMIT 1""",
                             (*key, request["as_of"], request["as_of"])).fetchone()
            audit.check(row and row["limit_id"] == source, f"Inapplicable creative authority {source}")
            if row and row["limit_id"] == source:
                sources[source] = row["reason"]
        program = proof["interpretation"]
        for rule in [*program["authorities"], *program["conditions"]]:
            audit.check(rule["anchor"] in sources.get(rule["source"], ""), "Creative condition anchor is unbound")
        audit.check(independent_clearance(program, proof["conditions"]), f"Authority rules do not clear {key}")
        ad = db.execute("SELECT media_path FROM ads WHERE ad_id=?", (key[1],)).fetchone()
        catalog = set((ad["media_path"] or "").splitlines()) if ad else set()
        relevant = proof["result"]["refs"]
        windows_by_delivery = defaultdict(list)
        for report_id in proof["segment_ids"]:
            row = db.execute("SELECT * FROM video_segment_metrics WHERE segment_report_id=?", (report_id,)).fetchone()
            valid = (row and row["delivery_id"] in proof["delivery_ids"] and row["reported_on"] <= request["as_of"])
            audit.check(valid, f"Missing or post-cutoff segment proof {report_id}")
            if valid:
                windows_by_delivery[row["delivery_id"]].append((row["segment_start_ms"], row["segment_end_ms"]))
        expected_windows = [tuple(window) for window in proof["windows"]]
        if expected_windows:
            for did in proof["delivery_ids"]:
                union = []
                for lo, hi in sorted(windows_by_delivery[did]):
                    if union and lo <= union[-1][1]:
                        union[-1] = (union[-1][0], max(hi, union[-1][1]))
                    else:
                        union.append((lo, hi))
                audit.check(union == expected_windows, f"Creative playback windows differ for {did}")
        for path in catalog.intersection(relevant):
            asset = (dataset / path).resolve()
            audit.check(asset.is_relative_to((dataset / "media").resolve()) and asset.is_file(),
                        f"Creative evidence path is invalid {path}")
            if not asset.is_relative_to((dataset / "media").resolve()) or not asset.is_file():
                continue
            sha = digest(asset)
            witness_sets = [{w["source_sha256"] for w in observation["evidence"].values() if w["source"] == path}
                            for observation in observed[key]]
            audit.check(sum(bundle == {sha} for bundle in witness_sets) >= 2, f"Uncorroborated asset evidence {path}")
        for read in observed[key]:
            for witness in read["evidence"].values():
                point, interval = witness["original_ms"], witness["interval"]
                if point is not None:
                    audit.check(any(lo <= point < hi for lo, hi in expected_windows), "Frame outside observed playback")
                if interval:
                    audit.check(any(lo <= interval[0] < interval[1] <= hi for lo, hi in expected_windows),
                                "Clip outside observed playback")


def verify_output(db, dataset, request, plan, trace):
    audit = Audit()
    audit.errors.extend(audit_scored_plan(db, request, plan, trace))
    decision = [row["output"] for row in trace if row["step"] == "decision"]
    audit.check(len(decision) == 1 and {**plan, "unallocated_budget_usd": d(plan["unallocated_budget_usd"])}
                == {**decision[0], "unallocated_budget_usd": d(decision[0]["unallocated_budget_usd"])},
                "CSV row differs from the traced solve result")
    brief = [row for row in trace if row["step"] == "brief"]
    audit.check(len(brief) == 1 and brief[0]["campaign_id"] == request["campaign_id"], "Campaign brief missing or foreign")
    if len(brief) == 1:
        path = (dataset / brief[0]["source_id"]).resolve()
        audit.check(path.is_relative_to((dataset / "campaign_briefs").resolve()) and path.is_file()
                    and path.read_text(encoding="utf-8") == brief[0]["content"], "Campaign brief differs from source")
    refs = [row["source_id"] for row in plan["evidence_refs_json"] if row["detail"].strip()]
    audit.check(len(refs) == len(set(refs)) == len(plan["evidence_refs_json"]), "Missing or duplicate evidence references")
    for row in plan["creative_recommendations_json"]:
        audit.check({"ad_variant_id", "element", "proposed_change", "reference"} <= row.keys()
                    and bool(row["element"].strip()) and bool(row["proposed_change"].strip()), "Invalid creative brief")
    for row in plan["comparisons_json"]:
        if row["status"] == "proposed":
            audit.check(row["comparison_id"] is None and len(set(row["arms"])) >= 2
                        and bool(row["decision_rule"].strip()), "Invalid proposed comparison")
        else:
            audit.check(bool(row["finding"].strip()), "Completed comparison omits a finding")
        if "available_for_test_usd" in row and row["available_for_test_usd"] is not None:
            available = d(row["available_for_test_usd"])
            audit.check(available == d(plan["unallocated_budget_usd"]) and
                        row["fits_budget"] == (d(row["estimated_cost_usd"]) <= available),
                        "Proposed experiment misstates rollout balance")
    verify_queries(audit, db, trace, request["as_of"], request["case_id"])
    verify_metrics(audit, db, request, plan, trace)
    verify_proofs(audit, db, dataset, request, plan, trace)
    verify_allocation(audit, db, request, plan, trace)
    open_items = [row["category"] for row in trace if row["step"] == "placement_authorization"
                  and row.get("status") in {"unavailable", "unresolved"}]
    open_items.extend(entry["name"] for row in trace if row["step"] == "obligations"
                      for entry in row["entries"] if not entry["resolved"] and entry["status"] != "failed")
    return audit.errors, sorted(set(open_items))


def verify_allocation(audit, db, request, plan, trace):
    req = next(row["requirements"] for row in trace if row["step"] == "requirements")
    booking = req["booking"]
    funded = {(row["scope"]["scope_id"], row["ad_variant_id"]): row for row in plan["allocations_json"]}
    placement_limit = booking["max_placements"]
    if booking["mode"] == "single_placement":
        placement_limit = 1 if placement_limit is None else min(placement_limit, 1)
    for actual, maximum in ((len(funded), placement_limit),
                            (len({ad for _, ad in funded}), booking["max_ads"]),
                            (len({scope for scope, _ in funded}), booking["max_scopes"])):
        audit.check(maximum is None or actual <= maximum, "Booking cardinality exceeded")
    if funded and booking["full_budget"]:
        audit.check(d(plan["unallocated_budget_usd"]) == 0, "Full-budget booking leaves budget open")
    if funded and booking["mode"] == "exclusive_quote":
        audit.check(len(funded) == 1, "Exclusive booking funded several placements")
    portfolio = [row for row in funded.values() if "projected_secondary_numerator" in row]
    if portfolio:
        n = sum(row["projected_secondary_numerator"] for row in portfolio)
        base = sum(row["projected_secondary_denominator"] for row in portfolio)
        limit = d(request["secondary_limit_pct"])
        passes = 100 * n <= limit * base if request["secondary_operator"] == "<=" else 100 * n >= limit * base
        audit.check(0 <= n <= base and base > 0 and passes, "Projected portfolio violates the secondary limit")
    optimized = next((row for row in trace if row["step"] == "optimization"), None)
    state = next((row["state"] for row in trace if row["step"] == "obligations"), "provisional")
    if (not optimized or optimized["method"] == "exact quote enumeration" or state == "provisional"
            or booking["full_budget"] or any(row["step"] == "shared_spend_limit" for row in trace)
            or any(op.get("restrict_rollout") for op in req["analyses"])
            or request["objective"] == "net_value"):
        return
    facts = {}
    for event in trace:
        if event["step"] != "placement" or event["blockers"]:
            continue
        metric = event["metrics"]
        count, spend = metric["qualifying_outcomes"], d(metric["spend_usd"])
        if not count or not spend or not event["effective_cap_usd"]:
            continue
        scope_id = metric["scope"]["scope_id"]
        scope = db.execute("SELECT max_spend_usd FROM case_scopes WHERE scope_id=?", (scope_id,)).fetchone()
        if scope:
            facts[scope_id, metric["ad_variant_id"]] = {"cap": d(event["effective_cap_usd"]),
                "return_per_dollar": Fraction(count) / Fraction(spend),
                "delivery": {"scope_cap": scope["max_spend_usd"]}}
    if len(facts) > 6:
        return  # The independent enumeration is for small ordinary placement problems.
    _, accepts = standard_allocation_score(facts.keys(), facts, d(request["budget_usd"]), (), None,
                                           request["objective"], max_ads=booking["max_ads"],
                                           max_placements=placement_limit, max_scopes=booking["max_scopes"],
                                           use_available_room=booking["use_available_room"])
    audit.check(accepts({key: money_cents(d(row["allocation_usd"])) for key, row in funded.items()}),
                "Allocation differs from the independently reconstructed optimum")


def evaluate(dataset, requests, output, artifacts, *, reviewer=None):
    with requests.open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))
    ids = [row["case_id"] for row in rows]
    manifest = json.loads((artifacts / "run.json").read_bytes())
    trace_path, usage_path = artifacts / "trace.jsonl", artifacts / "usage_report.md"
    output_bytes = output.read_bytes()
    if output_bytes.startswith(b"\xef\xbb\xbf") or b"\r" in output_bytes or not output_bytes.endswith(b"\n"):
        raise ValueError("CSV must be UTF-8 with LF line endings and a final LF")
    if (ids != manifest["case_ids"] or len(set(ids)) != len(ids)
            or any(digest(path) != manifest[f"{name}_sha256"]
                   for name, path in (("output", output), ("trace", trace_path), ("usage", usage_path)))):
        raise ValueError("CSV, trace or usage report does not match the recorded run")
    plans = read_plans(output, dataset)
    trace = defaultdict(list)
    with trace_path.open(encoding="utf-8", newline="\n") as receipts:
        for line in receipts:
            event = json.loads(line)
            trace[event["case_id"]].append(event)
    if ids != list(plans) or set(ids) != trace.keys():
        raise ValueError("Run has missing or extraneous case IDs")
    report = ["# Independent campaign evaluation", "", f"CSV SHA-256: `{manifest['output_sha256']}`", "",
              "| Case ID | Verdict | Evidence and findings |", "| --- | --- | --- |"]
    counts = defaultdict(int)
    semantic_receipts = []
    with closing(attach(dataset)) as db:
        segments = dataset / "video_segment_metrics.sqlite"
        if segments.is_file():
            db.execute("ATTACH ? AS video_segment_metrics", (segments.resolve().as_uri() + "?mode=ro",))
        for row in rows:
            cid = row["case_id"]
            try:
                errors, pending = verify_output(db, dataset, row, plans[cid], trace[cid])
            except (ValueError, TypeError, KeyError, IndexError, ArithmeticError) as exc:
                errors, pending = [f"Malformed evidence or nested field ({type(exc).__name__})"], []
            if reviewer is not None and not errors:
                findings, receipts = reviewer.review(row, trace[cid])
                pending.extend(findings)
                semantic_receipts.extend(receipts)
            verdict = "FAIL" if errors else "REVIEW" if pending else "PASS"
            counts[verdict] += 1
            findings = errors or pending or ["Reviewed evidence, metric reconstruction, comparison and decision checks"]
            steps = sorted({event["step"] for event in trace[cid]})
            detail = "\u0020· ".join(findings) + ". Steps: " + ", ".join(steps)
            report.append(f"| {cid} | {verdict} | {re.sub(r'[\r\n|]+', ' ', detail)} |")
    (artifacts / "evaluation.md").write_text("\n".join(report) + "\n", encoding="utf-8", newline="\n")
    if reviewer is not None:
        (artifacts / "semantic_audit.jsonl").write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in semantic_receipts),
            encoding="utf-8", newline="\n")
    return dict(counts)


def cli():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DATASET)
    parser.add_argument("--requests", type=Path)
    parser.add_argument("--output", type=Path, default=DATASET.parent / "output.csv")
    parser.add_argument("--evaluation", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--semantic", action="store_true", help="Add independent Luna semantic review")
    args = parser.parse_args()
    reviewer = None
    if args.semantic:
        from .luna_review import SemanticReviewer
        from production.luna import credential
        key = credential("OPENAI_API_KEY", args.dataset.resolve().parent)
        if not key:
            parser.error("--semantic needs OPENAI_API_KEY.")
        reviewer = SemanticReviewer(key)
    counts = evaluate(args.dataset, args.requests or args.dataset / "marketing_requests.csv",
                      args.output, args.evaluation, reviewer=reviewer)
    print(json.dumps(counts, sort_keys=True))
    return int(bool(counts.get("FAIL")))
