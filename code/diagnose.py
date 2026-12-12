"""Measure scored-request reconstruction coverage without allocating or writing plans."""

import argparse
from collections import Counter, defaultdict
import csv
from datetime import date
import json
from pathlib import Path

from comparison import matched_comparisons
from decision import placements
from evidence import DATASET, Evidence, assignment_basis
from metrics import report_status
from requirements import MatchedComparison, Requirements


def run(dataset=DATASET):
    stats = Counter()
    objectives = defaultdict(Counter)
    causes = defaultdict(set)
    occurrences = Counter()
    semantics = defaultdict(set)
    phase4_by_case = {}
    failures = defaultdict(list)
    scores = set()

    def root(case_id, reason):
        causes[reason].add(case_id)
        occurrences[reason] += 1

    def measure(bucket, label, passed=True):
        if passed:
            stats[label] += 1
            bucket[label] += 1

    with (dataset / "marketing_requests.csv").open(encoding="utf-8-sig", newline="") as file:
        for row in csv.DictReader(file):
            cid = row["case_id"]
            if not cid or cid in scores:
                raise ValueError(f"Missing or duplicate scored ID: {cid}")
            scores.add(cid)
            bucket = objectives[row["objective"]]
            measure(bucket, "requests")
            try:
                req = Requirements.from_request(row)
                if date.fromisoformat(req.cutoff) > date.fromisoformat(req.deadline) or req.budget < 0:
                    raise ValueError("invalid decision dates or budget")
            except (KeyError, ValueError, TypeError) as exc:
                failures["invalid request structure"].append({"case_id": cid, "error": str(exc)})
                root(cid, "invalid request structure")
                continue
            measure(bucket, "structurally_parsed")
            semantic_flags = set(req.phase4_requirements)
            if req.booking.requires_discrete_terms:
                semantic_flags.add("discrete booking or whole-outcome terms")
            try:
                with Evidence(dataset, cid) as source:
                    source.brief(req.campaign_id)
                    measure(bucket, "brief_retrieved")
                    items, _, _ = placements(source, req)
                    measure(bucket, "placement_queries_completed")
                    scopes = next(e["rows"] for e in source.trace if e["step"] == "query" and e["table"] == "case_scopes")
                    measure(bucket, "cases_with_scope_records", bool(scopes))
                    measure(bucket, "cases_with_approved_scope", any(scope["eligible"] for scope in scopes))
                    measure(bucket, "cases_with_candidate_delivery", bool(items))
                    measure(bucket, "cases_with_minimum_count_gate", req.minimum_confirmed is not None)
                    measure(bucket, "cases_with_additional_secondary_gate", bool(req.additional_guardrails))
                    if not scopes:
                        root(cid, "no case scope records")
                    elif not any(scope["eligible"] for scope in scopes):
                        root(cid, "no approved scope records")
                    elif not items:
                        root(cid, "no cutoff-visible delivery in selected scopes")

                    groups = source.comparisons(req.cutoff)
                    designs = list(matched_comparisons(groups, items, MatchedComparison()))
                    measure(bucket, "cases_with_visible_comparison", bool(groups))
                    measure(bucket, "cases_with_compatible_comparison", bool(designs))
                    by_design = {design.id: design for design in designs}
                    for key, links in groups.items():
                        if assignment_basis(links) is None:
                            root(cid, "comparison assignment unverified or contaminated")
                        elif key not in by_design:
                            root(cid, "comparison cohorts or controls incompatible")
                        elif not by_design[key].settled:
                            root(cid, "comparison results unsettled or missing")
                    if (groups and not designs) or (not groups and any(isinstance(op, MatchedComparison) for op in req.analyses)):
                        semantic_flags.add("comparison design or assignment review")

                    for event in source.trace:
                        if event["step"] in ("ambiguous_report_definition", "ambiguous_revision", "unqualified_report_source"):
                            table = event["table"]
                            root(cid, f"{table} {event['step'].replace('_', ' ')}")
                            semantic_flags.add("report definition, source or revision resolution")
                        elif event["step"] == "unresolved_partial_audit":
                            root(cid, "partial audit binding unresolved")
                            semantic_flags.add("partial audit target binding")
                    deliveries = {did for item in items for did in item.delivery_ids}
                    stats["visible_candidate_deliveries"] += len(deliveries)
                    bucket["visible_candidate_deliveries"] += len(deliveries)
                    stats["placement_metric_records"] += len(items)
                    bucket["placement_metric_records"] += len(items)
                    complete = []
                    eligible = []
                    for item in items:
                        measure(bucket, "placement_records_assessed")
                        measure(bucket, "placement_records_pooled", len(item.delivery_ids) > 1)
                        measure(bucket, "placement_records_with_outcome_report", item.outcome is not None)
                        measure(bucket, "placement_records_with_secondary_report", item.secondary is not None)
                        measure(bucket, "placement_records_with_count", item.count is not None)
                        primary = item.primary.value is not None
                        guard = item.rate is not None or (item.audit is not None and item.audit.require_worst_case)
                        measure(bucket, "placement_records_with_numeric_primary", primary)
                        measure(bucket, "placement_records_with_exact_secondary", item.rate is not None)
                        measure(bucket, "placement_records_with_bounded_secondary", item.audit is not None)
                        complete.append(primary and guard)
                        if item.count is None:
                            root(cid, f"outcome {report_status(item.outcome, 'count').replace('_', ' ')}")
                        if not guard:
                            status = report_status(item.secondary, "numerator", "denominator")
                            root(cid, f"secondary {'undefined ratio' if status == 'confirmed' else status.replace('_', ' ')}")
                        if not primary and item.count == 0 and req.objective.value == "cost_per_outcome":
                            root(cid, "measured zero outcomes makes cost undefined")
                        if not primary and item.count is not None and req.objective.value == "net_value" and req.economics.unit_value_usd is None:
                            root(cid, "net unit value unavailable")
                        for blocker in item.eligibility.blockers:
                            if blocker not in ("secondary limit unverified", "no cost per confirmed outcome",
                                               "primary metric unavailable"):
                                root(cid, blocker)
                        if item.needs_cohort_review:
                            semantic_flags.add("multi-delivery independence or deduplication")
                        if "capacity conversion unresolved" in item.eligibility.blockers:
                            semantic_flags.add("positive capacity conversion")
                        eligible.append(not item.eligibility.blockers)
                    measure(bucket, "cases_with_any_reconstructed_metric_pair", any(complete))
                    measure(bucket, "cases_with_all_metric_pairs_reconstructed", bool(complete) and all(complete))
                    measure(bucket, "cases_with_eligibility_assessment", bool(items))
                    measure(bucket, "cases_with_candidate_clearing_implemented_gates", any(eligible))
                    stats["placement_records_clearing_implemented_gates"] += sum(eligible)
                    bucket["placement_records_clearing_implemented_gates"] += sum(eligible)
            except (LookupError, ValueError, TypeError) as exc:
                reason = "conflicting shared limits" if "Conflicting current shared limits" in str(exc) else "evidence reconstruction exception"
                failures[reason].append({"case_id": cid, "error": str(exc)})
                root(cid, reason)
            for flag in semantic_flags:
                semantics[flag].add(cid)
            if semantic_flags:
                phase4_by_case[cid] = sorted(semantic_flags)
            measure(bucket, "cases_with_flagged_unresolved_requirements", bool(semantic_flags))

    return {
        "scope": "Scored structural and evidence diagnostic. No allocation function or evaluator verdicts were run.",
        "totals": dict(stats),
        "by_objective": {goal: dict(rows) for goal, rows in objectives.items()},
        "root_causes": {reason: {"cases": len(cases), "occurrences": occurrences[reason]} for reason, cases in causes.items()},
        "unresolved_requirements": {reason: len(cases) for reason, cases in semantics.items()},
        "phase4_by_case": phase4_by_case,
        "execution_failures": {reason: rows for reason, rows in failures.items()},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("development/phase2/diagnostic.json"))
    args = parser.parse_args()
    report = run()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                        encoding="utf-8", newline="\n")
    print(json.dumps({"totals": report["totals"], "execution_failures": report["execution_failures"]}, indent=2))
    return int(bool(report["execution_failures"]))


if __name__ == "__main__":
    raise SystemExit(main())
