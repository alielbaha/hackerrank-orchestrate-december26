"""Check placement evidence and current limits before allowing any spend."""

from dataclasses import dataclass
from fractions import Fraction
import re

from requirements import Objective, Requirements, Resolution, exact


@dataclass(frozen=True)
class Eligibility:
    cap: Fraction
    blockers: tuple[str, ...]


def current_shared_limits(requirements: Requirements):
    current = {}
    for limit in requirements.shared_limits:
        if max(limit.reported_on, limit.effective_on) > requirements.cutoff:
            continue
        key = tuple(sorted(set(limit.ad_ids))), tuple(sorted(set(limit.scope_ids)))
        latest = current.get(key)
        version = limit.effective_on, limit.reported_on
        if latest is None or version > (latest.effective_on, latest.reported_on):
            current[key] = limit
        elif version == (latest.effective_on, latest.reported_on) and limit.amount != latest.amount:
            raise ValueError(f"Conflicting current shared limits for {key}")
    return current


def signed_creative_condition(limit):
    if not limit or not limit["reason"]:
        return False
    text = limit["reason"].lower()
    return bool(re.search(
        r"\bsigned trafficking handoff\b|\bonly cleared render\b|\b(?:must|keep)\b[^.]{0,65}\bvisible\b|"
        r"\b(?:reserve|cleared) only\b[^.]{0,65}\b(?:if|creative|caption|artwork|pdf|visible)\b|"
        r"\b(?:slot|placement) (?:requires|needs|must)\b[^.]{0,65}\b(?:legible|visible|footage|caption|shot)\b|"
        r"\bkeep both\b[^.]{0,150}\bvisible\b|\bmaximum [\d.]+[- ]second video slot\b|"
        r"\b(?:artwork must|current pickup card must|single served cocoa-topped cup|"
        r"same placement sign-off|silent graphic cut|caption-only placement|"
        r"consideration page uses|direct-booking flight uses|swipe inventory is signed)\b",
        text,
    ))


def assess_placement(
    scope, limit, requirements: Requirements, primary: Fraction | None, guardrail_passed: bool | None,
    *, ad_id=None, count=None, needs_cohort_review: bool = False, limit_ambiguous=False, unresolved_audit=False,
    additional_checks=(), capacity_included=False, authorization=None,
) -> Eligibility:
    reasons = []
    if not scope["eligible"]:
        reasons.append("ineligible scope")
    if not requirements.scopes.accepts(scope, requirements.question):
        reasons.append("scope outside request requirements")
    if primary is None:
        reasons.append("no cost per confirmed outcome" if requirements.objective == Objective.COST_PER_OUTCOME
                       else "primary metric unavailable")
    if guardrail_passed is not True:
        reasons.append("secondary limit failed" if guardrail_passed is False else "secondary limit unverified")
    for metric, outcome in additional_checks:
        if outcome is not True:
            status = "failed" if outcome is False else "unverified"
            reasons.append(f"additional secondary limit {status}: {metric}")
    proven = requirements.minimum_unproven_only and any(
        entry.scope_id == scope["scope_id"] and entry.ad_id == ad_id and entry.reported_on <= requirements.cutoff
        for entry in requirements.proven_placements
    )
    if requirements.minimum_confirmed is not None and not proven and (
        count is None or count < requirements.minimum_confirmed
    ):
        reasons.append("minimum confirmed outcomes unverified" if count is None else "minimum confirmed outcomes unmet")
    if needs_cohort_review:
        reasons.append("repeated delivery requires a cohort review")
    if limit_ambiguous:
        reasons.append("current ad limit ambiguous")
    if unresolved_audit:
        reasons.append("partial audit cannot be bound to a unique delivery")
    for flag in ("shared spend limit unresolved", "partial audit terms unresolved"):
        if flag in requirements.phase4_requirements:
            reasons.append(flag)
    scope_id = scope["scope_id"]
    creative_clearance = [
        gate for gate in requirements.eligibility_gates if gate.name == "creative clearance"
        and gate.applies(scope_id, ad_id) and gate.reported_on <= requirements.cutoff
    ]
    if authorization == Resolution.FAILED:
        reasons.append("placement authorization failed")
    elif authorization in (Resolution.UNAVAILABLE, Resolution.UNRESOLVED):
        reasons.append("signed creative clearance unverified" if signed_creative_condition(limit)
                       else "placement authorization unverified")
    elif authorization is None and signed_creative_condition(limit) and not (
        creative_clearance and all(gate.passed is True for gate in creative_clearance)
    ):
        reasons.append("signed creative clearance unverified")
    for gate in requirements.eligibility_gates:
        if gate.applies(scope_id, ad_id):
            if gate.reported_on > requirements.cutoff or gate.passed is None:
                reasons.append(f"additional eligibility unverified: {gate.name}")
            elif gate.passed is False:
                reasons.append(f"additional eligibility failed: {gate.name}")
    caps = [requirements.budget, scope["max_spend_usd"]]
    caps += [shared.amount for shared in current_shared_limits(requirements).values() if shared.applies(scope_id, ad_id)]
    if limit:
        caps.append(limit["max_spend_usd"])
        if (capacity := limit["remaining_capacity"]) is not None:
            if capacity <= 0:
                reasons.append("closed capacity")
                caps.append(Fraction())
            elif not capacity_included:
                conversions = {
                    terms.units_per_usd for terms in requirements.capacity_conversions
                    if (terms.scope_id, terms.ad_id) == (scope_id, ad_id)
                    and terms.reported_on <= requirements.cutoff and terms.units_per_usd > 0
                }
                if len(conversions) == 1:
                    caps.append(exact(capacity) / next(iter(conversions)))
                else:
                    reasons.append("capacity conversion ambiguous" if conversions else "capacity conversion unresolved")
    cap = min(exact(value) for value in caps if value is not None)
    if cap <= 0:
        reasons.append("no spend capacity")
    return Eligibility(cap, tuple(reasons))
