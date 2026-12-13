"""Placement facts and allocation under divisible or one-placement caps."""

from collections import defaultdict
from dataclasses import dataclass, replace
from fractions import Fraction
from itertools import groupby
import re

from economics import ResolvedTerms, account_value_terms, current_terms
from eligibility import Eligibility, assess_placement, current_shared_limits, signed_creative_condition
from evidence import assignment_basis, measurement_signature
from metrics import cost_per_outcome, primary_metric, report_status, secondary_metric
from requirements import (BookingConstraints, BookingMode, LimitOperator, Objective, PartialAudit,
                          PooledPerformance, Requirements, Resolution, exact, number)
from optimization import BudgetModel, Rate, SpendCap, capacity_cents, dollars, optimize_divisible, quote_cents
from semantic import language_of_copy


@dataclass
class Placement:
    scope: dict
    ad: dict
    delivery: dict
    outcome: dict | None
    secondary: dict | None
    limit: dict | None
    req: Requirements
    needs_cohort_review: bool = False
    limit_ambiguous: bool = False
    cohort_delivery_ids: tuple[str, ...] = ()
    cohort_delivery_dates: tuple[str, ...] = ()
    pooling_source: str | None = None
    audit: PartialAudit | None = None
    unresolved_audit: bool = False
    additional_reports: tuple[dict | None, ...] = ()
    economic_terms: ResolvedTerms | None = None
    authorization: Resolution | None = None

    @property
    def delivery_ids(self):
        return self.cohort_delivery_ids or (self.delivery["delivery_id"],)

    @property
    def delivery_dates(self):
        return self.cohort_delivery_dates or (self.delivery["delivery_date"],)

    @property
    def key(self):
        return self.scope["scope_id"], self.ad["ad_id"]

    @property
    def spend(self):
        return exact(self.delivery["spend_usd"])

    @property
    def count(self):
        return self.outcome["count"] if report_status(self.outcome, "count") == "confirmed" else None

    @property
    def cost(self):
        return cost_per_outcome(self.spend, self.count)

    @property
    def rate(self):
        return secondary_metric(self.secondary).value

    @property
    def passes(self):
        if self.audit and self.audit.require_worst_case:
            low, high = self.audit_bounds
            endpoint = high if self.req.guardrail.operator == LimitOperator.CEILING else low
            return self.req.guardrail.check(endpoint)
        return self.req.guardrail.check(self.rate)

    @property
    def audit_bounds(self):
        return (Fraction(100 * self.audit.events, self.audit.denominator),
                Fraction(100 * self.audit.maximum_events, self.audit.denominator))

    @property
    def eligibility(self) -> Eligibility:
        # A reservation uses historical qualifying counts and the current quote.
        primary = self.cost if self.economic_terms and self.economic_terms.quote is not None else self.primary.value
        return assess_placement(self.scope, self.limit, self.req, primary, self.passes,
                                ad_id=self.key[1], count=self.count, needs_cohort_review=self.needs_cohort_review,
                                limit_ambiguous=self.limit_ambiguous, unresolved_audit=self.unresolved_audit,
                                additional_checks=((row["name"], row["meets_limit"]) for row in self.extra_metrics()),
                                capacity_included=bool(self.economic_terms and self.economic_terms.capacity_included),
                                authorization=self.authorization)

    @property
    def primary(self):
        terms = self.economic_terms
        unit = terms.unit if terms and terms.quote is None else self.req.economics
        metric = primary_metric(self.req.objective, self.spend, self.outcome, unit)
        if terms and terms.quote is None and terms.unit != self.req.economics and metric.value is not None:
            return replace(metric, status="projected")
        return metric

    def extra_metrics(self):
        result = []
        for rule, report in zip(self.req.additional_guardrails, self.additional_reports, strict=True):
            reading = secondary_metric(report)
            result.append({**reading.as_json(rule.metric), "operator": rule.operator, "limit": number(rule.limit),
                           "meets_limit": rule.check(reading.value), "window_days": report["window_days"] if report else None,
                           "numerator": report["numerator"] if reading.value is not None else None,
                           "denominator": report["denominator"] if report else None})
        return result

    @property
    def return_per_dollar(self) -> Fraction | None:
        if not self.count or self.spend <= 0:
            return None
        rate = self.count / self.spend
        if self.req.objective == Objective.NET_VALUE:
            return self.economic_terms.unit.net_contribution(rate, 1) if self.economic_terms else None
        return rate

    def metrics(self):
        guardrail = self.req.guardrail
        secondary = secondary_metric(self.secondary)
        result = {
            "ad_variant_id": self.ad["ad_id"], "scope": {"scope_id": self.key[0]},
            "delivery_ids": list(self.delivery_ids),
            "spend_usd": number(self.spend), "qualifying_outcomes": self.count,
            "primary": self.primary.as_json(self.req.objective),
            "secondary": {
                **secondary.as_json(guardrail.metric),
                "operator": guardrail.operator, "limit": number(guardrail.limit), "meets_limit": self.passes,
                "numerator": self.secondary["numerator"] if secondary.value is not None else None,
                "denominator": self.secondary["denominator"] if self.secondary else None,
                "window_days": self.secondary["window_days"] if self.secondary else None,
            },
        }
        if self.pooling_source:
            result["cohort_evidence_source_id"] = self.pooling_source
        if self.economic_terms and (self.economic_terms.quote is not None or self.economic_terms.unit != self.req.economics):
            terms = self.economic_terms
            result["economic_terms"] = {
                "source_id": terms.source, "unit_value_usd": number(terms.unit.unit_value_usd),
                "value_basis": terms.unit.basis, "effective_net_per_outcome_usd": number(terms.unit.contribution_per_outcome),
                "quote_usd": number(terms.quote), "media_included": terms.unit.media_included,
            }
        if self.req.additional_guardrails:
            result["additional_secondary"] = self.extra_metrics()
        if self.audit:
            low, high = self.audit_bounds
            result["secondary"].update(status="partial_window", best_case_pct=number(low), worst_case_pct=number(high),
                                       adjudicated=self.audit.adjudicated, numerator=self.audit.events)
            if guardrail.operator == LimitOperator.CEILING:
                allowance = guardrail.limit * self.audit.denominator // 100 - self.audit.events
                result["secondary"]["additional_events_allowed"] = allowance
        return result


def aggregate_placement(members, source_id):
    """Reconstruct one placement after an external cohort proof has been established."""
    first = members[0]
    delivery_ids = tuple(sorted({did for item in members for did in item.delivery_ids}))
    if (len(delivery_ids) != len(members) or len({item.key for item in members}) != 1
            or any(not item.outcome or not item.secondary or item.audit for item in members)
            or len({measurement_signature(item.outcome) for item in members}) != 1
            or len({(item.secondary["metric"], item.secondary["window_days"]) for item in members}) != 1
            or any(item.secondary["window_days"] is None for item in members)):
        return None
    outcome = dict(first.outcome)
    outcome["count"] = sum(item.count for item in members) if all(item.count is not None for item in members) else None
    outcome["settles_on"] = max((item.outcome["settles_on"] for item in members if item.outcome["settles_on"]), default=None)
    outcome["partial_window"] = any(item.outcome.get("partial_window") for item in members)

    secondary = dict(first.secondary)
    secondary["settles_on"] = max((item.secondary["settles_on"] for item in members if item.secondary["settles_on"]), default=None)
    if all(item.rate is not None for item in members):
        secondary["numerator"] = sum(item.secondary["numerator"] for item in members)
        secondary["denominator"] = sum(item.secondary["denominator"] for item in members)
    else:
        secondary["numerator"] = secondary["denominator"] = None
    additional = []
    for reports in zip(*(item.additional_reports for item in members), strict=True):
        if (any(not report or secondary_metric(report).value is None for report in reports)
                or len({report["window_days"] for report in reports}) != 1 or reports[0]["window_days"] is None):
            additional.append(None)
        else:
            additional.append({**reports[0], "numerator": sum(r["numerator"] for r in reports),
                               "denominator": sum(r["denominator"] for r in reports)})
    return replace(first, delivery={**first.delivery, "spend_usd": sum(item.spend for item in members)},
                   outcome=outcome, secondary=secondary, cohort_delivery_ids=delivery_ids,
                   cohort_delivery_dates=tuple(sorted({date for item in members for date in item.delivery_dates})),
                   pooling_source=source_id, additional_reports=tuple(additional))


def group_placements(source, items, req):
    by_key = defaultdict(list)
    for item in items:
        by_key[item.key].append(item)
    if all(len(group) == 1 for group in by_key.values()):
        return items
    comparisons = source.comparisons(req.cutoff)
    grouped = []
    for group in by_key.values():
        if len(group) == 1:
            grouped.extend(group)
            continue
        ids = {item.delivery["delivery_id"] for item in group}
        certificates = [c for c in req.cohort_certificates if c.reported_on <= req.cutoff and set(c.delivery_ids) == ids]
        proof = None
        if certificates:
            latest = max(c.reported_on for c in certificates)
            current = [c for c in certificates if c.reported_on == latest]
            if all(c.independent and c.deduplicated for c in current):
                proof = min(c.source_id for c in current)
        else:
            for comparison_id, links in comparisons.items():
                relevant = [link for link in links if link["delivery_id"] in ids]
                if ({link["delivery_id"] for link in relevant} == ids
                        and len({link["arm_id"] for link in relevant}) == 1
                        and assignment_basis(links) == "audited disjoint roster"):
                    proof = comparison_id
                    break
        pooled = aggregate_placement(group, proof) if proof else None
        if pooled:
            source.cite(proof, f"Independent assignees and deduplicated counts for {', '.join(pooled.delivery_ids)}.")
            source.record("cohort_aggregation", source_id=proof, delivery_ids=list(pooled.delivery_ids), metrics=pooled.metrics())
            grouped.append(pooled)
        else:
            for item in group:
                item.needs_cohort_review = True
            grouped.extend(group)
    return grouped


def placements(source, req: Requirements, *, obligations=None, reviewed_media=True, condition_gate=None,
               evidence_provider=None):
    scopes = source.scopes()
    target = set()
    items = []
    limits = {}
    dated_account = account_value_terms(req)
    for rule in current_shared_limits(req).values():
        source.record("shared_spend_limit", source_id=rule.source_id, ad_ids=rule.ad_ids, scope_ids=rule.scope_ids,
                      amount_usd=number(rule.amount), published=rule.reported_on, effective=rule.effective_on)
        if rule.source_id != req.case_id:
            source.cite(rule.source_id, "Current shared spend limit.")
    for term in (*req.capacity_conversions, *req.eligibility_gates, *req.proven_placements):
        if term.reported_on <= req.cutoff:
            source.cite(term.source_id, "Reported capacity or eligibility terms.")
    for scope in scopes:
        sid = scope["scope_id"]
        source.cite(sid, f"{scope['region']}, {scope['audience']}, {scope['channel']}: "
                         f"eligibility={bool(scope['eligible'])}, scope cap={scope['max_spend_usd']}.")
        if not scope["eligible"] or not req.scopes.accepts(scope, req.question):
            source.record("excluded_scope", scope_id=sid, reason=(
                "ineligible scope" if not scope["eligible"] else "scope outside request requirements"
            ))
            continue
        target.add(sid)
        for delivery, ad in source.client_deliveries(sid, req.campaign_id, req.cutoff):
            did, ad_id = delivery["delivery_id"], ad["ad_id"]
            outcome = source.outcome(did, req.outcome, req.cutoff)
            secondary = source.secondary(did, req.guardrail, req.cutoff)
            additional = tuple(source.secondary(did, rule, req.cutoff) for rule in req.additional_guardrails)
            key = sid, ad_id
            if key not in limits:
                limits[key] = source.ad_limit(sid, ad_id, req.cutoff)
            limit = limits[key]
            terms = current_terms(req, sid, ad_id, limit, dated_account)
            if terms and terms.source != req.case_id and (not limit or terms.source != limit["limit_id"]):
                source.cite(terms.source, "Current placement contribution terms.")
            source.cite(did, f"{ad_id} spent ${delivery['spend_usd']:.2f} in {scope['region']}.")
            if outcome:
                detail = outcome["measurement_definition"] or "Exact outcome event defined in the brief."
                source.cite(outcome["report_id"], f"{did}: {outcome['event']} count {outcome['count']}. {detail}")
            for report in (secondary, *additional):
                if report:
                    source.cite(report["report_id"], f"{did}: {report['numerator']}/{report['denominator']} "
                                f"over {report['window_days']} days. Expected settlement: {report['settles_on']}.")
            if limit:
                source.cite(limit["limit_id"], f"Current {sid}/{ad_id} limit from {limit['effective_on']}: "
                            f"USD {limit['max_spend_usd']}, capacity {limit['remaining_capacity']}. {limit['reason']}")
            items.append(Placement(scope, ad, delivery, outcome, secondary, limit, req,
                                   limit_ambiguous=key in source.ambiguous_limits, additional_reports=additional,
                                   economic_terms=terms))
    if audit := req.partial_audit:
        matches = [item for item in items if item.secondary and item.secondary["numerator"] is None
                   and item.secondary["settles_on"] and item.secondary["denominator"] == audit.denominator
                   and audit.ad_id in (None, item.key[1])
                   and audit.copy_language in (None, language_of_copy(item.ad["ad_copy"]))]
        if len(matches) == 1:
            matches[0].audit = audit
            source.record("partial_audit", source_id=req.case_id, delivery_id=matches[0].delivery["delivery_id"],
                          secondary_report_id=matches[0].secondary["report_id"], metrics=matches[0].metrics()["secondary"])
        else:
            source.record("unresolved_partial_audit", candidates=[item.delivery["delivery_id"] for item in matches])
            for item in items:
                item.unresolved_audit = True
    items = group_placements(source, items, req)
    if obligations is not None:
        if evidence_provider is not None:
            placement_obligation = evidence_provider.authorization(source, req, items)
        else:
            from historical_authorization import authorization
            placement_obligation = authorization(source, req, items, signed_creative_condition,
                                                 reviewed_media=reviewed_media, condition_gate=condition_gate)
        if placement_obligation:
            obligations.append(placement_obligation)
    for item in items:
        eligibility = item.eligibility
        source.record("placement", metrics=item.metrics(), scope_eligible=bool(item.scope["eligible"]),
                      effective_cap_usd=number(eligibility.cap), blockers=list(eligibility.blockers),
                      objective_return_per_dollar=number(item.return_per_dollar))
    return items, target, [row["region"] for row in scopes if not row["eligible"]]


def spend_model(items, budget, constraints: BookingConstraints, *, standalone_caps=None):
    caps = []
    by_scope = defaultdict(set)
    for item in items:
        by_scope[item.key[0]].add(item.key)
        cap = standalone_caps[item.key] if standalone_caps is not None else item.eligibility.cap
        caps.append(SpendCap(frozenset((item.key,)), max(0, capacity_cents(cap)), str(item.key)))
    for item in items:
        scope, _ = item.key
        cap = item.scope["max_spend_usd"]
        if scope in by_scope and cap is not None:
            caps.append(SpendCap(frozenset(by_scope.pop(scope)), max(0, capacity_cents(exact(cap))), scope))
    if items:
        for rule in current_shared_limits(items[0].req).values():
            members = frozenset(item.key for item in items if rule.applies(*item.key))
            if members:
                caps.append(SpendCap(members, max(0, capacity_cents(rule.amount)), rule.source_id))
    return BudgetModel(quote_cents(exact(budget)), tuple(caps), constraints)


def allocate(items, budget, constraints: BookingConstraints, *, objective=None, record=None):
    if constraints.requires_discrete_terms:
        raise ValueError("This booking requires discrete terms")
    rates = {}
    for item in items:
        if not item.eligibility.blockers and item.count and item.spend > 0:
            unit = item.economic_terms.unit.contribution_per_outcome if item.economic_terms else None
            rates[item.key] = Rate(item.count / item.spend, unit,
                                   item.economic_terms.unit.media_included if item.economic_terms else False)
    objective = objective or (items[0].req.objective if items else Objective.COST_PER_OUTCOME)
    model = spend_model(items, budget, constraints)
    amounts, method = optimize_divisible(model, rates, objective)
    allocations = []
    for (scope, ad), cents in amounts.items():
        rate = rates[(scope, ad)]
        allocation = {"ad_variant_id": ad, "scope": {"scope_id": scope}, "allocation_usd": dollars(cents)}
        if objective != Objective.COST_PER_OUTCOME:
            allocation["projected_qualifying_outcomes"] = number(Fraction(cents, 100) * rate.outcomes_per_usd)
        if objective == Objective.NET_VALUE:
            allocation["projected_net_value_usd"] = number(Fraction(cents, 100) * rate.net_per_usd)
        allocations.append(allocation)
    remaining = Fraction(model.budget - sum(amounts.values()), 100)
    model.check_serialized(allocations, number(remaining), amounts)
    if record:
        record("optimization", method=method, eligible_rate_count=len(rates), amount_count=len(amounts),
               constraints_verified=True, objective=objective)
    return allocations, remaining


def pooled_renewal(source, items, target, operation: PooledPerformance, req: Requirements, brief):
    qualification = next((line.partition("**Qualifying outcome**")[2].strip()
                          for line in brief.splitlines() if "**Qualifying outcome**" in line), "")
    if len(target) < 2 or not re.search(
        r"\b(?:first|one)\b[^.]*\bper (?:person|household|order|user) across the campaign\b", qualification, re.I
    ):
        return [], "Pooled renewal requires multiple approved scopes and a campaign-wide deduplication definition."

    def cost(group):
        return sum(item.spend for item in group) / sum(item.count for item in group)

    groups = groupby(sorted(items, key=lambda item: item.key[1]), key=lambda item: item.key[1])
    usable = []
    for _, group in groups:
        members = list(group)
        if (
            {item.key[0] for item in members} == target
            and len({item.scope[operation.distinct_by] for item in members}) == len(target)
            and all(item.cost is not None and item.spend > 0 and not item.eligibility.blockers for item in members)
            and len({measurement_signature(item.outcome) for item in members}) == 1
        ):
            usable.append(members)
    if not usable:
        return [], "No single ad has eligible, compatible and confirmed results in every requested scope."
    selected = min(usable, key=lambda group: (cost(group), group[0].key[1]))
    spend = sum(item.spend for item in selected)
    count = sum(item.count for item in selected)
    ad_id = selected[0].key[1]
    pool = {"ad_variant_id": ad_id, "delivery_ids": [did for item in selected for did in item.delivery_ids],
            "spend_usd": number(spend), "qualifying_outcomes": count, "cost_per_outcome": number(spend / count)}
    explanation = (f"Renew {ad_id} across the approved placements. ${float(spend):.2f} divided by "
                   f"{count} qualifying outcomes is ${float(spend / count):.2f} each.")
    if contrast := operation.funnel:
        reports = []
        for did in pool["delivery_ids"]:
            report = source.outcome(did, contrast.report, req.cutoff)
            if report_status(report, "count") != "confirmed":
                continue
            source.cite(report["report_id"], f"{report['delivery_id']}: {report['count']} {contrast.report.display_name}.")
            reports.append(report)
        definitions = {(report["event"], report["measurement_definition"]) for report in reports}
        total = sum(report["count"] for report in reports) if len(reports) == len(pool["delivery_ids"]) and len(definitions) == 1 else None
        pool[contrast.total_key] = total
        pool[contrast.cost_key] = number(spend / total) if total else None
        if total is None:
            explanation += f" A complete {contrast.report.display_name} count is unavailable for these deliveries."
        else:
            cost_detail = f" (${float(spend / total):.2f} per {contrast.unit_label})" if total else ""
            explanation += f" The same deliveries reported {total} {contrast.report.display_name}{cost_detail}."
        explanation += f" The campaign brief defines a qualifying outcome this way. {qualification}"
    source.cite(ad_id, "Same campaign ad in both approved deliveries. " + selected[0].ad["ad_copy"])
    source.record("pooled_renewal", **pool)
    return selected, explanation
