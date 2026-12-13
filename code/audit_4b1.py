"""Reconcile Phase 4A and prepare local Phase 4B review evidence."""

import argparse
from collections import Counter, defaultdict
import csv
from functools import cache
import json
from pathlib import Path
import re
import shutil
import unicodedata

from diagnose_4a import condensed, intervals, unresolved_questions
from evidence import DATASET, Evidence
from main import solve
from observation_cache import (ObservationCache, SCHEMA, digest, key, position, view_identity, write_json)
from prepare_media import (IMAGE_SETTINGS, TIMELINE, crop_view, target_frames, video_settings, video_timeline,
                           write_frames, write_image)


OLD_DIRECTORY = Path("development/phase4a")
NEW_DIRECTORY = Path("development/phase4b1/evidence")
VIDEO_REQUEST = re.compile(
    r"\b(?:use the clip itself|video segment report|actual (?:clips?|footage)|"
    r"delivered (?:opening|cuts?)|served (?:cut|playback|window)|playback window|video viewers received|"
    r"(?:portion|footage) (?:viewers saw|that actually ran)|what (?:actually )?played)\b", re.I
)
IMAGE_REQUEST = re.compile(
    r"\b(?:actual (?:product image|art|shoe still)|inspect (?:their covers|the delivered safety artwork)|"
    r"both the artwork and CTA|both.*artwork.*signed conditions|storefront image|actual delivered message|"
    r"inventory-approved product card|which image can we put|review .* artwork|existing gallery or only the in-hand shot)\b",
    re.I,
)
GENERIC_VISUAL_RULE = re.compile(
    r"\b(?:visible|legible|readable|video itself|artwork must|storefront|render |show .* (?:in|on) (?:the )?(?:video|artwork|screen)|"
    r"full .* gallery|silent graphic cut|physical .* sign|same placement sign-off)\b", re.I,
)
VIDEO_RULE = re.compile(
    r"\b(?:video itself|(?:video|motion) clearance|playback window|footage|video slot|opening shot|"
    r"first (?:[\w-]+ )?seconds?|silent graphic cut|shot with|position .* wearer)\b", re.I,
)
HISTORICAL_REQUEST = re.compile(
    r"\b(?:both completed arms|review the a/b report|credits a single creative edit|"
    r"completed (?:comparison|trial)|historical (?:test|result)|assigned-arm readout|experiment delivery)\b", re.I,
)
PEER_REQUEST = re.compile(r"\b(?:peer creative|and [^.?!]+?[’']s creative)\b", re.I)
AUDIO_REQUEST = re.compile(r"\b(?:speech|dialogue|spoken|voice[- ]?over|audible|audio|sound-off|"
                           r"without sound|silent|mute|music|narration)\b", re.I)
MOTION_REQUEST = re.compile(r"\b(?:running|in motion|moving|action|transition|interactive|working pickup-time|"
                            r"tap|slid\w*|walk\w*|video|clip|screen recording|footage|opening)\b", re.I)
MEDIA_KINDS = {".mp4": "video", ".mov": "video", ".webm": "video", ".jpg": "image", ".jpeg": "image",
               ".png": "image", ".webp": "image"}
DOC_NEEDS = {
    "minimum confirmed outcomes for unproven options": (
        "published minimum-count evidence",
        "Need a settled qualifying count or an applicable published proven-placement exemption."),
    "zero-trigger action or cohort validation": (
        "pending zero trigger",
        "Need a published result for the named current cohort before a zero-trigger test can be considered."),
    "historical comparison": (
        "historical settlement or assignment",
        "Need the pending metric or documentary roster and deduplication evidence for the linked arms."),
    "repeated delivery requires a cohort review": (
        "cohort independence",
        "Need independent subject assignment and deduplication evidence before pooling repeated deliveries."),
    "forecast": (
        "funding-dependent forecast",
        "Recompute the rollout forecast once its funding prerequisite is decided."),
}


def media_paths(ad):
    return tuple(path for path in (ad["media_path"] or "").splitlines() if path.strip())


def media_kind(path):
    return MEDIA_KINDS.get(Path(path).suffix.casefold())


def canonical_rule(text):
    text = re.sub(r"^Signed trafficking handoff for both trial variants in this placement\. |"
                  r"^Cross-check this unit against the same placement sign-off\. ", "", text, flags=re.I)
    return condensed(re.split(r"The approved package uses|Apply the limit to|A preview master is available", text)[0])


def previous_report(diagnostic, inventory):
    active = {cid for group in diagnostic["unresolved_categories"].values() for cid in group["case_ids"]}
    packets = inventory["packets"].values()
    included = {cid for packet in packets for cid in packet["cases"]}
    documents = {cid for ids in inventory["missing_documentary_evidence"].values() for cid in ids}
    return {
        "unresolved_cases": len(active), "packet_count": len(inventory["packets"]),
        "distinct_questions": len({p["question"] for p in packets}),
        "distinct_evidence_combinations": len({(tuple(p["media_observation_keys"]), tuple(p["copy_keys"]))
                                              for p in packets}),
        "case_count": len(included), "observation_count": len(inventory["observations"]),
        "reusable_annotations": sum(bool(o["reusable_full_asset_observation"])
                                    for o in inventory["observations"].values()),
        "cases_with_reported_asset_or_bounds_gap": len({cid for p in packets for cid, facts in p["cases"].items()
                                                       if facts["missing_served_bounds_or_asset_for"]}),
        "reported_asset_or_bounds_gap_cases": sorted({cid for p in packets for cid, facts in p["cases"].items()
                                                      if facts["missing_served_bounds_or_asset_for"]}),
        "cases_in_packets_or_legacy_documentary_list": len(included | documents),
        "outside_packets": sorted(active - included),
        "outside_packets_and_legacy_documentary_list": sorted(active - (included | documents)),
    }


def audit_cues(rows):
    return {row["case_id"]: {label for label, regex in (
        ("direct_video", VIDEO_REQUEST), ("direct_image", IMAGE_REQUEST),
        ("historical_creative", HISTORICAL_REQUEST), ("peer_creative", PEER_REQUEST),
    ) if regex.search(row["question"])} for row in rows}


class CaseEvidence:
    """Join candidate, comparison and peer creatives without inheriting eligibility between those roles."""

    def __init__(self, source, row, trace):
        self.source, self.row, self.trace = source, row, trace
        self.cutoff, self.question = row["as_of"], row["question"]
        self.ads = {}
        self.bindings = defaultdict(dict)
        self.authorizations = {}
        self.renders = {}
        self.comparisons = source.comparisons(self.cutoff)
        self.client_ids, self.historical_ids, self.peer_ids = set(), set(), set()
        self.asset_rules = defaultdict(set)
        self.benchmark_reference_ads = set()
        self.placement_blockers = {}
        for event in trace:
            if event["step"] == "placement":
                info = event["metrics"]
                self.placement_blockers[info["scope"]["scope_id"], info["ad_variant_id"]] = event["blockers"]
            if event["step"] == "placement_authorization":
                self.authorizations[event["scope_id"], event["ad_id"]] = {
                    "status": event["status"], "source_ids": list(event["source_ids"]),
                    "required_render": event["required_render"],
                }
                if event["required_render"]:
                    self.renders[event["scope_id"], event["ad_id"]] = event["required_render"]
            if event["step"] == "benchmark" and event.get("reference_ad_id"):
                self.benchmark_reference_ads.add(event["reference_ad_id"])
        scope_ids = {e["metrics"]["scope"]["scope_id"] for e in trace if e["step"] == "placement"}
        for sid in sorted(scope_ids):
            for delivery, ad in source.client_deliveries(sid, row["campaign_id"], self.cutoff):
                active = source.ad_limit(sid, ad["ad_id"], self.cutoff)
                self.add(ad, "current_candidate", delivery=delivery, active_limit=active)
                if active and GENERIC_VISUAL_RULE.search(active["reason"] or ""):
                    self.asset_rules[canonical_rule(active["reason"])].add(ad["ad_id"])
        for comparison_id, links in self.comparisons.items():
            for link in links:
                delivery, = source.query("delivery_report", {"delivery_id": link["delivery_id"]},
                                         cutoff=self.cutoff, date_field="delivery_date")
                ad, = source.query("ads", {"ad_id": delivery["ad_id"]})
                if ad["campaign_id"] == row["campaign_id"]:
                    self.add(ad, "historical_arm", delivery=delivery, comparison_id=comparison_id, arm_id=link["arm_id"])
        self.add_peer_creatives()

    def add(self, ad, role, *, delivery=None, active_limit=None, comparison_id=None, arm_id=None):
        aid = ad["ad_id"]
        self.ads[aid] = ad
        if role == "current_candidate":
            self.client_ids.add(aid)
        elif role == "historical_arm":
            self.historical_ids.add(aid)
        else:
            self.peer_ids.add(aid)
        did = delivery["delivery_id"] if delivery else None
        sid = delivery["scope_id"] if delivery else None
        blockers = self.placement_blockers.get((sid, aid), ())
        hard = [gate for gate in blockers if gate in {"secondary limit failed", "placement authorization failed",
                "closed capacity", "no spend capacity", "minimum confirmed outcomes unmet"}
                or gate.startswith("additional secondary limit failed")]
        item = {
            "ad_id": aid, "role": role, "scope_id": sid, "delivery_id": did,
            "comparison_id": comparison_id, "arm_id": arm_id,
            "limit_id": active_limit["limit_id"] if active_limit else None,
            "effective_rule": active_limit["reason"] if active_limit else None,
            "limit_reported_on": active_limit["reported_on"] if active_limit else None,
            "limit_effective_on": active_limit["effective_on"] if active_limit else None,
            "current_authorization": self.authorizations.get((sid, aid)) if role == "current_candidate" else None,
            "known_funding_blockers": hard if role == "current_candidate" else [],
        }
        self.bindings[aid][key(item)] = item

    def add_peer_creatives(self):
        if not PEER_REQUEST.search(self.question):
            return
        name = re.search(r"\bcan we use (.+?) to set\b|\band ([^.?!]+?)[’']s creative\b", self.question, re.I)
        brand = (name[1] or name[2]).casefold() if name else None
        ads = self.source.query("ads", {"campaign_id": self.row["campaign_id"], "ad_source": "peer"})
        matches = [ad for ad in ads if brand and ad["brand"] and
                   ad["brand"].casefold().replace("’", "'") == brand.replace("’", "'")]
        linked = [ad for ad in matches if ad["ad_id"] in self.benchmark_reference_ads]
        if linked:
            matches = linked
        reference = re.search(r"\b(delivery_\d+) as the reference extract\b", self.question, re.I)
        for ad in matches:
            delivery = None
            if reference and ad["ad_id"] in self.benchmark_reference_ads:
                delivery = next((item for item in self.source.query(
                    "delivery_report", {"delivery_id": reference[1]}, cutoff=self.cutoff, date_field="delivery_date"
                ) if item["ad_id"] == ad["ad_id"]), None)
            self.add(ad, "named_peer", delivery=delivery)

    @cache
    def segment_reports(self, delivery_id):
        return self.source.segment_reports(delivery_id, self.cutoff) if delivery_id else []

    def content_distinct_across_arms(self):
        """A shared asset and documented copy change alone do not require visual inspection."""
        for links in self.comparisons.values():
            by_arm = defaultdict(set)
            for aid in self.historical_ids:
                for binding in self.bindings[aid].values():
                    if binding["role"] != "historical_arm" or not any(
                        link["comparison_id"] == binding["comparison_id"] and link["delivery_id"] == binding["delivery_id"]
                        for link in links
                    ):
                        continue
                    observation_bounds = intervals(self.segment_reports(binding["delivery_id"]) or [])
                    asset_hashes = tuple(file[0] if (file := resolve_asset(self.source.dataset, path)) else path
                                         for path in media_paths(self.ads[aid]))
                    by_arm[binding["arm_id"]].add((asset_hashes, observation_bounds))
            fingerprints = list(by_arm.values())
            if len(fingerprints) > 1 and any(a != fingerprints[0] for a in fingerprints[1:]):
                return True
        return False


def document_needs(context, entries):
    needs = []
    rejects = [event["result"] for event in context.trace if event["step"] == "rejected_comparison"]
    for entry in entries:
        label = entry["name"]
        if label in DOC_NEEDS:
            category, explanation = DOC_NEEDS[label]
            needs.append({"category": category, "status": entry["status"], "explanation": explanation,
                          "source_ids": entry["sources"] or [context.row["case_id"]]})
        if label == "funding constraints and budget" and rejects:
            needs.append({"category": "contaminated assignment", "status": "known_failed",
                          "explanation": "Need a new eligible, disjoint assignment or settled independent comparison.",
                          "source_ids": sorted(row["comparison_id"] for row in rejects)})
    return needs


def question_specs(context, cues, open_entries):
    planned = {}
    raw = unresolved_questions(context.row, context.trace, open_entries)
    has_auth_need = any(e["name"] == "placement authorization or render window" for e in open_entries)
    all_client = context.client_ids | context.historical_ids
    for question, targets in raw.items():
        kind = "creative_question"
        if targets:
            kind = "placement_rule"
            targets = targets | context.asset_rules.get(canonical_rule(question), set())
            if VIDEO_RULE.search(question) and all(
                not any(media_kind(path) == "video" for path in media_paths(context.ads[ad]))
                for ad in targets if ad in context.ads
            ):
                targets |= {ad for ad in context.client_ids
                            if any(media_kind(path) == "video" for path in media_paths(context.ads[ad]))}
        elif "peer_creative" in cues and re.search(r"\bpeer creative\b", question, re.I):
            kind = "peer_inspiration"
            targets = context.peer_ids
        else:
            targets = all_client | context.peer_ids
            if "direct_video" in cues and not has_auth_need and not context.historical_ids:
                signed_baseline = {ad_id for ad_id in context.client_ids if any(
                    "remains approved for rollout" in (binding["effective_rule"] or "").casefold()
                    for binding in context.bindings[ad_id].values()
                )}
                if signed_baseline:
                    targets = signed_baseline | context.peer_ids
        # The underlying creative deliverable can stay open with copy as the only evidence.
        if (kind == "creative_question" and "historical_creative" in cues and not has_auth_need
                and not cues & {"direct_video", "direct_image", "peer_creative"}
                and context.historical_ids and not context.content_distinct_across_arms()):
            kind = "catalog_comparison_or_followup"
            targets = context.historical_ids
        planned[kind, question] = targets
    if not raw and not has_auth_need and cues & {"direct_video", "direct_image"}:
        not_reviewed = not any(event["step"] == "inspect_still" for event in context.trace)
        explicit_video = "direct_video" in cues
        if explicit_video or not_reviewed:
            live_video_options = {a for a in context.client_ids if any(
                b["role"] == "current_candidate" and b["limit_id"] for b in context.bindings[a].values())}
            planned["explicit_asset_review", condensed(context.question)] = (
                live_video_options if explicit_video and live_video_options and not context.historical_ids
                else all_client | context.peer_ids
            )
    # An explicit video reference requires a packet even if the only earlier packet scoped to text.
    if "direct_video" in cues and not any(
        kind != "catalog_comparison_or_followup" and any(media_kind(path) == "video"
        for aid in targets if aid in context.ads for path in media_paths(context.ads[aid]))
        for (kind, _), targets in planned.items()
    ):
        planned["explicit_video_review", condensed(context.question)] = all_client
    if "peer_creative" in cues and context.peer_ids and not any(
        targets & context.peer_ids for targets in planned.values()
    ):
        planned["peer_inspiration", condensed(context.question)] = context.peer_ids
    return planned


@cache
def resolve_asset(dataset, relative):
    path = (dataset / relative).resolve()
    if not path.is_relative_to((dataset / "media").resolve()) or not path.is_file():
        return None
    return digest(path), path


def normalized_copy(text):
    return unicodedata.normalize("NFC", text.replace("\r\n", "\n"))


class Inventory:
    def __init__(self, dataset, output, executable):
        self.dataset, self.output, self.executable = dataset, output, executable
        self.extraction = video_settings(executable)
        self.assets, self.views, self.copy, self.cases = {}, {}, {}, {}
        self.reuse_library = {}
        self.drafts = []

    def draft(self, context, kind, question, targets, priority):
        refs, copies, view_keys, links, gaps = set(), set(), set(), [], []
        video_required = kind == "explicit_video_review" or VIDEO_RULE.search(question) or (
            kind == "explicit_asset_review" and VIDEO_REQUEST.search(question)
        )
        limit_to_copy = kind == "catalog_comparison_or_followup"
        contains_video = False
        for ad_id in sorted(targets):
            ad = context.ads.get(ad_id)
            if not ad:
                gaps.append({"kind": "missing_catalog_ad", "ad_id": ad_id})
                continue
            refs.add(ad_id)
            for field in ("ad_copy", "cta"):
                if ad[field]:
                    value = {"field": field, "text": normalized_copy(ad[field])}
                    copies.add(key(value))
                    self.copy.setdefault(key(value), value)
            source_paths = media_paths(ad)
            bindings = context.bindings[ad_id].values()
            if kind == "peer_inspiration":
                bindings = [row for row in bindings if row["role"] == "named_peer"]
            if kind == "placement_rule":
                bindings = [row for row in bindings if row["role"] == "current_candidate"]
            for binding in bindings:
                link = {**binding, "attached_files": list(source_paths), "views": [], "segment_reports": []}
                refs.update(binding[field] for field in ("limit_id", "delivery_id", "comparison_id", "scope_id")
                            if binding[field])
                reports = None
                for relative in source_paths:
                    modality = media_kind(relative)
                    if not modality:
                        gaps.append({"kind": "unsupported_asset_format", "ad_id": ad_id, "path": relative})
                        continue
                    if limit_to_copy:
                        continue
                    if video_required and modality != "video":
                        continue
                    file = resolve_asset(self.dataset, relative)
                    if file is None:
                        gaps.append({"kind": "missing_attached_asset", "ad_id": ad_id, "path": relative})
                        continue
                    source_hash, full_path = file
                    self.assets.setdefault(source_hash, {"modality": modality, "paths": set()})["paths"].add(relative)
                    bounds, crop, boundaries = None, None, set()
                    if modality == "video":
                        contains_video = True
                        if reports is None:
                            reports = context.segment_reports(binding["delivery_id"]) or []
                            link["segment_reports"] = reports
                        bounds = intervals(reports) or None
                        boundaries = {row[field] for row in reports
                                      for field in ("segment_start_ms", "segment_end_ms")}
                        refs.update(row["segment_report_id"] for row in reports)
                        if not bounds and binding["role"] != "named_peer":
                            gaps.append({"kind": "missing_historical_segment_bounds",
                                         "ad_id": ad_id, "delivery_id": binding["delivery_id"]})
                    else:
                        render = context.renders.get((binding["scope_id"], ad_id))
                        crop = crop_view(full_path, render["visible_top_fraction"] if render else None)
                    view_parts = {"asset_sha256": source_hash, "modality": modality, "crop": crop, "intervals": bounds}
                    temporary_key = key(view_parts)
                    view = self.views.setdefault(temporary_key, {
                        **view_parts, "boundaries": set(), "planning_priority": set(),
                        "requires_continuous_review": False, "requires_audio_review": False,
                    })
                    view["boundaries"].update(boundaries)
                    link_priority = ("funding" if priority == "funding" and binding["role"] == "current_candidate"
                                     and not binding["known_funding_blockers"] else "followup")
                    view["planning_priority"].add(link_priority)
                    if modality == "video":
                        review_text = context.question + " " + question
                        audible = bool(AUDIO_REQUEST.search(review_text))
                        view["requires_continuous_review"] |= audible or bool(MOTION_REQUEST.search(review_text))
                        view["requires_audio_review"] |= audible
                    view_keys.add(temporary_key)
                    link["views"].append(temporary_key)
                if not source_paths and video_required:
                    link["media_disposition"] = "catalog_declares_no_attachment_for_video_requirement"
                elif not source_paths:
                    link["media_disposition"] = "catalog_declares_no_attachment"
                links.append(link)
        if video_required and not contains_video:
            gaps.append({"kind": "required_video_has_no_bound_asset", "ad_ids": sorted(targets)})
        if kind == "peer_inspiration" and not targets:
            gaps.append({"kind": "named_peer_creative_not_linked"})
        if not targets and not gaps:
            gaps.append({"kind": "no_eligible_creative_candidate"})
        self.drafts.append({
            "case_id": context.row["case_id"], "as_of": context.cutoff, "question": question,
            "kind": kind, "priority": priority, "copy_keys": sorted(copies), "views": sorted(view_keys),
            "source_ids": sorted(refs), "links": links,
            "gaps": list({key(gap): gap for gap in gaps}.values()),
        })

    def prepare_views(self, reviewed):
        remap, prepared = {}, {}
        views_by_asset = defaultdict(list)
        cache = ObservationCache(self.output / "observations")
        for temporary_key, view in self.views.items():
            media_type = view["modality"]
            extraction = (IMAGE_SETTINGS if media_type == "image"
                          else {**self.extraction, "reported_boundary_ms": sorted(view["boundaries"])})
            identity = view_identity(view["asset_sha256"], media_type, crop=view["crop"],
                                     intervals=view["intervals"], extraction=extraction)
            view_key = remap[temporary_key] = key(identity)
            prepared[view_key] = {"identity": identity, "priority": sorted(view["planning_priority"]),
                                  "requires_continuous_review": view["requires_continuous_review"],
                                  "requires_audio_review": view["requires_audio_review"],
                                  "reuse_record_keys": []}
            views_by_asset[view["asset_sha256"]].append(view_key)

        def record_artifact(artifact):
            return {**artifact, "path": artifact["path"].relative_to(self.output).as_posix()}

        for asset_hash, keys in sorted(views_by_asset.items()):
            path_list = self.assets[asset_hash]["paths"]
            relative = min(path_list)
            source = self.dataset / relative
            folder = self.output / "views" / asset_hash
            if self.assets[asset_hash]["modality"] == "image":
                for view_key in sorted(keys):
                    view = prepared[view_key]
                    crop = view["identity"]["crop_pixels"]
                    artifact = write_image(source, crop, folder / f"{view_key}.png")
                    view["image"] = record_artifact(artifact)
                    view["reference"] = {"kind": "original_image", "path": relative, "sha256": asset_hash}
                    if not crop and asset_hash in reviewed:
                        prior = legacy_observation(view_key, asset_hash, reviewed[asset_hash])
                        view["reuse_record_keys"].append(cache.write(
                            prior, view=view["identity"], prepared_artifacts={asset_hash: {"input_kind": "original_image"}}
                        ))
                continue
            timeline = video_timeline(self.executable, source)
            selected = {}
            for view_key in sorted(keys):
                identity = prepared[view_key]["identity"]
                selected[view_key] = target_frames(timeline, identity["observed_intervals_ms"],
                                                   identity["extraction"]["reported_boundary_ms"])
            frames = write_frames(self.executable, source, timeline,
                                  {frame for candidates, _ in selected.values() for frame in candidates}, folder)
            for view_key in sorted(keys):
                view = prepared[view_key]
                candidates, uncovered = selected[view_key]
                view["frames"] = [record_artifact(frames[frame.ordinal]) for frame in candidates]
                view["reference"] = {"kind": "original_video", "path": relative, "sha256": asset_hash,
                                     "duration_ms": float(timeline.duration), "audio_stream_count": timeline.audio_stream_count,
                                     "time_origin": TIMELINE, "first_video_pts": timeline.frames[0].pts,
                                     "time_base": timeline.time_base_text}
                intervals_ms = view["identity"]["observed_intervals_ms"]
                view["extent"] = ("reported_original_intervals" if intervals_ms else "original_asset_reference")
                view["intervals_without_decoded_frame"] = uncovered
                view["reported_tail_beyond_video_ms"] = ([hi for _, hi in intervals_ms if hi > timeline.duration]
                                                         if intervals_ms else [])
        for asset in self.assets.values():
            asset["paths"] = sorted(asset["paths"])
        for media_hash, entry in sorted(reviewed.items()):
            identity = view_identity(media_hash, "image", extraction=IMAGE_SETTINGS)
            view_key = key(identity)
            record = legacy_observation(view_key, media_hash, entry)
            record_key = cache.write(record, view=identity,
                                     prepared_artifacts={media_hash: {"input_kind": "original_image"}})
            self.reuse_library[view_key] = {"identity": identity, "record_key": record_key,
                                            "linked_to_active_view": view_key in prepared}
        return remap, prepared

    def packets(self, remap):
        packets, groups = {}, {}
        for draft in self.drafts:
            cid = draft["case_id"]
            views = sorted(remap[view] for view in draft["views"])
            bundle = {"media_view_keys": views, "copy_keys": draft["copy_keys"]}
            bundle_key = key(bundle)
            group = groups.setdefault(bundle_key, {**bundle, "packet_keys": set(), "case_ids": set()})
            task = {"question": draft["question"], "kind": draft["kind"], "evidence_group": bundle_key}
            task_key = key(task)
            packet = packets.setdefault(task_key, {**task, "cases": {}})
            group["packet_keys"].add(task_key)
            group["case_ids"].add(cid)
            links = [{**link, "views": sorted(remap[view] for view in link["views"])} for link in draft["links"]]
            packet["cases"][cid] = {"as_of": draft["as_of"], "priority": draft["priority"],
                                   "source_ids": draft["source_ids"], "links": links, "gaps": draft["gaps"]}
            self.cases[cid]["packet_keys"].append(task_key)
        for group in groups.values():
            group.update(packet_keys=sorted(group["packet_keys"]), case_ids=sorted(group["case_ids"]))
        return packets, groups


def legacy_observation(view_key, asset_hash, annotation):
    source = {"artifact_sha256": asset_hash, "input_kind": "original_image",
              "legacy_annotation_sha256": key(annotation)}
    facts = [
        ("composition", annotation["image_layout"], None),
        ("visible_detail", annotation["detail"], None),
        ("product_identity", annotation["featured_flavor"], None),
        ("visible_text", annotation["in_image_copy"], annotation["in_image_copy"]),
        ("visible_detail", annotation["cup_count"], None),
    ]
    return {"schema": SCHEMA, "subject": {"kind": "media_view", "key": view_key},
            "observer": {"method": "manual", "name": "existing project still observations",
                         "version": "still_observations.json legacy v1"},
            "facts": [{"kind": kind, "scope": "full_still", "status": "observed", "value": value, "source": source,
                       **({"literal_text": literal} if literal else {})} for kind, value, literal in facts]}


def case_labels(entries):
    return {f"{entry['impact']}: {entry['name']}" for entry in entries if not entry["resolved"]}


def inventory_coverage(inventory, packets, groups, views, earlier, cues):
    packet_cases = {cid for item in packets.values() for cid in item["cases"]}
    documents = {cid for cid, item in inventory.cases.items() if item["documentary_requirements"]}
    base_open = {cid for cid, item in inventory.cases.items() if item["phase4a_open_obligations"]}
    gaps = Counter()
    case_gaps = defaultdict(set)
    for packet in packets.values():
        for cid, uses in packet["cases"].items():
            for gap in uses["gaps"]:
                case_gaps[gap["kind"]].add(cid)
    for packet in packets.values():
        view_ids = groups[packet["evidence_group"]]["media_view_keys"]
        for kind, condition in (
            ("reported_tail_exceeds_decoded_picture", any(views[vid].get("reported_tail_beyond_video_ms")
                                                           for vid in view_ids)),
            ("reported_interval_without_decoded_frame", any(views[vid].get("intervals_without_decoded_frame")
                                                             for vid in view_ids)),
        ):
            if condition:
                case_gaps[kind].update(packet["cases"])
    gaps.update({name: len(ids) for name, ids in case_gaps.items()})
    priority_packets = {pid for pid, item in packets.items()
                        if any(row["priority"] == "funding" for row in item["cases"].values())}
    priority_groups = {packets[pid]["evidence_group"] for pid in priority_packets}
    priority_views = {view_id for view_id, view in views.items() if "funding" in view["priority"]}
    ready = {vid for vid in priority_views if views[vid]["identity"]["modality"] == "image"
             or (views[vid].get("extent") == "reported_original_intervals" and
                 not views[vid]["intervals_without_decoded_frame"] and not views[vid]["reported_tail_beyond_video_ms"])}
    frames = {frame["path"] for view in views.values() for frame in view.get("frames", ())}
    doc_only = base_open - packet_cases
    if doc_only - documents:
        raise ValueError(f"Unexplained Phase 4A cases outside prepared packets: {sorted(doc_only - documents)}")
    migration = {}
    for cid in earlier["reported_asset_or_bounds_gap_cases"]:
        data = [p for p in packets.values() if cid in p["cases"]]
        if cid in case_gaps["missing_historical_segment_bounds"]:
            disposition = "historical bounds still missing for an active media need"
        elif data and all(p["kind"] == "catalog_comparison_or_followup" for p in data):
            disposition = "catalog comparison or follow-up uses documented copy changes"
        elif any(p["kind"] == "peer_inspiration" for p in data):
            disposition = "named peer media supplies original-asset inspiration"
        else:
            disposition = "retargeted to the relevant media, with observed intervals where required"
        migration[cid] = disposition
    batches = {
        "funding_catalog_only_groups": sorted(gid for gid in priority_groups if not groups[gid]["media_view_keys"]),
        "funding_bounded_stills": sorted(vid for vid in ready if views[vid]["identity"]["modality"] == "image"),
        "funding_bounded_video": sorted(vid for vid in ready if views[vid]["identity"]["modality"] == "video"),
        "funding_video_scope_followup": sorted(priority_views - ready),
        "creative_review_media": sorted(set(views) - priority_views),
        "creative_review_catalog_groups": sorted(gid for gid, group in groups.items()
                                                 if gid not in priority_groups and not group["media_view_keys"]),
    }
    return {
        "scored_requests_scanned": len(cues),
        "request_cues": {name: sorted(cid for cid, tags in cues.items() if name in tags)
                         for name in sorted({tag for tags in cues.values() for tag in tags})},
        "phase4a_unresolved_cases": len(base_open),
        "unresolved_with_review_packets": len(base_open & packet_cases),
        "unresolved_documentary_only": len(doc_only),
        "documentary_only_by_case": {cid: inventory.cases[cid]["documentary_requirements"]
                                     for cid in sorted(doc_only)},
        "newly_tracked_review_cases": sorted(packet_cases - base_open),
        "phase4a_case_coverage": len(base_open & (packet_cases | documents)),
        "coverage_of_cases_outside_phase4a_packets": {
            cid: ("review_packet" if cid in packet_cases else "documentary_only") for cid in earlier["outside_packets"]
        },
        "case_counts_by_media_gap": dict(gaps),
        "case_ids_by_media_gap": {kind: sorted(ids) for kind, ids in case_gaps.items()},
        "legacy_media_gap_dispositions": migration,
        "recommended_inspection_batches": batches,
        "workload": {
            "packet_count": len(packets), "cases_with_packets": len(packet_cases),
            "distinct_questions": len({packet["question"] for packet in packets.values()}),
            "distinct_evidence_combinations": len(groups),
            "media_evidence_groups": sum(bool(group["media_view_keys"]) for group in groups.values()),
            "copy_or_document_only_groups": sum(not group["media_view_keys"] for group in groups.values()),
            "unique_assets": len(inventory.assets), "unique_media_views": len(views),
            "still_views": sum(view["identity"]["modality"] == "image" for view in views.values()),
            "video_views": sum(view["identity"]["modality"] == "video" for view in views.values()),
            "interval_video_views": sum(view.get("extent") == "reported_original_intervals" for view in views.values()),
            "reference_only_videos": sum(view.get("extent") == "original_asset_reference" for view in views.values()),
            "audio_review_views": sum(view["requires_audio_review"] for view in views.values()),
            "continuous_motion_or_audio_review_views": sum(view["requires_continuous_review"] for view in views.values()),
            "unique_prepared_frames": len(frames),
            "unique_copy_values": len(inventory.copy),
            "reusable_observation_records": sum(len(view["reuse_record_keys"]) for view in views.values()),
            "reusable_observation_library_size": len(inventory.reuse_library),
            "funding_priority_cases": len({cid for pid in priority_packets for cid, use in packets[pid]["cases"].items()
                                           if use["priority"] == "funding"}),
            "funding_priority_packets": len(priority_packets),
            "funding_priority_groups": len(priority_groups),
            "funding_priority_assets": len({views[vid]["identity"]["asset_sha256"] for vid in priority_views}),
            "funding_priority_views": len(priority_views), "funding_views_ready_for_bounded_review": len(ready),
            "funding_views_with_unverified_historical_extent": len(priority_views - ready),
        }
    }


def run(dataset, prior_dir, output, executable):
    diagnostic_path = prior_dir / "diagnostic.json"
    legacy_path = prior_dir / "inference_inventory.json"
    diagnostic = json.loads(diagnostic_path.read_text(encoding="utf-8"))
    legacy = json.loads(legacy_path.read_text(encoding="utf-8"))
    review_path = Path(__file__).with_name("still_observations.json")
    reviewed = json.loads(review_path.read_text(encoding="utf-8"))
    earlier = previous_report(diagnostic, legacy)
    old_open = defaultdict(set)
    for label, group in diagnostic["unresolved_categories"].items():
        for cid in group["case_ids"]:
            old_open[cid].add(label)
    with (dataset / "marketing_requests.csv").open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))
    cues = audit_cues(rows)
    if len(cues) != len(rows):
        raise ValueError("Duplicate scored request IDs")
    inventory = Inventory(dataset, output, executable)
    checked = set()
    for row in rows:
        cid = row["case_id"]
        _, trace = solve(row, dataset, reviewed_media=False)
        summary, = [event for event in trace if event["step"] == "obligations"]
        open_entries = [entry for entry in summary["entries"] if not entry["resolved"]]
        if old_open.get(cid, set()) != case_labels(summary["entries"]):
            raise ValueError(f"Phase 4A obligation set changed for {cid}")
        checked.add(cid)
        if not open_entries and not cues[cid] & {"direct_video", "direct_image", "peer_creative"}:
            continue
        with Evidence(dataset, cid) as source:
            context = CaseEvidence(source, row, trace)
            strategies = question_specs(context, cues[cid], open_entries)
            docs = document_needs(context, open_entries)
            if not strategies and not docs and not open_entries:
                continue
            item = inventory.cases[cid] = {"phase4a_open_obligations": sorted(old_open.get(cid, set())),
                                           "phase4a_funding_state": summary["state"], "as_of": row["as_of"],
                                           "documentary_requirements": docs, "packet_keys": []}
            for (kind, question), targets in sorted(strategies.items()):
                funding = (kind == "placement_rule" and summary["state"] in {"provisional", "supported"})
                inventory.draft(context, kind, question, targets, "funding" if funding else "followup")
            if not strategies and not docs:
                raise ValueError(f"Unexplained open obligations in {cid}: {item['phase4a_open_obligations']}")
    if set(old_open) - checked:
        raise ValueError("Some open Phase 4A cases are absent from the scored release")
    remap, prepared = inventory.prepare_views(reviewed)
    packets, groups = inventory.packets(remap)
    coverage = inventory_coverage(inventory, packets, groups, prepared, earlier, cues)
    reference = {"phase4a_diagnostic_sha256": digest(diagnostic_path), "phase4a_inventory_sha256": digest(legacy_path),
                 "prior_still_observations_sha256": digest(review_path)}
    report = {"phase4a_inventory_audit": earlier, **coverage, "inputs": reference,
              "calls": {"paid": 0, "model_assisted_annotations": 0},
              "capabilities": {"image": IMAGE_SETTINGS, "video": inventory.extraction}}
    manifest = {"schema": "campaign-review-evidence/1", "inputs": reference, "assets": inventory.assets,
                "views": prepared, "copy": inventory.copy, "packets": packets, "evidence_groups": groups,
                "cases": inventory.cases, "reusable_observations": inventory.reuse_library,
                "summary": coverage["workload"]}
    return report, manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prior", type=Path, default=OLD_DIRECTORY)
    parser.add_argument("--out", type=Path, default=NEW_DIRECTORY)
    parser.add_argument("--ffmpeg", type=Path, default=shutil.which("ffmpeg"))
    args = parser.parse_args()
    if args.ffmpeg is None:
        parser.error("Provide the path to a local FFmpeg executable with --ffmpeg.")
    output = args.out.resolve()
    if output.is_relative_to(DATASET.resolve()) or DATASET.resolve().is_relative_to(output):
        parser.error("Choose a dedicated development artifact directory outside the kickoff data.")
    report, manifest = run(DATASET, args.prior, output, args.ffmpeg.resolve())
    write_json(output / "audit.json", report)
    write_json(output / "inventory.json", manifest)
    print(json.dumps({"phase4a_coverage": report["phase4a_case_coverage"], "workload": report["workload"],
                      "media_gaps": report["case_counts_by_media_gap"]}, indent=2))


if __name__ == "__main__":
    main()
