"""Numerical operations over cutoff-visible placement evidence and forecasts."""

from collections import defaultdict
from dataclasses import replace
from fractions import Fraction

from decision import allocate, spend_model
from metrics import report_status
from requirements import LimitOperator, NumericKind, Obligation, ObligationImpact, exact, number


def evidence_refs(source, items):
    ids = {did for item in items for did in item.delivery_ids}
    for event in source.trace:
        filters = event.get("filters", {})
        if event["step"] == "snapshot" and filters.get("delivery_id") in ids and event["selected"]:
            ids.add(event["selected"])
    ids.update(item.economic_terms.source for item in items if item.economic_terms)
    ids.update(item.pooling_source for item in items if item.pooling_source)
    return tuple(sorted(ids))


def event_headroom(limit, operator, n, d):
    if not d or n is None:
        return None
    boundary = limit * d / 100
    return boundary.__floor__() - n if operator == LimitOperator.CEILING else n - boundary.__ceil__()


def numeric_obligations(source, req, items, allocations, *, provisional=False):
    obligations = []
    allocation_by_key = {(row["scope"]["scope_id"], row["ad_variant_id"]): row for row in allocations}
    by_key = {item.key: item for item in items if not item.needs_cohort_review}
    refs = evidence_refs(source, items)
    for operation in req.numeric_operations:
        results, complete, detail = [], True, ""
        if operation.kind == NumericKind.HEADROOM:
            for item in items:
                sec = item.metrics()["secondary"]
                n, d = sec["numerator"], sec["denominator"]
                rate = item.rate
                if rate is None and item.audit:
                    low, high = item.audit_bounds
                    rate = high if req.guardrail.operator == LimitOperator.CEILING else low
                if rate is None:
                    complete = False
                    continue
                margin = req.guardrail.limit - rate if req.guardrail.operator == LimitOperator.CEILING else rate - req.guardrail.limit
                results.append({"delivery_ids": list(item.delivery_ids), "percentage_point_margin": number(margin),
                                "adjudicated_event_headroom": event_headroom(req.guardrail.limit, req.guardrail.operator, n, d)})
        elif operation.kind == NumericKind.SENSITIVITY:
            for item in items:
                if item.count is None:
                    complete = False
                    continue
                values = []
                for count in (max(0, item.count - operation.outcome_delta), item.count + operation.outcome_delta):
                    value = item.spend / count if count else None
                    values.append({"qualifying_outcomes": count, "cost_per_outcome": number(value)})
                alternatives = []
                if item.rate is not None:
                    n, d = item.secondary["numerator"], item.secondary["denominator"]
                    for count in (max(0, n - operation.outcome_delta), min(d, n + operation.outcome_delta)):
                        rate = Fraction(count * 100, d)
                        alternatives.append({"secondary_events": count, "secondary_rate_pct": number(rate),
                                             "meets_limit": req.guardrail.check(rate)})
                results.append({"delivery_ids": list(item.delivery_ids), "alternatives": values,
                                "secondary_at_fixed_denominator": alternatives})
        elif operation.kind == NumericKind.COUNTERFACTUAL:
            if operation.counterfactual_budget is None and any(item.audit for item in items):
                for item in items:
                    if not item.audit or req.guardrail.operator != LimitOperator.CEILING:
                        continue
                    limit = req.guardrail.limit * item.audit.denominator // 100
                    next_rate = Fraction(100 * (limit + 1), item.audit.denominator)
                    results.append({"delivery_ids": list(item.delivery_ids), "first_failing_event_count": limit + 1,
                                    "first_failing_rate_pct": number(next_rate)})
                complete = bool(results)
            elif operation.counterfactual_budget is None:
                complete = False
                detail = "no explicit alternative budget or changed terms"
            elif req.booking.requires_discrete_terms or provisional or not items:
                complete = False
                detail = "counterfactual depends on unresolved funding or different signed terms"
            else:
                revised = [replace(item, req=replace(item.req, budget=operation.counterfactual_budget)) for item in items]
                candidate, left = allocate(revised, operation.counterfactual_budget, req.booking, objective=req.objective)
                volume = Fraction()
                for allocation in candidate:
                    key = allocation["scope"]["scope_id"], allocation["ad_variant_id"]
                    baseline = by_key[key]
                    volume += exact(allocation["allocation_usd"]) * baseline.count / baseline.spend
                results.append({"budget_usd": number(operation.counterfactual_budget),
                                "placements": len(candidate), "projected_outcomes": number(volume),
                                "unallocated_usd": number(left)})
        elif operation.kind == NumericKind.FORECAST:
            outcomes = Fraction()
            spend = Fraction()
            complete = not provisional
            for key, row in allocation_by_key.items():
                amount = exact(row["allocation_usd"])
                item = by_key.get(key)
                if req.booking.requires_discrete_terms and "projected_qualifying_outcomes" in row:
                    estimate = exact(row["projected_qualifying_outcomes"])
                elif item and item.spend > 0 and item.count is not None:
                    estimate = amount * item.count / item.spend
                else:
                    complete = False
                    continue
                outcomes += estimate
                spend += amount
            results.append({"projected_outcomes": number(outcomes), "projected_spend_usd": number(spend),
                            "projected_cost_per_outcome": number(spend / outcomes) if outcomes else None})
        elif operation.kind == NumericKind.ECONOMICS:
            for item in items:
                terms = item.economic_terms
                if not terms or terms.unit.contribution_per_outcome is None:
                    complete = False
                    continue
                row = allocation_by_key.get(item.key)
                forecast = None
                if item.count is not None and item.spend > 0:
                    proposed = terms.quote if terms.quote is not None else item.eligibility.cap
                    count = proposed * item.count / item.spend
                    if terms.quote is not None and req.booking.whole_outcomes:
                        count = count.__floor__()
                    forecast = terms.unit.net_contribution(count, proposed)
                results.append({"scope_id": item.key[0], "ad_id": item.key[1], "source_id": terms.source,
                                "value_basis": terms.unit.basis, "unit_contribution_usd": number(terms.unit.contribution_per_outcome),
                                "quote_usd": number(terms.quote),
                                "net_at_quote_or_individual_cap_usd": number(forecast),
                                "projected_net_value_usd": row.get("projected_net_value_usd") if row else None})
        elif operation.kind == NumericKind.FUNNEL:
            for item in items:
                counts = []
                for did in item.delivery_ids:
                    report = source.outcome(did, operation.funnel, req.cutoff) if operation.funnel else None
                    if report_status(report, "count") == "confirmed":
                        counts.append(report["count"])
                        source.cite(report["report_id"], f"{did} recorded {report['count']} {operation.funnel.display_name}.")
                if len(counts) == len(item.delivery_ids) and item.count is not None:
                    results.append({"delivery_ids": list(item.delivery_ids), "funnel_count": sum(counts),
                                    "qualifying_count": item.count})
                else:
                    complete = False
        elif operation.kind == NumericKind.CAPACITY:
            model = spend_model(items, req.budget, req.booking)
            spent = defaultdict(Fraction)
            for key, row in allocation_by_key.items():
                spent[key] = exact(row["allocation_usd"]) * 100
            for cap in model.caps:
                headroom = cap.cents - sum(spent[key] for key in cap.members)
                results.append({"source": cap.source, "monetary_headroom_usd": number(Fraction(headroom, 100))})
            complete = not provisional and not any(
                "capacity conversion" in blocker for item in items for blocker in item.eligibility.blockers
            )
            for item in items:
                if not item.limit or item.limit["remaining_capacity"] is None:
                    continue
                units = Fraction(item.limit["remaining_capacity"])
                converters = {rule.units_per_usd for rule in req.capacity_conversions
                              if (rule.scope_id, rule.ad_id) == item.key and rule.reported_on <= req.cutoff
                              and rule.units_per_usd > 0}
                if spent[item.key] and len(converters) != 1:
                    remaining = None
                    complete = False
                else:
                    remaining = units - spent[item.key] / 100 * next(iter(converters), Fraction())
                results.append({"source": item.limit["limit_id"], "scope_id": item.key[0], "ad_id": item.key[1],
                                "remaining_fulfillment_units": number(remaining)})
        if not results and not detail:
            detail = "relevant numeric evidence unavailable"
        if operation.kind == NumericKind.FUNNEL:
            refs = evidence_refs(source, items)
        status = "resolved" if complete and results else "partial" if results else "unresolved"
        source.record("quantitative_analysis", operation=operation.kind, status=status, evidence=list(refs),
                      detail=detail, results=results)
        obligations.append(Obligation(operation.kind, ObligationImpact.CALCULATION, status == "resolved", refs, detail))
    return obligations
