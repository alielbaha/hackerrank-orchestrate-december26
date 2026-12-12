"""Run numerical development diagnostics without materializing scored plans."""

import argparse
from collections import Counter, defaultdict
import csv
import json
from pathlib import Path
import sqlite3

from evidence import DATASET
from main import solve
from requirements import Requirements


def run(dataset=DATASET, *, baseline=None):
    totals = Counter()
    objectives = defaultdict(Counter)
    categories = defaultdict(list)
    intersections = defaultdict(list)
    unresolved_funding = defaultdict(list)
    errors = defaultdict(list)
    decision_ids = defaultdict(list)
    numerical_input_gaps = {}
    seen = set()
    recovered = {}
    previously_unflagged = defaultdict(list)
    audit_categories = {"experiment costs, timing or enrollment", "signed booking and portfolio evaluation",
                        "threshold_headroom", "counterfactual", "sensitivity", "remaining_capacity"}
    baseline_equivalents = {"signed booking and portfolio evaluation": "discrete booking or whole-outcome terms"}
    baseline_flags = baseline["phase4_by_case"] if baseline else {}
    coverage = ("structurally_parsed", "numerically_solved", "numerical_candidate", "supported",
                "provisional", "legitimate_no_spend", "no_unresolved_tracked_obligations",
                "current_unit_economics_resolved", "constraint_violations", "execution_failures")

    with (dataset / "marketing_requests.csv").open(encoding="utf-8-sig", newline="") as file:
        for row in csv.DictReader(file):
            cid, goal = row["case_id"], row["objective"]
            if not cid or cid in seen:
                raise ValueError(f"Missing or duplicate request ID: {cid}")
            seen.add(cid)
            bucket = objectives[goal]
            counts = Counter(requests=1)
            try:
                req = Requirements.from_request(row)
                counts["structurally_parsed"] = 1
                counts["multi_market_room_requests"] = int(req.booking.use_available_room)
                counts["multi_market_room_requests_with_single_placement_cap"] = int(
                    req.booking.use_available_room and req.booking.placement_limit == 1)
                counts["minimum_count_requests"] = int(req.minimum_confirmed is not None)
                counts["explicit_discrete_requests"] = int(req.booking.requires_discrete_terms)
                _, trace = solve(req, dataset, numeric_only=True)
                result, = [item for item in trace if item["step"] == "obligations"]
                numerical, = [item for item in trace if item["step"] == "optimization"]
                counts[result["state"]] = 1
                if result["state"] != "supported":
                    decision_ids[result["state"]].append(cid)
                counts["numerically_solved"] = int(result["numerical_solved"])
                counts["numerical_candidate"] = int(result["numerical_candidate"])
                counts["serialized_constraints_checked"] = int(numerical["constraints_verified"])
                counts["method:" + numerical["method"]] = 1
                open_categories = sorted({entry["impact"] + ": " + entry["name"] for entry in result["entries"]
                                          if not entry["resolved"]})
                if not result["numerical_solved"]:
                    numerical_input_gaps[cid] = [entry["detail"] or entry["name"] for entry in result["entries"]
                                                 if not entry["resolved"] and entry["impact"] == "funding"]
                counts["no_unresolved_tracked_obligations"] = int(not open_categories)
                for label in open_categories:
                    categories[label].append(cid)
                if open_categories:
                    intersections[tuple(open_categories)].append(cid)
                for entry in result["entries"]:
                    if entry["impact"] == "funding" and not entry["resolved"]:
                        unresolved_funding[entry["name"]].append(cid)
                    prior_name = baseline_equivalents.get(entry["name"], entry["name"])
                    if baseline and entry["name"] in audit_categories and prior_name not in baseline_flags.get(cid, ()):
                        previously_unflagged[entry["name"]].append(cid)
                if goal == "net_value":
                    economics, = [ob for ob in result["entries"] if ob["name"] == "current unit economics"]
                    counts["current_unit_economics_resolved"] = int(economics["resolved"])
                    if not row["outcome_value_usd"]:
                        counts["previously_missing_economics"] = 1
                        counts["previously_missing_economics_resolved"] = int(economics["resolved"])
                        recovered[cid] = {"resolved": economics["resolved"], "sources": economics["sources"],
                                          "booking_kind": req.booking.mode, "decision_status": result["state"]}
            except (ValueError, TypeError, LookupError, ArithmeticError, sqlite3.Error) as exc:
                counts["execution_failures"] = 1
                message = str(exc)
                if any(marker in message.lower() for marker in (
                    "serialized", "budget exceeded", "cap exceeded", "whole number of cents", "infeasible projected"
                )):
                    counts["constraint_violations"] = 1
                    kind = "monetary or constraint validation"
                else:
                    kind = type(exc).__name__
                errors[kind].append({"case_id": cid, "error": message})
            totals.update(counts)
            bucket.update(counts)

    return {
        "scope": "Internal numerical diagnostic only. No scored allocations, scored CSV or evaluator verdicts are written.",
        "totals": {**dict.fromkeys(coverage, 0), **totals},
        "by_objective": {goal: {**dict.fromkeys(coverage, 0), **values} for goal, values in objectives.items()},
        "recovered_economic_terms": recovered,
        "unresolved_categories": {label: {"count": len(ids), "case_ids": ids} for label, ids in categories.items()},
        "unresolved_category_intersections": [
            {"categories": list(group), "count": len(ids), "case_ids": ids}
            for group, ids in sorted(intersections.items(), key=lambda entry: (-len(entry[1]), entry[0]))
        ],
        "funding_gaps": {label: sorted(set(ids)) for label, ids in unresolved_funding.items()},
        "provisional_and_no_spend_case_ids": dict(decision_ids),
        "numerical_input_gaps": numerical_input_gaps,
        "numerical_obligations_without_matching_phase3a_flag": {label: sorted(set(ids))
                                                               for label, ids in previously_unflagged.items()},
        "execution_failures_by_root": dict(errors),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("development/phase3b/diagnostic.json"))
    parser.add_argument("--baseline", type=Path, default=Path("development/phase2/diagnostic.json"))
    args = parser.parse_args()
    baseline = json.loads(args.baseline.read_text(encoding="utf-8")) if args.baseline.is_file() else None
    report = run(baseline=baseline)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, sort_keys=True, indent=2, allow_nan=False) + "\n",
                        encoding="utf-8", newline="\n")
    print(json.dumps({"totals": report["totals"], "execution_failures_by_root": report["execution_failures_by_root"]},
                     indent=2))
    return bool(report["execution_failures_by_root"])


if __name__ == "__main__":
    raise SystemExit(main())
