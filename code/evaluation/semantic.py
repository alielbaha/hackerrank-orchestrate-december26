"""Read-only checks of phase 4 ledgers and documentary evidence."""

from collections import defaultdict
from datetime import date
from decimal import Decimal
import re

from .common import Audit, d


def audit_scored_plan(db, request, plan, trace):
    cutoff = request["as_of"]
    case_id = request["case_id"]
    audit = Audit()
    audit.check(case_id == plan["case_id"] and bool(plan["rationale"].strip()), "Invalid case ID or rationale")
    remaining = d(plan["unallocated_budget_usd"])
    budget = d(request["budget_usd"])
    seen, totals = set(), defaultdict(Decimal)
    metrics = defaultdict(list)
    for metric in plan["decision_metrics_json"]:
        key = (metric["scope"]["scope_id"], metric["ad_variant_id"])
        metrics[key].append(metric)
        for name in ("primary", "secondary"):
            audit.check({"name", "status", "value", "unit"} <= metric[name].keys(), f"Incomplete {name} metrics")
    scope_map = {row["scope_id"]: row for row in db.execute("SELECT * FROM case_scopes WHERE case_id=?", (case_id,))}
    placement_auth = {(row["scope_id"], row["ad_id"]): row["status"] for row in trace
                      if row["step"] == "placement_authorization"}
    placement_trace = {(row["metrics"]["scope"]["scope_id"], row["metrics"]["ad_variant_id"]): row for row in trace
                       if row["step"] == "placement"}
    for allocation in plan["allocations_json"]:
        scope_id, ad_id = key = (allocation["scope"]["scope_id"], allocation["ad_variant_id"])
        amount = d(allocation["allocation_usd"])
        audit.check(amount > 0 and amount * 100 == (amount * 100).to_integral() and key not in seen,
                    "Non-cent, nonpositive or duplicate allocation")
        seen.add(key)
        totals[scope_id] += amount
        audit.check(scope_id in scope_map and scope_map[scope_id]["eligible"] == 1, "Ineligible or foreign scope")
        audit.check(placement_auth.get(key, "verified") == "verified", "Uncleared placement funded")
        audit.check(len(metrics[key]) == 1, "Funded placement has no unique metric cohort")
        delivery = db.execute("""
            SELECT 1 FROM delivery_report d JOIN ads a USING(ad_id)
            WHERE d.scope_id=? AND d.ad_id=? AND d.delivery_date<=? AND a.campaign_id=? AND a.ad_source='campaign'
        """, (scope_id, ad_id, cutoff, request["campaign_id"])).fetchone()
        audit.check(delivery is not None, "Funding lacks cutoff-visible campaign delivery")
        term = db.execute("""
            SELECT max_spend_usd, remaining_capacity FROM ad_limits
            WHERE scope_id=? AND ad_id=? AND reported_on<=? AND effective_on<=?
            ORDER BY effective_on DESC, reported_on DESC LIMIT 1
        """, (scope_id, ad_id, cutoff, cutoff)).fetchone()
        if term:
            audit.check(term["max_spend_usd"] is None or amount <= d(term["max_spend_usd"]),
                        "Current ad spend cap exceeded")
            audit.check(term["remaining_capacity"] is None or term["remaining_capacity"] > 0, "Closed capacity funded")
        recorded = placement_trace.get(key)
        if recorded:
            audit.check(amount <= d(recorded["effective_cap_usd"]), "Effective cap exceeded")
        if len(metrics[key]) != 1:
            continue
        metric = metrics[key][0]
        if "projected_secondary_numerator" not in allocation:
            audit.check(metric["secondary"]["meets_limit"] is True, "Unverified or failed secondary funded")
            audit.check(all(extra["meets_limit"] is True for extra in metric.get("additional_secondary", ())),
                        "Additional guardrail failed")
            audit.check(metric["qualifying_outcomes"] is not None and metric["qualifying_outcomes"] > 0,
                        "Funding lacks confirmed qualifying outcomes")
    audit.check(remaining >= 0 and remaining + sum(totals.values()) == budget, "Budget is not conserved")
    for scope, amount in totals.items():
        if scope in scope_map and scope_map[scope]["max_spend_usd"] is not None:
            audit.check(amount <= d(scope_map[scope]["max_spend_usd"]), "Scope spend cap exceeded")
    for event in trace:
        if event["step"] == "shared_spend_limit":
            used = sum(d(row["allocation_usd"]) for row in plan["allocations_json"]
                       if (not event["scope_ids"] or row["scope"]["scope_id"] in event["scope_ids"])
                       and (not event["ad_ids"] or row["ad_variant_id"] in event["ad_ids"]))
            audit.check(used <= d(event["amount_usd"]), "Shared spend cap exceeded")
        if event["step"] == "query" and event["date_field"]:
            audit.check(all(row[event["date_field"]] <= cutoff for row in event["rows"]),
                        f"Post-cutoff query row in {event['table']}")
    for comparison in plan["comparisons_json"]:
        audit.check(comparison["status"] in ("analyzed", "proposed")
                    and all(isinstance(comparison[key], list) and all(isinstance(value, str)
                            for value in comparison[key]) for key in ("arms", "varied", "held_fixed")),
                    "Invalid comparison record")
        if comparison["status"] == "analyzed":
            published = list(db.execute("""
                SELECT b.arm_id, b.reported_on, d.delivery_date, s.case_id FROM ab_tests b
                JOIN delivery_report d USING (delivery_id) JOIN case_scopes s USING (scope_id)
                WHERE b.comparison_id=?
            """, (comparison["comparison_id"],)))
            audit.check(bool(published) and set(comparison["arms"]) == {row["arm_id"] for row in published}
                        and all(row["reported_on"] <= cutoff and row["delivery_date"] <= cutoff
                                and row["case_id"] == case_id for row in published), "Invalid completed comparison links")
        if "slot_options" in comparison:
            audit_experiment(audit, comparison, remaining)
    for ref in plan["evidence_refs_json"]:
        source = ref["source_id"]
        lookup = re.fullmatch(r"(outcome-report|secondary-report|ad-limit)_[0-9]+", source)
        if lookup:
            table, field = {"outcome-report": ("outcome_reports", "report_id"),
                            "secondary-report": ("secondary_reports", "report_id"),
                            "ad-limit": ("ad_limits", "limit_id")}[lookup[1]]
            row = db.execute(f"SELECT * FROM {table} WHERE {field}=?", (source,)).fetchone()
            audit.check(row is not None and row["reported_on"] <= cutoff and
                        (table != "ad_limits" or row["effective_on"] <= cutoff),
                        f"Evidence {source} is missing, unpublished or not effective")
    return audit.errors


def audit_experiment(audit, comparison, remaining):
    feasible = []
    for option in comparison["slot_options"]:
        for name in ("estimated_cost_usd", "available_for_test_usd", "fits_budget"):
            audit.check(name in option, f"Missing experiment term {name}")
        cost = d(option["estimated_cost_usd"])
        if "media_per_arm_usd" in option:
            audit.check(cost == d(option["media_per_arm_usd"]) * 2 + d(option["setup_fee_usd"]),
                        "Test price excludes media for both arms or setup")
        left = option["available_for_test_usd"]
        if left is not None:
            audit.check(d(left) == remaining and option["fits_budget"] == (cost <= remaining),
                        "Test feasibility uses the wrong remaining rollout budget")
        if "enrollment_per_arm" in option:
            daily, sample = option["daily_enrollment_per_arm"], option["enrollment_per_arm"]
            days = option["delivery_days"]
            finish = date.fromisoformat(option["estimated_result_date"])
            start = date.fromisoformat(option["start_date"])
            audit.check(daily * (days - 1) < sample <= daily * days and
                        (finish - start).days == days + option["review_days"], "Test delivery or reporting lag is wrong")
            audit.check(option["fits_enrollment"] == (sample <= option["available_per_arm"]),
                        "Test enrollment exceeds the eligible roster")
            if "result_deadline" in option:
                audit.check(option["fits_deadline"] == (finish <= date.fromisoformat(option["result_deadline"])),
                            "Test deadline check is wrong")
        if option["fits_budget"] and option.get("fits_enrollment", True) and option.get("fits_deadline", True) is True:
            feasible.append(option)
    selected = comparison["selected_slot"]
    ranked = sorted(feasible, key=lambda row: (-row.get("enrollment_per_arm", 0), row["estimated_cost_usd"]))
    audit.check(selected == (ranked[0]["slot"] if ranked else None), "Selected test slot is infeasible or too small")
