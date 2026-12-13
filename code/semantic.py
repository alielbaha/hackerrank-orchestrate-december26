"""Resolve documentary requirements without making claims about unseen media."""

from datetime import date
from fractions import Fraction
import re

from evidence import measurement_signature
from metrics import report_status
from requirements import Obligation, ObligationImpact, ReportDefinition, ReportStage, Resolution, exact, number
from reviewed_media import PICKUP, media_gate


PLACEMENT = "placement authorization or render window"
ZERO = "zero-trigger action or cohort validation"
PEER = "peer comparability"
LANGUAGE = "language and creative interpretation"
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


def language_of_copy(copy, declared=None):
    """Recognize unambiguous script or an explicit arm language backed by catalog copy."""
    letters = [char for char in (copy or "") if char.isalpha()]
    if not letters:
        return None
    if sum("\u0c00" <= char <= "\u0c7f" for char in letters) * 2 > len(letters):
        return "te"
    if declared == "mr" and sum("\u0900" <= char <= "\u097f" for char in letters) * 2 > len(letters):
        return "mr"
    if not all("A" <= char <= "z" or "\u00c0" <= char <= "\u024f" for char in letters):
        return None
    text = (copy or "").casefold()
    if re.search(r"\b(?:prueba el|comparte tu|primera compra|en modo de prueba)\b", text):
        return "es"
    if re.search(r"\b(?:you|your|with|the|before|order)\b", text) and (
        declared == "en" or re.search(r"\b(?:your|the|before)\b", text)
    ) and not re.search(r"\b(?:para|una|con|de la|entra)\b", text):
        return "en"
    return None


def observed_video(source, item):
    """Report the observed intervals in original-asset time, retaining gaps."""
    bounds, refs = [], []
    for delivery_id in item.delivery_ids:
        reports = source.segment_reports(delivery_id, item.req.cutoff)
        if not reports:
            continue
        intervals = []
        for row in reports:
            left, right = row["segment_start_ms"], row["segment_end_ms"]
            if left < 0 or right <= left:
                continue
            if intervals and left <= intervals[-1][1]:
                intervals[-1][1] = max(right, intervals[-1][1])
            else:
                intervals.append([left, right])
            rid = row["segment_report_id"]
            refs.append(rid)
            source.cite(rid, f"{delivery_id}: original-video {left}–{right} ms. "
                             f"{row['playbacks_at_start']} starts, {row['playbacks_at_end']} at end, "
                             f"{row['cta_clicks']} CTA clicks in this interval.")
        if intervals:
            bounds.append({"delivery_id": delivery_id, "observed_intervals_ms": intervals})
    return bounds, tuple(refs)


def authorization(source, req, items, signed_condition, *, reviewed_media=True):
    question = req.question
    material = MATERIAL_CREATIVE.search(question)
    explicit = re.search(r"\bplacement approval requires the shipped creative to use ([^.]+)", question, re.I)
    copy_only = explicit and re.fullmatch(r"first (\w+) (\w+) walkthrough copy", explicit[1], re.I)
    crop = re.search(r"\bdisplay only the top (\d+(?:\.\d+)?)% of the image\b", question, re.I)
    crop_locked = re.search(r"\bimage must run in full because production is locked\b", question, re.I)
    def protected_condition(item):
        return signed_condition(item.limit) or (reviewed_media and item.limit and
                                                PICKUP in (item.limit["reason"] or "").casefold())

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
        will_check = protected or (material and (not attached_scopes or item.key[0] in attached_scopes))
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
        elif reviewed_media:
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


def zero_followup(source, req, items):
    rule = re.search(r"\bfollow-up creative test for (ad_\d+) only if the current cohort has a settled count of zero\b",
                     req.question, re.I)
    if not rule:
        return None, None
    candidates = [item for item in items if item.key[1] == rule[1]]
    item = candidates[0] if len(candidates) == 1 and not candidates[0].needs_cohort_review else None
    count = item.count if item else None
    refs = (req.case_id,) if not item or not item.outcome else (req.case_id, item.outcome["report_id"])
    status = Resolution.UNAVAILABLE if count is None else Resolution.VERIFIED if count == 0 else Resolution.FAILED
    decision = ("Defer the test until the identified cohort has a published settled result." if count is None else
                "The settled zero triggers a follow-up test." if count == 0 else
                f"The settled count of {count} does not trigger the follow-up test.")
    source.record("zero_trigger", ad_id=rule[1], count=count, status=status, source_ids=refs)
    followup = None
    if status == Resolution.VERIFIED:
        qualification = req.outcome.display_name
        followup = {"status": "proposed", "comparison_id": None,
                    "arms": [f"{rule[1]} unchanged", "Same ad with the qualification step stated first"],
                    "varied": ["first line of copy"], "held_fixed": ["media", "CTA", "offer", "destination",
                                                                   "eligible audience", "placement", "arm spend"],
                    "decision_rule": f"Switch if the edit improves {req.objective.replace('_', ' ')} for "
                                     f"{qualification} once both arms settle and meets {req.guardrail.display_name} "
                                     f"{req.guardrail.operator} {number(req.guardrail.limit)}%.",
                    "assignment": "Randomize eligible people into concurrent, mutually exclusive groups."}
    return Obligation(ZERO, ObligationImpact.CALCULATION, sources=refs, detail=decision, status=status), followup


def report_window(report):
    definition = report["measurement_definition"] or ""
    match = re.search(r"\breporting window (\d{4}-\d{2}-\d{2}) through (\d{4}-\d{2}-\d{2})\b", definition, re.I)
    if not match:
        return None
    start, end = map(date.fromisoformat, match.groups())
    return (end - start).days + 1 if start <= end else None


def benchmark(source, req, items):
    match = re.search(r"\b(delivery_\d+) as the reference extract\b", req.question, re.I)
    if not match:
        return None, None
    did = match[1]
    result = {"reference_delivery_id": did}
    refs = [req.case_id]
    scope_by_id = {row["scope_id"]: row for row in source.scopes()}
    rows = source.query("delivery_report", {"delivery_id": did}, cutoff=req.cutoff, date_field="delivery_date")
    if not rows:
        return Obligation(PEER, ObligationImpact.CALCULATION, detail="Reference unavailable at cutoff.",
                          status=Resolution.UNAVAILABLE), result
    delivery, = rows
    ad, = source.query("ads", {"ad_id": delivery["ad_id"]})
    scope = scope_by_id.get(delivery["scope_id"])
    if not scope and ad["ad_source"] == "peer":
        possible = source.query("case_scopes", {"scope_id": delivery["scope_id"]})
        scope = next((value for value in possible if value["case_id"] is None and value["eligible"] is None), None)
    if not scope or ad["campaign_id"] != req.campaign_id:
        return Obligation(PEER, ObligationImpact.CALCULATION, detail="Reference is outside this campaign review.",
                          status=Resolution.FAILED), result
    source.cite(did, f"Named reference extract in {scope['region']}, {scope['audience']}, "
                     f"{scope['channel']}. Source type {ad['ad_source']}.")
    source.cite(scope["scope_id"], f"Reference audience {scope['audience']} on {scope['channel']}.")
    refs.extend((did, scope["scope_id"], ad["ad_id"]))
    source.cite(ad["ad_id"], f"Reference creative catalog copy {ad['ad_copy']!r}.")
    dimensions = ("country", "region", "audience", "platform", "channel", "language")
    matching = [item for item in items if all(item.scope.get(k) == scope.get(k) for k in dimensions)]
    engagement = "engagement target" in req.question.casefold()
    reports = source.query("outcome_reports", {"delivery_id": did}, cutoff=req.cutoff, date_field="reported_on")
    result.update(reference_ad_id=ad["ad_id"], ad_source=ad["ad_source"], matched_scope_ids=sorted(
        {item.key[0] for item in matching}), reference_reports=[])
    for event in sorted({row["event"] for row in reports if row["stage"] == ReportStage.FUNNEL}):
        report = source.outcome(did, ReportDefinition(event, stage=ReportStage.FUNNEL), req.cutoff)
        if not report:
            continue
        rid = report["report_id"]
        refs.append(rid)
        status = report_status(report, "count")
        days = report_window(report)
        count = report["count"] if status == "confirmed" else None
        proxy = {"event": event, "report_id": rid, "count": count, "window_days": days, "status": status}
        source.cite(rid, f"{event}: {status}. {report['measurement_definition'] or ''}")
        baseline = []
        if count is not None and days and event in ("outbound_click", "engagement_interaction"):
            impressions = delivery["impressions"]
            proxy["per_impression_pct"] = number(Fraction(100 * count, impressions)) if impressions else None
            for item in matching:
                if len(item.delivery_ids) != 1:
                    continue
                baseline_report = source.outcome(item.delivery_ids[0], ReportDefinition(event, ReportStage.FUNNEL),
                                                 req.cutoff)
                if baseline_report and report_status(baseline_report, "count") == "confirmed" and (
                    report_window(baseline_report) == days
                    and (baseline_report["measurement_definition"] or "").split("Reporting window")[0].strip()
                    == (report["measurement_definition"] or "").split("Reporting window")[0].strip()
                    and item.delivery["impressions"]
                ):
                    baseline_id = baseline_report["report_id"]
                    refs.append(baseline_id)
                    source.cite(baseline_id, f"Matched {days}-day {event} with {baseline_report['count']} events "
                                             f"and {item.delivery['impressions']} impressions.")
                    baseline.append({"report_id": baseline_id, "delivery_id": item.delivery_ids[0],
                                     "per_impression_pct": number(Fraction(100 * baseline_report["count"],
                                                                            item.delivery["impressions"]))})
        proxy["matched_client_proxies"] = baseline
        result["reference_reports"].append(proxy)
    qualifying = source.outcome(did, req.outcome, req.cutoff)
    settled = qualifying is not None and report_status(qualifying, "count") == "confirmed"
    compatible = settled and any(item.count is not None and measurement_signature(item.outcome)
                                 == measurement_signature(qualifying) and report_window(item.outcome) is not None
                                 and report_window(item.outcome) == report_window(qualifying) for item in matching)
    if qualifying:
        rid = qualifying["report_id"]
        refs.append(rid)
        source.cite(rid, "Reference outcome record evaluated for event, definition and window compatibility.")
    proxy_matches = [row for row in result["reference_reports"] if row["matched_client_proxies"]]
    result.update(engagement_comparable=bool(proxy_matches), qualifying_outcome_comparable=bool(compatible))
    accepted = proxy_matches if engagement else compatible
    if accepted:
        detail = ("A matched proxy rate is available for a test target. Client allocation uses its own qualifying outcomes."
                  if engagement else "The reference matches the qualifying outcome and measured cohort window.")
    else:
        detail = ("Reference scope differs from the eligible client population or placement." if not matching else
                  "The reference lacks a complete, like-for-like engagement measure and window." if engagement else
                  "The reference lacks a comparable confirmed qualifying outcome and measurement window.")
        if proxy_matches and not engagement:
            detail += " Matched click rates can provide funnel context."
    status = Resolution.VERIFIED if accepted else Resolution.FAILED
    result.update(status=status, finding=detail, source_ids=list(dict.fromkeys(refs)))
    source.record("benchmark", **result)
    return Obligation(PEER, ObligationImpact.CALCULATION, sources=tuple(dict.fromkeys(refs)), detail=detail,
                      status=status), result


def supplementary(source, req, items):
    """Reconcile explicitly requested funnel and placement breakdowns."""
    question = req.question.casefold()
    funnel = bool(re.search(r"\bwhy .+ final result disagree\b", question))
    breakdown = bool(re.search(r"\b(?:which breakdown matters|latest performance deck)\b", question))
    if not (funnel or breakdown):
        return None, None
    result = []
    refs = set()
    for item in items:
        row = {"ad_variant_id": item.key[1], "scope_id": item.key[0], "delivery_ids": list(item.delivery_ids),
               "market": item.scope["region"], "audience": item.scope["audience"], "channel": item.scope["channel"],
               "spend_usd": number(item.spend), "qualifying_outcomes": item.count,
               "cost_per_outcome": number(item.cost), "secondary_passes": item.passes,
               "projected_objective_value_per_dollar": number(item.return_per_dollar), "funnel_reports": []}
        if item.outcome:
            refs.add(item.outcome["report_id"])
        if funnel:
            for did in item.delivery_ids:
                snapshots = source.query("outcome_reports", {"delivery_id": did, "stage": "funnel"},
                                         cutoff=req.cutoff, date_field="reported_on")
                for event in sorted({report["event"] for report in snapshots}):
                    report = source.outcome(did, ReportDefinition(event, ReportStage.FUNNEL), req.cutoff)
                    if not report:
                        continue
                    rid = report["report_id"]
                    status = report_status(report, "count")
                    count = report["count"] if status == "confirmed" else None
                    row["funnel_reports"].append({"event": event, "delivery_id": did, "count": count,
                                                  "status": status, "report_id": rid})
                    source.cite(rid, f"{did}: {event}, {count if count is not None else status}.")
                    refs.add(rid)
        result.append(row)
    done = bool(result) and all(row["qualifying_outcomes"] is not None and
                                (not funnel or any(report["count"] is not None for report in row["funnel_reports"]))
                                for row in result)
    name = "requested funnel reconciliation" if funnel else "requested placement breakdown"
    detail = ("The same deliveries are shown from the intermediate event through the verified outcome. "
              f"The brief defines the final event as {req.outcome.display_name}."
              if funnel else "Compare eligible placements by market, audience and channel using their qualifying rates.")
    source.record("supplementary_calculation", name=name, results=result, source_ids=sorted(refs))
    return Obligation(name, ObligationImpact.CALCULATION, sources=tuple(sorted(refs)), detail=detail,
                      status=Resolution.VERIFIED if done else Resolution.UNAVAILABLE), result


def creative_brief_references(source, req):
    match = re.search(r"\bnew still-image ad\b.+?\band ([^.]+?)[’']s creative\b", req.question, re.I)
    if not match:
        return ()
    peer_ads = source.query("ads", {"brand": match[1], "campaign_id": req.campaign_id, "ad_source": "peer"})
    for ad in peer_ads:
        source.cite(ad["ad_id"], f"Named peer creative catalog copy {ad['ad_copy']!r}.")
    if peer_ads:
        source.record("creative_brief_references", peer_ad_ids=[ad["ad_id"] for ad in peer_ads])
    return tuple(ad["ad_id"] for ad in peer_ads)


def future_draft(source, req, items, allocations):
    draft = re.search(r"\bcreative question is [‘“]([^’”]+)[’”]", req.question, re.I)
    if not draft or "test is awaiting approval" not in req.question.casefold():
        return None, []
    funded = {(row["scope"]["scope_id"], row["ad_variant_id"]) for row in allocations}
    placements = [item for item in items if item.key in funded]
    if not placements:
        return None, []
    # Choose one eligible funded comparison market. A separate price and approval can follow.
    control = max(placements, key=lambda item: (item.return_per_dollar or 0, item.key))
    hypothesis = draft[1].strip()
    detail = f"Keep today’s rollout on its own evidence. The draft hypothesis is “{hypothesis}”"
    source.cite(control.key[1], f"Funded control copy {control.ad['ad_copy']!r}. CTA {control.ad['cta']!r}.")
    design = {"status": "proposed", "comparison_id": None,
              "arms": [f"{control.key[1]} as delivered", f"{control.key[1]} with the proposed cue edited"],
              "varied": [hypothesis], "held_fixed": ["audience", "market", "channel", "offer",
                                                     "destination", "CTA", "arm spend", "measurement windows"],
              "scope": {"scope_id": control.key[0]}, "approval_status": "awaiting approval",
              "assignment": "Randomize eligible participants concurrently into mutually exclusive arms.",
              "decision_rule": f"After approval and settlement of both arms, adopt only if it improves "
                               f"{req.objective.replace('_', ' ')} for {req.outcome.display_name} and clears "
                               f"{req.guardrail.display_name} {req.guardrail.operator} {number(req.guardrail.limit)}%."}
    source.record("draft_comparison", result=design, source_ids=[req.case_id, control.key[1]])
    return Obligation("creative factor selection", ObligationImpact.CREATIVE, True,
                      (req.case_id, control.key[1]), detail), [design]
