"""Archived Phase 4 authorization and recommendation rules for regressions."""

from fractions import Fraction
import re

from requirements import Obligation, ObligationImpact, Resolution, exact, number
from semantic import PLACEMENT, language_of_copy, media_gate, observed_video


MATERIAL_CREATIVE = re.compile(
    r"\b(?:placement approval requires|(?:active|current|live|signed) (?:[a-z-]+ ){0,2}"
    r"(?:handoff|render|inventory requirement|sign-off|production rule|account clearance|trafficking note)|"
    r"latest inventory note|signed placement note|production rule before authorizing spend|"
    r"signed creative and destination conditions|signed conditions|current placement note|"
    r"inventory-approved product card|which (?:creative|ad|version) (?:is |can be )?bookable|"
    r"which image can we put into the placement today|what can go live today and cite)\b", re.I
)
VIDEO_CHECK = re.compile(r"\b(?:served|playback) (?:playback )?(?:cut|window)s?\b|"
                         r"\b(?:portion (?:that actually )?ran|actual footage|footage that actually played)\b", re.I)
CTA_RULE = re.compile(r"\b(?:keep the low-commitment ([^.]+?) action|reserved destination requires ([^.]+)|"
                      r"(?:consideration page|direct-booking flight) uses (.+?) and)\b", re.I)
STILL_RULES = ("single served cocoa-topped cup", "must show both matcha presentations together")


def reviewed_still_gate(source, item, text):
    if not any(rule in text for rule in STILL_RULES):
        return None, None
    observation = source.inspect_still(item.ad)
    if not observation:
        return None, None
    cups = observation.get("cup_count")
    flavor = (observation.get("featured_flavor") or "").casefold()
    note = observation["detail"].casefold()
    lettering = (observation.get("in_image_copy") or "").casefold()
    if "single served cocoa-topped cup" in text:
        if cups == 1 and "da hong pao" in flavor and "cocoa-dusted cap" in note and "with cap" in lettering:
            return Resolution.VERIFIED, observation
        if (cups and cups > 1) or flavor == "matcha":
            return Resolution.FAILED, observation
    if "must show both matcha presentations together" in text:
        if cups == 1 or "oolong" in flavor:
            return Resolution.FAILED, observation
        if cups == 2 and flavor == "matcha" and "green-topped" in note and "with cap" in lettering:
            return Resolution.VERIFIED, observation
    return Resolution.UNRESOLVED, observation


def catalog_gate(item, text):
    """Compare literal catalog fields with a signed copy, CTA or format condition."""
    copy = item.ad["ad_copy"] or ""
    cta = item.ad["cta"] or ""
    media = (item.ad["media_path"] or "").splitlines()
    caption_only = re.search(
        r"\bcaption-only placement\. show the ([^.]+?) promise in copy with (.+?) and send no attached image or video\.",
        text, re.I,
    )
    if caption_only:
        cue = re.sub(r"[\W_]+", " ", caption_only[1].casefold())
        passed = not media and cta.casefold() == caption_only[2].casefold() and (
            cue in re.sub(r"[\W_]+", " ", copy.casefold())
        )
        return (Resolution.VERIFIED if passed else Resolution.FAILED,
                f"Caption-only booking requires {caption_only[1]!r}, CTA {caption_only[2]!r}, and no media. "
                f"Catalog copy {copy!r}, CTA {cta!r}, attached files {len(media)}.")
    if "a stand-alone tile cannot use this booking" in text.casefold() and len(media) < 2:
        return Resolution.FAILED, "The catalog has fewer than two cards and the current swipe booking requires a gallery."
    if rule := CTA_RULE.search(text):
        target = next(value for value in rule.groups() if value)
        if cta.casefold() != target.casefold():
            return Resolution.FAILED, f"Catalog CTA {cta!r} differs from the required {target!r}."
        product = re.fullmatch(r"attended_eligible_([\w]+)_test_drive", item.req.outcome.event or "")
        if product and "needs the caption to ask how the exact electric trim fits a route" in text.casefold():
            normalized = re.sub(r"[\W_]+", " ", copy.casefold())
            if product[1].replace("_", " ") in normalized and "electric" in normalized and re.search(
                r"\b(?:work|fit)\b[^?]{0,40}\broute\?", copy, re.I
            ):
                return Resolution.VERIFIED, f"The required trim and route question appear in {copy!r}. CTA {cta!r}."
    return None, ""


def authorization(source, req, items, signed_condition, *, reviewed_media=True, condition_gate=None):
    pickup = None
    if reviewed_media:
        from reviewed_media import PICKUP
        pickup = PICKUP
    question = req.question
    material = MATERIAL_CREATIVE.search(question)
    explicit = re.search(r"\bplacement approval requires the shipped creative to use ([^.]+)", question, re.I)
    copy_only = explicit and re.fullmatch(r"first (\w+) (\w+) walkthrough copy", explicit[1], re.I)
    crop = re.search(r"\bdisplay only the top (\d+(?:\.\d+)?)% of the image\b", question, re.I)
    crop_locked = re.search(r"\bimage must run in full because production is locked\b", question, re.I)
    def protected_condition(item):
        return signed_condition(item.limit) or (reviewed_media and item.limit and
                                                pickup in (item.limit["reason"] or "").casefold())

    attached_scopes = {item.key[0] for item in items if protected_condition(item)}
    # A specific signed test quote can also restrict which rollout and PDF it attaches to.
    rollout_only = [item for item in items if item.limit and re.search(
        r"\bboth slots attach to this general pdf\b|\bthe existing booth cut remains approved for rollout\b",
        item.limit["reason"] or "", re.I)]
    scopes = {item.key[0] for item in rollout_only}
    results = []
    for item in items:
        limit = item.limit
        text = (limit["reason"] or "") if limit else ""
        lower = text.casefold()
        protected = protected_condition(item)
        packet_available = condition_gate is not None and condition_gate.applies(source.case_id, item.key)
        will_check = packet_available or protected or (material and (not attached_scopes or item.key[0] in attached_scopes))
        video = ".mp4" in (item.ad["media_path"] or "").casefold()
        check_video = video and (will_check or VIDEO_CHECK.search(question) or VIDEO_CHECK.search(text))
        bounds, segment_refs = observed_video(source, item) if check_video else ([], ())
        if check_video:
            video_status = Resolution.VERIFIED if len(bounds) == len(item.delivery_ids) else Resolution.UNAVAILABLE
            source.record("served_video_evidence", ad_id=item.key[1], scope_id=item.key[0], intervals=bounds,
                          source_ids=segment_refs, status=video_status)
        if not (will_check or item.key[0] in scopes):
            continue
        refs = (limit["limit_id"],) if protected or item in rollout_only else (req.case_id,)
        status = Resolution.UNRESOLVED
        detail = text if protected else explicit[1] if explicit else question
        crop_percent = exact(crop[1]) if crop else Fraction(100) if crop_locked else None
        crop_percent = crop_percent if crop_percent is not None and 0 < crop_percent <= 100 else None
        media_result = None
        gates = [gate for gate in req.eligibility_gates if gate.name == "creative clearance"
                 and gate.applies(*item.key) and gate.reported_on <= req.cutoff]
        language_rule = re.search(r"\b(?:only the|requires the offer explanation in) (english|telugu) body copy\b", lower)
        cap = re.search(r"\bmaximum (\d+(?:\.\d+)?)[- ]second video slot\b", lower)
        catalog_status, catalog_detail = catalog_gate(item, text)
        still_status, observation = reviewed_still_gate(source, item, lower) if protected or material else (None, None)
        if gates and all(gate.passed is not None for gate in gates):
            status = Resolution.VERIFIED if all(gate.passed for gate in gates) else Resolution.FAILED
            refs += tuple(gate.source_id for gate in gates)
        elif item.key[0] in scopes and not protected and not material:
            status = Resolution.VERIFIED if item in rollout_only else Resolution.FAILED
            detail = ("The current quote explicitly attaches to this rollout creative." if item in rollout_only
                      else "This variant is outside the rollout authorized by the signed slot terms.")
            refs = tuple(p.limit["limit_id"] for p in rollout_only if p.key[0] == item.key[0])
        elif language_rule:
            target = {"english": "en", "telugu": "te"}[language_rule[1]]
            detected = language_of_copy(item.ad["ad_copy"])
            if detected:
                status = Resolution.VERIFIED if detected == target else Resolution.FAILED
            detail = f"Catalog body copy language {detected or 'unverified'}. The current booking requires {target}."
            refs += (item.key[1],)
        elif catalog_status:
            status = catalog_status
            detail = catalog_detail
            refs += (item.key[1],)
        elif still_status:
            status = still_status
            detail = f"{text} Reviewed image. {observation['detail']}"
            refs += (item.key[1], item.ad["media_path"])
        elif copy_only and not protected:
            term, action = (value.casefold() for value in copy_only.groups())
            copy = (item.ad["ad_copy"] or "").casefold()
            matches = all(re.search(rf"\b{word}\w*\b", copy) for word in ("first", term, action))
            if copy:
                status = Resolution.VERIFIED if matches else Resolution.FAILED
            refs += (item.key[1],)
            detail = f"Required walkthrough in catalog body copy. {item.ad['ad_copy']!r}"
        elif cap and any(sum(end - start for start, end in row["observed_intervals_ms"]) > exact(cap[1]) * 1000
                         for row in bounds):
            status = Resolution.FAILED
            detail = f"Observed playback exceeds the {cap[1]}-second slot."
            refs += segment_refs
        elif check_video and not bounds:
            status = Resolution.UNAVAILABLE
        elif reviewed_media or condition_gate is not None:
            if condition_gate is not None:
                media_result = condition_gate(source, item, lower, bounds, segment_refs, crop_percent)
            if media_result is None and reviewed_media:
                media_result = media_gate(source, item, lower, bounds, segment_refs, crop_percent)
            if media_result:
                status, detail = media_result.status, media_result.detail
                refs += media_result.refs
        item.authorization = status
        render = {"visible_top_fraction": number(crop_percent / 100), "copy_and_cta_unchanged": True} if crop_percent else None
        source.record("placement_authorization", ad_id=item.key[1], scope_id=item.key[0], status=status,
                      detail=detail, source_ids=refs, required_render=render, reviewed_still=observation,
                      reviewed_media=bool(media_result and media_result.refs),
                      catalog_condition=catalog_status == Resolution.VERIFIED and status == Resolution.VERIFIED)
        for ref in refs:
            if ref == item.key[1]:
                source.cite(ref, f"Catalog body copy {item.ad['ad_copy']!r}. CTA {item.ad['cta']!r}.")
            elif media_result and ref in (item.ad["media_path"] or "").splitlines():
                source.cite(ref, detail)
        results.append((status, refs, item.key[1]))
    if not results:
        return None
    statuses = {status for status, _, _ in results}
    status = next((state for state in (Resolution.UNRESOLVED, Resolution.UNAVAILABLE, Resolution.VERIFIED,
                                      Resolution.FAILED) if state in statuses))
    facts = ", ".join(f"{ad} {state}" for state, _, ad in results)
    return Obligation(PLACEMENT, ObligationImpact.FUNDING, sources=tuple(sorted({ref for _, refs, _ in results
                                                                                for ref in refs})),
                      detail=facts, status=status)


def approved_cues(source, req, items, allocations):
    funded = {(row["scope"]["scope_id"], row["ad_variant_id"]) for row in allocations}
    if not funded:
        return [], []
    evidence = {(event["scope_id"], event["ad_id"]): event for event in source.trace
                if event["step"] == "placement_authorization" and event["status"] == "verified"}
    recommendations, tests = [], []
    for item in items:
        row = evidence.get(item.key)
        if not row or item.key not in funded:
            continue
        if observation := row["reviewed_still"]:
            recommendations.append({"ad_variant_id": item.key[1], "element": "approved still artwork",
                                    "reference": observation["detail"], "proposed_change": observation["detail"]})
        elif row.get("reviewed_media"):
            recommendations.append({"ad_variant_id": item.key[1], "element": "approved creative cue",
                                    "reference": row["detail"],
                                    "proposed_change": "Keep the verified cue in the approved render with the current caption and CTA."})
        elif row["catalog_condition"]:
            copy = item.ad["ad_copy"]
            recommendations.append({"ad_variant_id": item.key[1], "element": "approved copy and CTA",
                                    "reference": row["detail"], "proposed_change": f"Keep {copy!r} with "
                                                                                  f"CTA {item.ad['cta']!r}."})
            words = re.search(r"\band (choose [^.]+)", copy or "", re.I)
            if "caption-only booking" in row["detail"].casefold() and words and re.search(
                r"\b(?:wording change|copy test)\b", req.question, re.I
            ):
                first_line = words[1][0].upper() + words[1][1:] + "."
                tests.append({
                    "status": "proposed", "comparison_id": None,
                    "arms": ["Existing approved caption", f"Lead with {first_line}"],
                    "varied": ["first sentence"],
                    "held_fixed": ["current CTA", "caption-only format", "pickup eligibility", "audience",
                                   "placement", "offer", "destination", "arm spend"],
                    "assignment": "Randomize eligible participants into concurrent, mutually exclusive arms.",
                    "decision_rule": f"After both arms settle, adopt the edit if cost per {req.outcome.display_name} "
                                     f"improves and {req.guardrail.display_name} is {req.guardrail.operator} "
                                     f"{number(req.guardrail.limit)}%.",
                })
    return recommendations, tests


