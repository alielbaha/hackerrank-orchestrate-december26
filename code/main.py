"""Solve marketing requests and serialize the published campaign plan."""

import csv
from dataclasses import asdict
from datetime import date
from fractions import Fraction
import json
from pathlib import Path
import re

from analytics import numeric_obligations
from bookings import allocate_quotes, block_sensitivity
from comparison import analyze_comparison, comparison_limitation, matched_comparisons
from decision import allocate, placements, pooled_renewal
from economics import BookingQuote, booking
from evidence import DATASET, Evidence, contaminated_assignment
from experiments import TEST_PRICE, experiment_design, signed_test_records, test_feasibility
from requirements import (
    BookingConstraints, BookingMode, EconomicTerms, Guardrail, LimitOperator, MatchedComparison, Objective,
    Obligation, ObligationImpact, PooledPerformance, Requirements, Resolution, exact, number,
)
from semantic import (LANGUAGE, PEER, PLACEMENT, ZERO, benchmark, creative_brief_references,
                      future_draft, supplementary, zero_followup)


HEADER = (
    "case_id", "allocations_json", "unallocated_budget_usd", "decision_metrics_json",
    "creative_recommendations_json", "comparisons_json", "evidence_refs_json", "rationale",
)


def solve(request, dataset=DATASET, *, numeric_only=False, reviewed_media=None, condition_gate=None,
          evidence_provider=None):
    if evidence_provider is None and reviewed_media is None and not numeric_only and condition_gate is None:
        from production.provider import live_provider
        evidence_provider = live_provider(root=Path(dataset).resolve().parent)
    req = request if isinstance(request, Requirements) else Requirements.from_request(request)
    guardrail = req.guardrail
    with Evidence(dataset, req.case_id, historical_stills=evidence_provider is None) as source:
        source.cite(req.case_id, f"Cutoff {req.cutoff}, budget USD {number(req.budget)}, "
                               f"{guardrail.metric} {guardrail.operator} {number(guardrail.limit)}%.")
        requirement_fields = asdict(req)
        requirement_fields["analyses"] = [
            {"operation": type(operation).__name__, **asdict(operation)} for operation in req.analyses
        ]
        source.record("requirements", request=None if isinstance(request, Requirements) else dict(request),
                      requirements=json.loads(compact_json(requirement_fields)))
        brief = source.brief(req.campaign_id)
        obligations = []
        items, target, blocked = placements(source, req, obligations=obligations, reviewed_media=reviewed_media,
                                            condition_gate=condition_gate, evidence_provider=evidence_provider)
        funding_keys = {item.key for item in items}
        matched = []
        rationale = []
        funding_unknown = []
        groups = source.comparisons(req.cutoff)
        operations = list(req.analyses)
        compare_request = re.search(
            r"\b(?:comparison|both (?:completed )?arms|trial|a/b report|readout|experiment|historical test isolate|"
            r"translation|english and spanish arms|contribution of (?:the|a) creative|"
            r"credits (?:a|the) single creative edit)\b",
            req.question, re.I,
        )
        if groups and compare_request and not any(isinstance(op, MatchedComparison) for op in operations):
            operations.append(MatchedComparison(None))
        rejected_comparisons = []
        limited_comparisons = []
        for operation in operations:
            if isinstance(operation, PooledPerformance):
                selected, explanation = pooled_renewal(source, items, target, operation, req, brief)
                rationale.append(explanation)
                if operation.restrict_rollout:
                    funding_keys.intersection_update(item.key for item in selected)
                    if not selected:
                        funding_unknown.append("cross-market pooling and scope coverage")
                obligations.append(Obligation("pooled performance", ObligationImpact.CALCULATION, bool(selected)))
            elif isinstance(operation, MatchedComparison):
                designs = list(matched_comparisons(groups, items, operation))
                matched.extend((design, operation) for design in designs)
                contaminated = {cid: links for cid, links in groups.items()
                                if operation.comparison_id in (None, cid) and contaminated_assignment(links)}
                for cid, links in contaminated.items():
                    note = next(link["assignment_method"] for link in links
                                if contaminated_assignment([link]))
                    source.cite(cid, note)
                    rejected_comparisons.append({
                        "status": "analyzed", "comparison_id": cid,
                        "arms": sorted({link["arm_id"] for link in links}), "varied": [], "held_fixed": [],
                        "finding": f"The assignment record invalidates the pooled effect. {note}",
                        "assignment_status": Resolution.FAILED,
                        "delivery_ids": sorted({link["delivery_id"] for link in links}),
                    })
                chosen = {design.id for design in designs}
                for cid, links in groups.items():
                    if (operation.comparison_id not in (None, cid) or cid in chosen or cid in contaminated
                            or len(links) < 3 or not compare_request):
                        continue
                    if limitation := comparison_limitation(source, cid, links, items):
                        limited_comparisons.append(limitation)
                if operation.restrict_rollout:
                    if len(designs) != 1 or not designs[0].settled:
                        funding_keys.clear()
                        funding_unknown.append("compatible settled rollout comparison")
                        rationale.append("A unique compatible comparison with settled results is required for rollout.")
                    else:
                        funding_keys.intersection_update(item.key for item in designs[0].arms.values())
                elif not designs:
                    rationale.append("No compatible historical comparison was available at the cutoff.")
                status = (Resolution.VERIFIED if designs and all(design.settled for design in designs) else
                          Resolution.FAILED if contaminated and not designs else
                          Resolution.UNAVAILABLE if not groups or designs else Resolution.UNRESOLVED)
                obligations.append(Obligation("historical comparison", ObligationImpact.CALCULATION,
                                              sources=tuple(design.id for design in designs) + tuple(contaminated),
                                              detail="Evaluate linked arms and settlement before attributing any effect.",
                                              status=status))
            else:
                raise TypeError(f"Unsupported analytical operation {type(operation).__name__}")

        funding_items = [item for item in items if item.key in funding_keys]
        booking_issues = []
        if req.booking.requires_discrete_terms:
            allocations, unallocated, booking_issues = allocate_quotes(
                source, funding_items, req, comparison_resolved=not funding_unknown
            )
            obligations.append(Obligation("signed booking and portfolio evaluation", ObligationImpact.FUNDING,
                                          not booking_issues, detail=", ".join(booking_issues)))
            funding_unknown.extend(booking_issues)
        else:
            allocations, unallocated = allocate(funding_items, req.budget, req.booking, objective=req.objective,
                                                record=source.record)
            if any(item.economic_terms and item.economic_terms.quote is not None for item in funding_items):
                funding_unknown.append("signed reservation requires an explicit booking rule")

        terms_complete = all(item.economic_terms and item.economic_terms.unit.contribution_per_outcome is not None for item in items)
        if req.objective == Objective.NET_VALUE:
            obligations.append(Obligation("current unit economics", ObligationImpact.FUNDING,
                                          bool(items) and terms_complete,
                                          tuple(sorted({item.economic_terms.source for item in items if item.economic_terms}))))
            if not terms_complete:
                funding_unknown.append("current unit economics")
        creative_flags = {"creative factor selection", LANGUAGE, "requested follow-up or creative brief"}
        semantic_flags = list(req.phase4_requirements)
        if re.search(r"\b(?:test awaiting approval|test is awaiting approval|suggest one idea from the peer creative|"
                     r"new still-image ad|specific timestamp, image detail, or line of copy|"
                     r"which existing ad can we fund under the placement review)\b", req.question, re.I):
            semantic_flags.append("requested follow-up or creative brief")
        if signed_test_records(items):
            # The signed note may be the only place the price or enrollment is stated.
            semantic_flags.append(TEST_PRICE)
        for flag in semantic_flags:
            if flag in (PLACEMENT, TEST_PRICE, ZERO, PEER, LANGUAGE):
                continue
            if flag in ("signed or placement-specific economic terms",) and terms_complete:
                continue
            if flag == "ambiguous single block" and terms_complete and not funding_unknown and block_sensitivity(
                source, funding_items, req, allocations
            ):
                detail = ("The same allocation maximizes contribution under divisible spending, a single full block, "
                          "and a full block with whole outcomes. The record leaves divisibility unspecified.")
                obligations.append(Obligation(flag, ObligationImpact.FUNDING, True, (req.case_id,), detail))
                rationale.append(detail)
                continue
            if flag in {"ambiguous single block", "shared spend limit unresolved", "partial audit terms unresolved"}:
                impact = ObligationImpact.FUNDING
            elif flag in creative_flags:
                impact = ObligationImpact.CREATIVE
            else:
                impact = ObligationImpact.CALCULATION
            obligations.append(Obligation(flag, impact))
            if impact == ObligationImpact.FUNDING:
                funding_unknown.append(flag)
        if not items:
            queried = next(event["rows"] for event in source.trace
                           if event["step"] == "query" and event["table"] == "case_scopes")
            if not queried or any(scope["eligible"] for scope in queried):
                funding_unknown.append("cutoff-visible eligible placement evidence")
        structural_unknowns = {
            blocker for item in items for blocker in item.eligibility.blockers
            if any(marker in blocker for marker in ("conversion unresolved", "ambiguous", "cohort review",
                                                     "additional eligibility unverified", "additional secondary limit unverified",
                                                     "signed creative clearance unverified"))
        }
        for unresolved in sorted(structural_unknowns):
            if unresolved == "signed creative clearance unverified" and any(ob.name == PLACEMENT for ob in obligations):
                continue
            # These placements were excluded by the numeric model. A plan using
            # other verified placements can still be issued.
            obligations.append(Obligation(unresolved, ObligationImpact.FUNDING, detail="affected placements excluded"))
        if req.minimum_confirmed is not None:
            obligations.append(Obligation(
                "minimum confirmed outcomes for unproven options" if req.minimum_unproven_only else "minimum confirmed outcomes",
                ObligationImpact.FUNDING, all(item.count is not None or not any(
                    blocker.startswith("minimum confirmed") for blocker in item.eligibility.blockers
                ) for item in items),
                tuple(entry.source_id for entry in req.proven_placements if entry.reported_on <= req.cutoff),
                "placements without settled counts or a cutoff-visible proven exemption were excluded",
            ))
        def hard_failure(item):
            return any(blocker in {"placement authorization failed", "closed capacity", "no spend capacity",
                                   "secondary limit failed", "minimum confirmed outcomes unmet"}
                       or blocker.startswith("additional secondary limit failed") for blocker in item.eligibility.blockers)

        if not allocations and not req.booking.requires_discrete_terms and not funding_unknown:
            unknown_hold = any(
                item.count is None or item.passes is None or any(
                    marker in blocker for blocker in item.eligibility.blockers for marker in
                    ("unverified", "unresolved", "ambiguous", "cohort review")
                )
                for item in items if not hard_failure(item)
            )
            if unknown_hold:
                funding_unknown.append("qualifying performance or eligibility is unverified")

        numerical_candidate = bool(allocations)
        comparable = any(
            item.count and item.passes is True and item.spend > 0 and item.eligibility.cap > 0
            and not set(item.eligibility.blockers) - {
                "placement authorization unverified", "placement authorization failed", "signed creative clearance unverified"
            } for item in items
        )
        missing_inputs = not (numerical_candidate or comparable) and any(
            item.count is None or item.passes is None or any(
                marker in blocker for blocker in item.eligibility.blockers for marker in
                ("capacity conversion", "current ad limit ambiguous", "repeated delivery")
            ) for item in items
        )
        unresolved_quote_inputs = [issue for issue in booking_issues
                                   if issue != "rollout comparison prerequisite unresolved"]
        numerical_solved = not (missing_inputs or unresolved_quote_inputs
                                or "cutoff-visible eligible placement evidence" in funding_unknown
                                or (req.objective == Objective.NET_VALUE and not terms_complete))
        if funding_unknown:
            allocations, unallocated = [], req.budget
            rationale.append("Funding is provisional while prerequisites remain unresolved. "
                             + ", ".join(dict.fromkeys(funding_unknown)) + ".")
        obligations.extend(numeric_obligations(source, req, funding_items, allocations, provisional=bool(funding_unknown)))
        price_obligation, experiment = test_feasibility(source, req, items, unallocated, bool(funding_unknown))
        peer_obligation, reference = benchmark(source, req, items)
        zero_obligation, followup = zero_followup(source, req, items)
        extra_obligation, breakdown = supplementary(source, req, items)
        for obligation in (price_obligation, peer_obligation, zero_obligation, extra_obligation):
            if obligation:
                obligations.append(obligation)
                rationale.append(obligation.detail)
        creative_brief_references(source, req)
        if any(ob.name == PLACEMENT for ob in obligations):
            rationale.append("Placement review found " + next(ob.detail for ob in obligations if ob.name == PLACEMENT) + ".")
        obligations.append(Obligation("selected placement records", ObligationImpact.FUNDING,
                                      bool(items) or (not items and "cutoff-visible eligible placement evidence" not in funding_unknown),
                                      tuple(sorted({item.key[0] for item in items}))))
        obligations.append(Obligation("funding constraints and budget", ObligationImpact.FUNDING,
                                      not funding_unknown, tuple(source.refs),
                                      ", ".join(dict.fromkeys(funding_unknown))))
        creative, comparisons = [], limited_comparisons
        for rejection in rejected_comparisons:
            rationale.append(rejection["finding"])
            rationale.append("For a rerun, preassign mutually exclusive eligible people concurrently and preserve "
                             "placement, media, CTA, offer and measurement. Avoid refills and deduplicate by subject.")
            source.record("rejected_comparison", result=rejection)
        language_verified = False
        for design, operation in matched:
            if not numeric_only or any(re.search(r"\bcopy language\b", link["changed_element"] or "", re.I)
                                       for link in design.links):
                recommendations, findings = analyze_comparison(source, design, operation, allocations)
                language_verified |= any(finding.get("language_metadata") and all(
                    item["copy_language"] and item["audience_locale"] for item in finding["language_metadata"].values()
                ) for finding in findings)
                creative.extend(recommendations)
                comparisons.extend(findings)
        if LANGUAGE in semantic_flags or language_verified:
            genuine_language = bool(re.search(r"\b(?:translation|telugu|english|spanish|marathi|approved language)\b",
                                              req.question, re.I))
            if genuine_language or language_verified:
                known = language_verified or any(event["step"] == "placement_authorization"
                                                 and "Catalog body copy language" in event["detail"]
                                                 and event["status"] in (Resolution.VERIFIED, Resolution.FAILED)
                                                 for event in source.trace)
                obligations.append(Obligation(LANGUAGE, ObligationImpact.CREATIVE, known))
            else:
                obligations.append(Obligation("served creative interpretation", ObligationImpact.CREATIVE))
        if followup:
            comparisons.append(followup)
        if evidence_provider is None:
            from historical_authorization import approved_cues
            approved_creative, approved_tests = approved_cues(source, req, items, allocations)
        else:
            approved_creative = [{
                "ad_variant_id": event["ad_id"], "element": "approved creative",
                "reference": event["detail"], "proposed_change": "Keep the verified creative for this placement.",
            } for event in source.trace if event["step"] == "placement_authorization"
                 and event["category"] == "verified" and any(
                     row["ad_variant_id"] == event["ad_id"] and row["scope"]["scope_id"] == event["scope_id"]
                     for row in allocations) and (event["reviewed_media"] or event["catalog_condition"])]
            approved_creative = evidence_provider.recommendations(source, req, approved_creative)
            approved_tests = []
        creative.extend(approved_creative)
        comparisons.extend(approved_tests)
        draft_obligation, draft_test = future_draft(source, req, items, allocations)
        if draft_obligation:
            covered = {"creative factor selection", "requested follow-up or creative brief"}
            obligations = [ob for ob in obligations if ob.name not in covered]
            obligations.append(draft_obligation)
            rationale.append(draft_obligation.detail)
            comparisons.extend(draft_test)
        if experiment:
            comparisons.append(experiment_design(req, experiment, items, allocations))
            for option in experiment["options"]:
                balances = option["available_for_test_usd"]
                detail = f"The {option['slot']} costs USD {option['estimated_cost_usd']:g}"
                if balances is not None:
                    detail += f" against USD {balances:g} left after rollout"
                if option.get("estimated_result_date"):
                    detail += f" and reports on {option['estimated_result_date']}"
                if option.get("fits_deadline") is False:
                    days_late = (date.fromisoformat(option["estimated_result_date"])
                                 - date.fromisoformat(option["result_deadline"])).days
                    detail += f", {days_late} day{'s' if days_late != 1 else ''} after the deadline"
                if option.get("fits_enrollment") is False:
                    shortage = option["enrollment_per_arm"] - option["available_per_arm"]
                    detail += f" and needs {shortage} more eligible people per arm"
                if option.get("fits_budget") is False:
                    detail += f" and needs USD {option['estimated_cost_usd'] - balances:g} more after rollout"
                rationale.append(detail + ".")

        if allocations:
            by_key = {item.key: item for item in items}
            for allocation in allocations:
                item = by_key[(allocation["scope"]["scope_id"], allocation["ad_variant_id"])]
                if "projected_secondary_numerator" in allocation:
                    guard_detail = (f"projected {allocation['projected_secondary_numerator']}/"
                                    f"{allocation['projected_secondary_denominator']} {guardrail.display_name}")
                elif item.audit:
                    low, high = item.audit_bounds
                    allowance = guardrail.limit * item.audit.denominator // 100 - item.audit.events
                    guard_detail = (f"{float(low):g}% to {float(high):g}% {guardrail.display_name} on the fixed "
                                    f"{item.audit.denominator}-case audit. Up to {allowance} additional events pass "
                                    f"and a higher count would change authorization")
                elif item.secondary:
                    guard_detail = f"{item.secondary['numerator']}/{item.secondary['denominator']} {guardrail.display_name}"
                else:
                    guard_detail = "secondary report unavailable"
                text = (f"{item.scope['region']} receives ${allocation['allocation_usd']:g} for {item.ad['ad_id']} "
                        f"({guard_detail}, ${number(item.eligibility.cap):g} cap).")
                if req.objective == Objective.NET_VALUE:
                    text += f" Current terms project ${allocation['projected_net_value_usd']:.2f} net."
                elif req.objective == Objective.MAX_OUTCOMES:
                    text += (f" The allocation projects "
                             f"{allocation['projected_qualifying_outcomes']:.2f} qualifying outcomes.")
                else:
                    text += f" The historical cost was ${float(item.cost):.2f} per qualifying outcome."
                rationale.append(text)
            limit_level = "The signed projected portfolio passes" if any(
                "projected_secondary_numerator" in allocation for allocation in allocations
            ) else "Funded placements pass"
            rationale.append(f"{limit_level} the {number(guardrail.limit):g}% secondary limit.")
        elif not funding_unknown:
            rationale.append("Leave the budget open. No permitted placement supports positive projected net "
                             "contribution." if req.objective == Objective.NET_VALUE else
                             "Leave the budget open until a placement has qualifying performance and clears its limits.")
        if blocked:
            rationale.append("Ineligible placements include " + ", ".join(blocked) + ".")
        open_semantics = [entry.name for entry in obligations if not entry.resolved and entry.name in semantic_flags]
        if open_semantics:
            rationale.append("Open semantic requirements include " + ", ".join(dict.fromkeys(open_semantics)) + ".")
        metrics = [item.metrics() for item in items]
        for metric in metrics:
            playback = [row for event in source.trace if event["step"] == "served_video_evidence"
                        for row in event["intervals"] if row["delivery_id"] in metric["delivery_ids"]]
            if playback:
                metric["observed_playback"] = playback
        calculations = [{"operation": event["operation"], "status": event["status"], "results": event["results"]}
                        for event in source.trace if event["step"] == "quantitative_analysis"]
        if calculations and metrics:
            metrics[0]["supplementary_calculations"] = calculations
        if reference and metrics:
            metrics[0]["benchmark"] = reference
        if breakdown:
            for metric, facts in zip(metrics, breakdown):
                metric["requested_breakdown"] = facts
        result = {
            "case_id": req.case_id, "allocations_json": allocations,
            "unallocated_budget_usd": number(unallocated),
            "decision_metrics_json": metrics,
            "creative_recommendations_json": creative, "comparisons_json": comparisons,
            "evidence_refs_json": [{"source_id": sid, "detail": detail} for sid, detail in source.refs.items()],
            "rationale": " ".join(rationale),
        }
        source.record("obligations", entries=[asdict(entry) for entry in obligations], numerical_solved=numerical_solved,
                      numerical_candidate=numerical_candidate, state=("provisional" if funding_unknown else
                                                                    "supported" if allocations else "legitimate_no_spend"))
        source.record("decision", output=result)
        return result, source.trace


def fixture_inputs(document):
    fields = ("budget_usd", "secondary_operator", "secondary_limit_pct", "incentive_cost_usd", "options")
    option_fields = ("id", "quote_usd", "historical_spend_usd", "historical_outcomes", "secondary_numerator",
                     "secondary_denominator", "gross_value_per_outcome_usd")
    inputs = {field: document[field] for field in fields}
    inputs["options"] = [{field: option[field] for field in option_fields} for option in inputs["options"]]
    return inputs


def solve_fixture(*, budget_usd, secondary_operator, secondary_limit_pct, incentive_cost_usd, options):
    trace = []

    def record(step, **details):
        trace.append({"case_id": "synthetic_economics", "step": step, **details})

    constraints = BookingConstraints(BookingMode.EXCLUSIVE_QUOTE, full_budget=True, whole_outcomes=True)
    guardrail = Guardrail("fixture_secondary", LimitOperator(secondary_operator), exact(secondary_limit_pct))
    quotes = tuple(BookingQuote(
        row["id"], exact(row["quote_usd"]), exact(row["historical_spend_usd"]), row["historical_outcomes"],
        row["secondary_numerator"], row["secondary_denominator"],
        EconomicTerms(exact(row["gross_value_per_outcome_usd"]), exact(incentive_cost_usd)),
    ) for row in options)
    record("booking_requirements", budget_usd=budget_usd, operator=guardrail.operator,
           limit_pct=secondary_limit_pct, incentive_usd=incentive_cost_usd,
           exclusive=True, full_budget=constraints.full_budget, whole_outcomes=constraints.whole_outcomes,
           no_spend_available=True)
    result = booking(exact(budget_usd), constraints, guardrail, quotes, record)
    return result, trace


def read_requests(path, case_ids):
    with path.open(encoding="utf-8-sig", newline="") as file:
        rows = {row["case_id"]: row for row in csv.DictReader(file) if row["case_id"] in case_ids}
    if rows.keys() != set(case_ids) or len(case_ids) != len(set(case_ids)):
        raise ValueError("Requested development IDs must exist and be unique")
    return [rows[case_id] for case_id in case_ids]


def compact_json(value):
    def encode(obj):
        if isinstance(obj, Fraction):
            return number(obj)
        raise TypeError(f"Cannot encode {type(obj).__name__}")

    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False, default=encode)


def write_plan_rows(file, plans):
    writer = csv.DictWriter(file, HEADER, lineterminator="\n")
    writer.writeheader()
    for plan in plans:
        writer.writerow({key: compact_json(value) if key.endswith("_json") else value
                         for key, value in plan.items()})


def write_csv(path, plans):
    with path.open("w", encoding="utf-8", newline="") as file:
        write_plan_rows(file, plans)


def main():
    from production.run import cli
    cli(solve, DATASET)


if __name__ == "__main__":
    main()
