"""Reconstruct compatible arms and propose a controlled creative change."""

from dataclasses import dataclass
from fractions import Fraction
import re

from decision import Placement
from evidence import assignment_basis, measurement_signature
from requirements import CreativeFactor, MatchedComparison, Objective, number
from semantic import language_of_copy


@dataclass(frozen=True)
class ComparisonEvidence:
    id: str
    arms: dict[str, Placement]
    assignment: str
    links: tuple[dict, ...]

    @property
    def settled(self):
        return all(item.count is not None and item.rate is not None for item in self.arms.values())


def matched_comparisons(groups, placements, operation: MatchedComparison):
    by_delivery = {did: item for item in placements for did in item.delivery_ids}
    for comparison_id, links in groups.items():
        if operation.comparison_id not in (None, comparison_id):
            continue
        arm_ids = sorted({link["arm_id"] for link in links})
        delivery_ids = [link["delivery_id"] for link in links]
        assignment = assignment_basis(links)
        if (len(arm_ids) != 2 or len(set(delivery_ids)) != len(links)
                or not set(delivery_ids) <= by_delivery.keys() or assignment is None):
            continue
        arms = {}
        for arm in arm_ids:
            ids = {link["delivery_id"] for link in links if link["arm_id"] == arm}
            item = by_delivery[min(ids)]
            if set(item.delivery_ids) == ids:
                arms[arm] = item
        if len(arms) != 2:
            continue
        first, second = arms.values()
        definitions = {measurement_signature(item.outcome) for item in arms.values() if item.outcome}
        windows = {item.secondary["window_days"] for item in (first, second) if item.secondary}
        if (
            first.scope != second.scope or first.ad["ad_id"] == second.ad["ad_id"]
            or first.delivery_dates != second.delivery_dates
            or first.spend != second.spend or len(definitions) > 1 or len(windows) > 1
        ):
            continue
        yield ComparisonEvidence(comparison_id, arms, assignment, tuple(links))


def comparison_limitation(source, comparison_id, links, items):
    """Report linked rows without aggregating unsupported treatment deliveries."""
    by_delivery = {did: item for item in items for did in item.delivery_ids}
    if not links or not all(link["delivery_id"] in by_delivery for link in links):
        return None
    common_notes = list(dict.fromkeys(link["assignment_method"] for link in links if link["assignment_method"]))
    records = []
    for link in links:
        item = by_delivery[link["delivery_id"]]
        if len(item.delivery_ids) != 1:
            return None
        record = {"arm_id": link["arm_id"], **item.metrics()}
        locale = item.scope["language"]
        if re.search(r"\bcopy language\b", link["changed_element"] or "", re.I):
            record["audience_locale"] = locale
            record["copy_language"] = language_of_copy(item.ad["ad_copy"], declared=(locale or "").split("-")[0])
        if item.outcome and item.outcome["settles_on"]:
            record["outcome_expected_on"] = item.outcome["settles_on"]
        records.append(record)
    missing = any(record["qualifying_outcomes"] is None for record in records)
    message = ("Qualifying counts for some deliveries remain pending or unavailable. "
               if missing else "")
    message += ("The evidence does not establish an independent, deduplicated comparison cohort. "
                "The linked deliveries are shown separately and establish no pooled lift.")
    if common_notes and all("publisher check" in note.casefold() for note in common_notes):
        message += " The assignment note keys dashboard completions to browser sessions. Use verified campaign IDs."
    result = {"status": "analyzed", "comparison_id": comparison_id,
              "arms": sorted({link["arm_id"] for link in links}), "varied": [], "held_fixed": [],
              "finding": message, "assignment_status": "unresolved", "delivery_results": records}
    source.cite(comparison_id, "Recorded arm and delivery IDs; cohort proof or report compatibility is incomplete.")
    source.record("comparison_limitation", result=result)
    return result


def analyze_comparison(source, evidence: ComparisonEvidence, operation: MatchedComparison, allocations):
    arms = evidence.arms
    req = next(iter(arms.values())).req
    visuals = {arm: source.inspect_still(item.ad) for arm, item in arms.items()}
    factors = {}
    held = ["audience", "market", "placement", "delivery date"]
    for arm, item in arms.items():
        visual = visuals[arm] or {}
        factors[arm] = {factor: visual[factor] for factor in CreativeFactor if factor in visual}
        factors[arm].update({CreativeFactor.CAPTION: item.ad["ad_copy"] or "",
                             CreativeFactor.CTA_LABEL: item.ad["cta"] or ""})
        if not visual:
            source.cite(item.ad["ad_id"], f"Catalog caption {item.ad['ad_copy']!r}, CTA {item.ad['cta']!r}.")
    varied = [
        factor.label for factor in CreativeFactor
        if all(factor in values for values in factors.values())
        and len({values[factor] for values in factors.values()}) > 1
    ]
    held.extend(factor.label for factor in (CreativeFactor.CAPTION, CreativeFactor.CTA_LABEL) if factor.label not in varied)
    held.append("arm spend")
    media_changed = len({item.ad["media_path"] for item in arms.values()}) > 1
    if media_changed:
        varied.append("media asset")
    windows_by_delivery = {row["delivery_id"]: row["observed_intervals_ms"] for event in source.trace
                           if event["step"] == "served_video_evidence" for row in event["intervals"]}
    windows_by_arm = {arm: [dict(delivery_id=did, observed_intervals_ms=windows_by_delivery[did])
                            for did in item.delivery_ids if did in windows_by_delivery] for arm, item in arms.items()}
    if all(len(windows_by_arm[arm]) == 1 for arm in arms):
        first, second = (windows[0]["observed_intervals_ms"] for windows in windows_by_arm.values())
        if first != second:
            varied.append("observed playback window")
    if evidence.links and all("offer" in (link["held_fixed"] or "").lower() for link in evidence.links):
        held.append("offer")
    if evidence.links and all("destination" in (link["held_fixed"] or "").lower() for link in evidence.links):
        held.append("destination")
    language_comparison = all(re.search(r"\b(?:copy language|english to|to telugu)\b",
                                        link["changed_element"] or "", re.I) for link in evidence.links)
    languages = {}
    if language_comparison:
        varied = ["copy language", *[value for value in varied if value != CreativeFactor.CAPTION.label]]
        for arm, item in arms.items():
            locale = item.scope["language"]
            audience_language = locale.split("-")[0] if locale else None
            copy_language = language_of_copy(item.ad["ad_copy"], declared="mr" if audience_language == "mr" else "en")
            languages[arm] = {"audience_locale": locale, "copy_language": copy_language,
                              "matches_audience_language": (copy_language == audience_language
                                                            if copy_language and audience_language else None)}

    finding = []
    guard_name = req.guardrail.display_name
    for arm, item in arms.items():
        flavor = factors[arm].get(CreativeFactor.FEATURED_FLAVOR)
        label = f"{item.ad['ad_id']}, {flavor}" if flavor else item.ad["ad_id"]
        outcome = f"{item.count} {req.outcome.display_name}" if item.count is not None else f"outcome {item.primary.status}"
        outcome += f" (${float(item.cost):.2f} each)" if item.cost is not None else ""
        secondary = f"{guard_name} {item.metrics()['secondary']['status']}"
        if item.rate is not None:
            secondary = (f"{item.secondary['numerator']}/{item.secondary['denominator']} {guard_name} "
                         f"({float(item.rate):.2f}%, {'passes' if item.passes else 'fails'})")
        elif item.secondary and item.secondary["settles_on"]:
            secondary += f", expected {item.secondary['settles_on']}"
        finding.append(f"{arm} ({label}) spent ${float(item.spend):.2f} for {outcome}, with {secondary}.")
    difference = None
    if all(item.count is not None for item in arms.values()):
        high, low = sorted(arms, key=lambda arm: (-arms[arm].count, arm))
        delta = arms[high].count - arms[low].count
        lift = Fraction(100 * delta, arms[low].count) if arms[low].count else None
        difference = {"higher_arm_id": high, "reference_arm_id": low,
                      "additional_qualifying_outcomes": delta, "relative_lift_pct": number(lift)}
        relative = f" ({float(lift):g}% more than {low})" if lift is not None else f" versus {low}"
        finding.append(f"At equal spend {high} had {delta} more {req.outcome.display_name}{relative}.")
    captions = [item.ad["ad_copy"] or "" for item in arms.values()]
    starts_with_edit = any(candidate.endswith("\n" + original) for candidate, original in
                           (captions, captions[::-1]) if original)
    same_media_control = not media_changed and all(
        re.search(r"\b(?:same media|media asset)\b", link["held_fixed"] or "", re.I) for link in evidence.links
    )
    isolated = (same_media_control and len(varied) == 1 and (
        (language_comparison and all(values["copy_language"] is not None for values in languages.values()))
        or (starts_with_edit and evidence.assignment == "audited disjoint roster")
    ))
    if isolated:
        finding.append(f"The recorded assignment and controls isolate the {varied[0]} change.")
    elif operation.factor:
        finding.append(f"The observed difference is for the ads as delivered. The comparison cannot attribute "
                       f"the difference to {operation.factor.label} alone.")
    else:
        finding.append("The observed difference applies to the variants as delivered.")
    analyzed = {
        "status": "analyzed", "comparison_id": evidence.id, "arms": list(arms),
        "varied": varied, "held_fixed": held, "finding": " ".join(finding),
        "arm_results": [{"arm_id": arm, **item.metrics()} for arm, item in arms.items()],
        "observed_difference": difference, "creative_attribution": "isolated" if isolated else "whole_variants",
    }
    if languages:
        analyzed["language_metadata"] = languages
        details = ", ".join(f"{arm} copy {values['copy_language'] or 'unverified'}, audience "
                            f"{values['audience_locale'] or 'unavailable'}" for arm, values in languages.items())
        analyzed["finding"] += " " + details + "."
    if any(windows_by_arm.values()):
        analyzed["playback_evidence"] = windows_by_arm
    source.cite(evidence.id, f"{evidence.assignment.capitalize()} with matched delivery conditions. "
                             f"Linked deliveries: {', '.join(did for item in arms.values() for did in item.delivery_ids)}.")
    source.record("completed_comparison", result=analyzed, assignment=evidence.assignment)
    recommendations, comparisons = [], [analyzed]
    funded = {(row["scope"]["scope_id"], row["ad_variant_id"]) for row in allocations}
    winner = next((arm for arm, item in arms.items() if item.key in funded), None)
    factor = operation.factor
    if factor is None or winner is None or factor not in factors[winner]:
        return recommendations, comparisons
    incumbent = factors[winner][factor]
    alternative = operation.alternative_value
    if alternative is None:
        alternative = next((values[factor] for arm, values in factors.items()
                            if arm != winner and factor in values and values[factor] != incumbent), None)
    if alternative is None or alternative == incumbent:
        return recommendations, comparisons
    winner_ad = arms[winner].ad["ad_id"]
    flavor = factors[winner].get(CreativeFactor.FEATURED_FLAVOR)
    controls = ["eligible audience", "placement", "delivery dates", "arm spend", "measurement windows"]
    controls.append(f"{flavor} recipe and offer" if flavor and factor != CreativeFactor.FEATURED_FLAVOR else "offer")
    controls += [f.label for f in (CreativeFactor.CAPTION, CreativeFactor.CTA_LABEL) if f != factor]
    if all(visuals.values()):
        controls.extend(f.label for f in (CreativeFactor.CUP_COUNT, CreativeFactor.IMAGE_LAYOUT,
                                           CreativeFactor.IN_IMAGE_COPY) if f != factor)
    names = [f"Current {factor.label} ({incumbent})", f"Matched {factor.label} ({alternative})"]
    if factor == CreativeFactor.CUP_COUNT and flavor:
        names = [f"Current {incumbent}-cup {flavor} still ({winner_ad})",
                 f"Matched {alternative}-cup {flavor} still"]
    primary_rule = "lowers cost per qualifying outcome"
    if req.objective == Objective.MAX_OUTCOMES:
        primary_rule = "increases the confirmed outcome count"
    elif req.objective == Objective.NET_VALUE:
        primary_rule = "increases net contribution"
    recommendations.append({
        "ad_variant_id": winner_ad, "element": factor.label,
        "reference": visuals[winner]["detail"] if visuals[winner] else f"Catalog {factor.label} ({incumbent}).",
        "proposed_change": f"Use the current variant for rollout. Compare {names[0]} with {names[1]} "
                           f"by changing only {factor.label}.",
    })
    proposed = {
        "status": "proposed", "comparison_id": None, "arms": names, "varied": [factor.label], "held_fixed": controls,
        "assignment": "Randomize eligible people concurrently into mutually exclusive arms.",
        "decision_rule": f"After both arms settle, switch to the edit only if it {primary_rule} "
                         f"and {guard_name} are {req.guardrail.operator} {number(req.guardrail.limit)}%. "
                         "Otherwise keep the control.",
    }
    source.record("proposed_comparison", result=proposed)
    comparisons.append(proposed)
    return recommendations, comparisons
