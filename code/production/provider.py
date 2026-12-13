"""Connect campaign authority, bounded observations, and placement decisions."""

from dataclasses import asdict
from fractions import Fraction
from math import isfinite
import os
from pathlib import Path
import shutil
import subprocess

from conditions import Evaluation, Status, contains_text
from observation_cache import key, position
from requirements import Obligation, ObligationImpact, Resolution
from semantic import PLACEMENT, observed_video
from production import prompts
from production.gemini import BatchedGemini, Gemini, ModelCalls, ModelError
from production.luna import HybridTransport, Luna, credential
from production.media import MediaViews, VIDEO_TYPES, playback_windows
from production.rules import (AUDIT, CERTIFICATES, PROGRAM, READINGS, RECOMMENDATIONS, TARGETS,
                              Medium, Test, evaluate, exact_excerpt, fields, record_test, validate_program)


def choice_models(name, default, fallback):
    primary = os.getenv(name, default)
    secondary = os.getenv("ORCHESTRATE_FALLBACK_MODEL", fallback)
    choices = list(dict.fromkeys((primary, secondary, fallback)))
    return tuple((choices[i % len(choices)], "LOW") for i in range(4))


def live_provider(*, api_key=None, openai_key=None, ffmpeg=None, ocr=None, allow_media=None, allow_placement=None,
                  batch=False, profile="hybrid", root=None, replay=None, replay_frames=False):
    root = root or Path(__file__).resolve().parents[2]
    models = {
        "reasoning": choice_models("ORCHESTRATE_REASONING_MODEL", "gemini-3.1-flash-lite", "gemini-3.5-flash-lite"),
        "native": choice_models("ORCHESTRATE_NATIVE_MODEL", "gemini-3-flash-preview", "gemini-3.5-flash-lite"),
        "verification": choice_models("ORCHESTRATE_VERIFICATION_MODEL", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite"),
        "certification": choice_models("ORCHESTRATE_CERTIFICATION_MODEL", "gemini-3.1-flash-lite", "gemini-3.5-flash-lite"),
    }
    ffmpeg = ffmpeg or os.getenv("ORCHESTRATE_FFMPEG") or shutil.which("ffmpeg") or "ffmpeg"
    ocr = ocr or os.getenv("ORCHESTRATE_TESSERACT") or shutil.which("tesseract")
    gemini = Gemini(api_key or credential("GEMINI_API_KEY", root),
                    spacing=float(os.getenv("ORCHESTRATE_REQUEST_SPACING", "5")))
    transport = BatchedGemini(gemini, size=6) if batch else gemini
    hybrid = profile == "hybrid"
    if hybrid:
        model = "gpt-6-luna"
        roles = ("reasoning", "verification", "planning", "certification", "recovery", "recommendation")
        models.update({role: ((model, "high"),) for role in roles})
        transport = HybridTransport(Luna(openai_key or credential("OPENAI_API_KEY", root)), transport)
    return EvidenceProvider(ModelCalls(transport, models, attempts=3 if hybrid else 4),
                            MediaViews(ffmpeg, ocr, allow_media), allow_placement=allow_placement,
                            hybrid=hybrid, replay=replay, replay_frames=replay_frames)


def check_audit(raw):
    fields(raw, ("faithful", "concern"))
    if type(raw["faithful"]) is not bool or not isinstance(raw["concern"], str):
        raise ValueError("Malformed authority audit")
    return raw


def check_readings(raw, expected_ids):
    fields(raw, ("faithful", "concern", "observations", "suggestions"))
    check_audit({name: raw[name] for name in ("faithful", "concern")})
    if not isinstance(raw["observations"], list) or not isinstance(raw["suggestions"], list):
        raise ValueError("Malformed evidence response")
    seen = set()
    for row in raw["observations"]:
        fields(row, ("id", "verdict", "detail", "quote", "witnesses", "points_ms"))
        if (row["id"] not in expected_ids or row["id"] in seen
                or row["verdict"] not in {"present", "absent", "contrary", "unknown"}
                or not all(isinstance(row[name], str) for name in ("detail", "quote"))
                or not isinstance(row["witnesses"], list)
                or not all(isinstance(name, str) for name in row["witnesses"])
                or not isinstance(row["points_ms"], list)
                or not all(is_time(time) for time in row["points_ms"])):
            raise ValueError("Unbound or invalid evidence response")
        seen.add(row["id"])
    if not all(is_time(time) for time in raw["suggestions"]):
        raise ValueError("Invalid candidate timestamp")
    return raw


def is_time(time):
    return type(time) in (int, float) and isfinite(time) and time >= 0


def original_points(points, interval):
    lo, hi = map(lambda value: Fraction(str(value)), interval)
    if any(point < lo or point >= hi for point in points) and all(0 <= point < hi - lo for point in points):
        return [point + lo for point in points]
    return points


def match_reading(leaf, reading, manifest, catalog, windows, paths, records=None):
    unknown = Evaluation(Status.UNKNOWN, "No decisive source-bound witness.", (leaf.source,))
    if not reading or reading["verdict"] == "unknown" or not reading["detail"].strip():
        return unknown
    positive = reading["verdict"] == "present"
    aliases = {"catalog.copy": "copy", "catalog.cta": "cta"}
    ids = list(dict.fromkeys(aliases.get(tag, tag) for tag in reading["witnesses"]))
    if not ids or len(set(ids)) != len(ids):
        return unknown
    valid_roles = {"image": {"image"}, "video": {"video", "frame"}, "audio": {"video", "audio"}}
    if leaf.medium in {Medium.COPY, Medium.CTA}:
        value, ad_id = catalog[leaf.medium]
        quote = bind_catalog_quote(reading["quote"], leaf.medium, catalog)
        if not quote or (ids != [leaf.medium] and (len(quote.split()) < 3 or
                                                  any(name in {"copy", "cta"} for name in ids))):
            return unknown
        refs = (leaf.source, ad_id)
        location = f"Catalog {leaf.medium} {quote!r}."
    elif leaf.medium == Medium.RECORD:
        if len(ids) != 1 or ids[0] not in (records or {}) or reading["verdict"] == "absent":
            return unknown
        record_id = ids[0]
        excerpt = exact_excerpt(reading["quote"], records[record_id]) if reading["quote"].strip() else ""
        if not excerpt:
            return unknown
        refs = (leaf.source, record_id)
        location = f"Current candidate record {record_id} states {excerpt!r}."
    elif leaf.medium == Medium.PACKAGE:
        quote = bind_catalog_quote(reading["quote"], Medium.COPY, catalog)
        if "copy" not in ids and not quote:
            return unknown
        assets = [manifest.get(tag) for tag in ids if tag not in {"copy", "cta"}]
        if any(asset is None or asset["role"] not in {"image", "video", "frame"} for asset in assets):
            return unknown
        if set(paths) != {asset["source"] for asset in assets}:
            return unknown
        if not positive and any(asset["role"] != "image" and not asset["complete"] for asset in assets):
            return unknown
        refs = (leaf.source, catalog[Medium.COPY][1], *dict.fromkeys(asset["source"] for asset in assets))
        location = "Linked catalog fields and creative."
        if quote:
            location += f" Catalog copy {quote!r}."
    else:
        roles = valid_roles[leaf.medium]
        if any(name not in manifest or manifest[name]["role"] not in roles for name in ids):
            return unknown
        witnesses = [manifest[name] for name in ids]
        points = [Fraction(str(point)) for point in reading["points_ms"]]
        frames = [Fraction(str(w["original_ms"])) for w in witnesses if w["original_ms"] is not None]
        intervals = [w["interval"] for w in witnesses if w["interval"]]
        if leaf.medium in {Medium.VIDEO, Medium.AUDIO}:
            if not points and frames:
                points = frames
            needs_point = leaf.medium == Medium.VIDEO and leaf.test != Test.THROUGHOUT and reading["verdict"] != "absent"
            if needs_point and not points:
                return unknown
            if not frames and len(intervals) == 1 and points:
                points = original_points(points, intervals[0])
            if any(not any(lo <= point < hi for lo, hi in windows)
                   or not (point in frames or any(lo <= point < hi for lo, hi in intervals)) for point in points):
                return unknown
        if reading["verdict"] == "absent" or leaf.test == Test.THROUGHOUT:
            real_coverage = {(w["source"], *w["interval"]) for w in witnesses if w["complete"] and w["interval"]}
            if leaf.medium == Medium.IMAGE:
                if set(paths) != {w["source"] for w in witnesses if w["complete"]}:
                    return unknown
            elif not windows or not {(path, *window) for path in paths for window in windows} <= real_coverage:
                return unknown
        if leaf.test == Test.BEFORE:
            if len(points) != 2 or (points[0] < points[1]) != positive:
                return unknown
        if leaf.test == Test.COINCIDENT and positive and (
                len(witnesses) != 1 or (leaf.medium != Medium.IMAGE and len(set(points)) != 1)):
            return unknown
        if leaf.test == Test.OPENING:
            if not points or not windows:
                return unknown
            lo, hi = windows[0]
            if min(points) > lo + Fraction(hi - lo, 8):
                return unknown
        if leaf.test == Test.LITERAL and positive and not contains_text(reading["quote"], leaf.expected):
            return unknown
        if leaf.test == Test.LITERAL and not positive and contains_text(reading["quote"], leaf.expected):
            return unknown
        refs = (leaf.source, *dict.fromkeys(w["source"] for w in witnesses))
        location = "Original " + ", ".join(f"{float(point):g} ms" for point in points) + "." if points else "Rendered asset."
        if reading["quote"]:
            location += f" Observed text or speech {reading['quote']!r}."
    return Evaluation(Status.SATISFIED if positive else Status.CONTRADICTED,
                      f"{location} {reading['detail']}", refs)


def bind_catalog_quote(quote, medium, catalog):
    if not quote.strip():
        return ""
    actual = exact_excerpt(quote, catalog[medium][0])
    if not actual or any(exact_excerpt(quote, value) for name, (value, _) in catalog.items() if name != medium):
        return ""
    return actual


def negated_leaves(tree, negated=False):
    if isinstance(tree, str):
        return {tree} if negated else set()
    op, children = next(iter(tree.items()))
    return set().union(*(negated_leaves(child, not negated if op == "not" else negated) for child in children))


class EvidenceProvider:
    def __init__(self, calls, media, *, allow_placement=None, hybrid=False, replay=None, replay_frames=False):
        self.calls, self.media = calls, media
        self.allow_placement = allow_placement or (lambda case, scope, ad: True)
        self.hybrid, self.replay, self.replay_frames = hybrid, replay, replay_frames

    def authorization(self, source, req, items):
        results = []
        for item in items:
            refs = [req.case_id]
            if item.limit and item.limit["reason"]:
                refs.append(item.limit["limit_id"])
            try:
                result, category, extra = self.inspect(source, req, item)
            except ModelError as exc:
                result = Evaluation(Status.UNKNOWN, f"Model {exc.category} failure ({exc.code}).")
                category, extra = "technical_failure", {}
            status = {
                Status.SATISFIED: Resolution.VERIFIED,
                Status.CONTRADICTED: Resolution.FAILED,
                Status.NOT_APPLICABLE: Resolution.VERIFIED,
            }.get(result.status, Resolution.UNAVAILABLE if category in {"missing_evidence", "technical_failure",
                                                                          "outside_sample"} else Resolution.UNRESOLVED)
            item.authorization = status
            refs = tuple(dict.fromkeys((*refs, *result.refs)))
            for ref in set(result.refs) - {req.case_id, item.limit["limit_id"] if item.limit else None}:
                source.cite(ref, result.reason)
            source.record("placement_authorization", ad_id=item.key[1], scope_id=item.key[0], status=status,
                          detail=result.reason, source_ids=refs, category=category, reviewed_still=None,
                          reviewed_media=extra.get("media", False), catalog_condition=extra.get("catalog", False),
                          required_render=extra.get("render"))
            if result.status is not Status.NOT_APPLICABLE:
                results.append((item.key[1], status, refs, category))
        if results:
            priority = (Resolution.UNRESOLVED, Resolution.UNAVAILABLE, Resolution.VERIFIED, Resolution.FAILED)
            statuses = {status for _, status, _, _ in results}
            return Obligation(PLACEMENT, ObligationImpact.FUNDING, status=next(s for s in priority if s in statuses),
                              sources=tuple(sorted({ref for _, _, refs, _ in results for ref in refs})),
                              detail=", ".join(f"{ad} {status} ({category})" for ad, status, _, category in results))
        return None

    def inspect(self, source, req, item):
        scope_id, ad_id = item.key
        if not self.allow_placement(req.case_id, scope_id, ad_id):
            return Evaluation(Status.UNKNOWN, "Placement outside the authorized evaluation sample."), "outside_sample", {}
        authorities = {req.case_id: req.question}
        if item.limit and item.limit["reason"]:
            authorities[item.limit["limit_id"]] = item.limit["reason"]
        context = {"sources": authorities, "candidate": ad_id, "as_of": req.cutoff,
                   "scope": {name: item.scope.get(name) for name in
                             ("scope_id", "region", "country", "audience", "language", "channel", "placement")}}
        paths = tuple(dict.fromkeys(path.strip() for path in (item.ad["media_path"] or "").splitlines() if path.strip()))
        context["attachment_types"] = ["video" if Path(path).suffix.lower() in VIDEO_TYPES else "still"
                                       for path in paths]
        catalog = {Medium.COPY: (item.ad["ad_copy"] or "", ad_id), Medium.CTA: (item.ad["cta"] or "", ad_id)}
        records = {item.limit["limit_id"]: item.limit["reason"]} if item.limit and item.limit["reason"] else {}
        def record(step, **details):
            source.record(step, scope_id=scope_id, ad_id=ad_id, **details)
        compiler = prompts.HYBRID_COMPILE if self.hybrid else prompts.COMPILE
        auditor = prompts.HYBRID_AUTHORITY if self.hybrid else prompts.AUTHORITY
        program = self.calls.run(record, "compile_authority", compiler, context, (), PROGRAM,
                                 lambda raw: (raw, validate_program(raw, authorities)))
        raw, (leaves, roots, standalone, crop) = program
        context = {**context, "program": raw}
        def audit_authority():
            audit = self.calls.run(record, "audit_authority", auditor, context, (), AUDIT,
                                   check_audit, role="verification")
            record("authority_audit", **audit)
            return audit
        audit = audit_authority()
        if not audit["faithful"]:
            raw, (leaves, roots, standalone, crop) = self.calls.run(
                record, "repair_authority", compiler,
                {**context, "independent_audit_feedback": audit["concern"]}, (), PROGRAM,
                lambda data: (data, validate_program(data, authorities)))
            context["program"] = raw
            audit = audit_authority()
        auditable = [leaf for leaf in leaves.values() if leaf.test != Test.UNSUPPORTED]
        bounds, segments = ([], ())
        if any(Path(path).suffix.lower() in VIDEO_TYPES for path in paths) and (
                any(leaf.medium in {Medium.VIDEO, Medium.AUDIO, Medium.PACKAGE} or leaf.test == Test.DURATION
                    for leaf in leaves.values())):
            bounds, segments = observed_video(source, item)
            record("served_video_evidence", intervals=bounds, source_ids=segments,
                   status=Resolution.VERIFIED if len(bounds) == len(item.delivery_ids) else Resolution.UNAVAILABLE)
        windows = playback_windows(item, bounds)
        values = {}
        for lid, leaf in leaves.items():
            if leaf.test == Test.UNSUPPORTED:
                values[lid] = Evaluation(Status.UNSUPPORTED_CONDITION, leaf.expected, (leaf.source,))
            elif leaf.medium == Medium.RECORD and (not self.hybrid or leaf.test in {Test.ATTACHMENTS, Test.DURATION}):
                # A catalog attachment count or segment interval can be established mechanically.
                refs = (leaf.source, *(segments if leaf.test == Test.DURATION else (ad_id,)))
                values[lid] = record_test(leaf, paths, windows, refs)
            elif leaf.test == Test.LITERAL and leaf.medium in catalog:
                field, ref = catalog[leaf.medium]
                present = contains_text(field, leaf.expected)
                values[lid] = Evaluation(Status.SATISFIED if present else Status.CONTRADICTED,
                                         f"Catalog {leaf.medium}: {field!r}. Required {leaf.expected!r}.", (leaf.source, ref))
        auditable = [leaf for leaf in auditable if leaf.id not in values]
        media_kinds = {leaf.medium for leaf in auditable} & {Medium.IMAGE, Medium.AUDIO, Medium.VIDEO, Medium.PACKAGE}
        context.update(catalog={name: value for name, (value, _) in catalog.items()}, paths=paths,
                       windows=windows, delivery_ids=item.delivery_ids, segment_ids=segments,
                       requested=[leaf.id for leaf in auditable])
        evidence_context = {name: context[name] for name in ("paths", "windows", "delivery_ids", "requested")}
        evidence_context["catalog"] = {name: catalog[name][0] for name in catalog
                                       if name in {leaf.medium for leaf in auditable} or Medium.PACKAGE in media_kinds}
        if self.hybrid:
            evidence_context["catalog_witness_ids"] = list(evidence_context["catalog"])
        evidence_context["conditions"] = [{name: value for name, value in asdict(leaf).items()
                                           if name not in {"source", "anchor"}} for leaf in auditable]
        if self.hybrid and any(leaf.medium == Medium.RECORD for leaf in auditable):
            evidence_context["candidate_records"] = records
        reads = []
        issues = []
        authority_ok = audit["faithful"]
        if auditable and authority_ok:
            cached = self.replay(source.dataset, req.case_id, item, windows) if self.replay is not None else ({}, [])
            cached_manifest, cached_notes = cached
            media_paths = paths if media_kinds and (self.replay is None or self.replay_frames) else ()
            with self.media.review(source, media_paths, windows, crop,
                                   audio=Medium.AUDIO in media_kinds,
                                   video=bool(media_kinds & {Medium.VIDEO, Medium.PACKAGE}),
                                   prepare_native=self.replay is None) as views:
                def read(task, assets, labels=(), role="verification", prior=(), use_cached=False):
                    manifest = dict(cached_manifest) if use_cached else {}
                    manifest.update((asset.id, asset.describe()) for asset in assets)
                    for label in labels:
                        manifest.setdefault(label["id"], {**label, "role": "frame", "interval": None,
                                            "original_ms": float(position(label["point"])), "complete": False})
                    try:
                        context_for_read = {**evidence_context, "evidence": list(manifest.values())}
                        if prior:
                            context_for_read["unverified_leads"] = prior
                        if use_cached:
                            context_for_read["frozen_machine_observations"] = cached_notes
                        prompt = prompts.HYBRID_READ if self.hybrid else prompts.READ
                        found = self.calls.run(record, task, prompt, context_for_read, assets, READINGS,
                                               lambda result: check_readings(result, {leaf.id for leaf in auditable}),
                                               role=role)
                        packet = {"stage": task, "evidence": manifest, "observations": found["observations"],
                                  "faithful": found["faithful"], "concern": found["concern"]}
                        record("creative_observations", **packet)
                        reads.append(packet)
                        times = [found["suggestions"], *(row["points_ms"] for row in found["observations"])]
                        clips = [asset.interval for asset in assets if asset.role == "video" and asset.interval]
                        if len(clips) == 1:
                            return [float(point) for points in times for point in
                                    original_points([Fraction(str(point)) for point in points], clips[0])]
                        return [point for points in times for point in points]
                    except ModelError as exc:
                        issues.append((task, f"model_{exc.category}"))
                        return []
                native_role = "native" if not self.hybrid or any(asset.role == "video" for asset in views.first) else "planning"
                suggestions = read("native_observation" if self.replay is None else "frozen_observation_binding",
                                   views.first, role=native_role, use_cached=self.replay is not None)
                try:
                    if self.hybrid:
                        suggestions += [note["original_ms"] for note in cached_notes if note.get("original_ms") is not None]
                        if views.streams:
                            def planned(data):
                                fields(data, ("points_ms",))
                                points = data["points_ms"]
                                if (not isinstance(points, list) or len(points) > 12 or any(
                                        not is_time(t) or not any(lo <= t < hi for lo, hi in windows) for t in points)):
                                    raise ValueError("Frame planning returned a point outside its served window")
                                return points
                            try:
                                targeted = self.calls.run(
                                    record, "plan_frame_verification", prompts.PLAN_EVIDENCE,
                                    {"windows": windows, "conditions": evidence_context["conditions"],
                                     "candidate_points": suggestions,
                                     "observations": [row for entry in reads for row in entry["observations"]]},
                                    (), TARGETS, planned, role="planning")
                                suggestions = list(dict.fromkeys((*targeted, *suggestions)))
                            except ModelError as exc:
                                issues.append(("plan_frame_verification", f"model_{exc.category}"))
                    second = views.verification(suggestions)
                    visual = [asset for asset in second if asset.role != "audio"] if self.hybrid else second
                    if self.hybrid and any(asset.role == "audio" for asset in second):
                        read("isolated_audio_observation", [asset for asset in second if asset.role == "audio"], role="native")
                    read("independent_observation", visual, views.labels,
                         use_cached=self.replay is not None and not self.replay_frames)
                    if views.streams and len(reads) >= 2:
                        unresolved = self.resolve(auditable, reads, catalog, windows, paths, records, hybrid=self.hybrid)
                        if any(leaf.medium in {Medium.VIDEO, Medium.PACKAGE} and unresolved[leaf.id].status in
                               {Status.UNKNOWN, Status.CONFLICTING} for leaf in auditable):
                            second = views.verification(suggestions, dense=True)
                            if self.hybrid:
                                second = [asset for asset in second if asset.role != "audio"]
                            leads = [row for previous in reads for row in previous["observations"]] if self.hybrid else ()
                            read("targeted_recovery", second, views.labels,
                                 role="recovery" if self.hybrid else "verification", prior=leads)
                    if len(reads) == 1:
                        if self.hybrid:
                            read("observation_recovery", visual, views.labels, role="recovery",
                                 use_cached=self.replay is not None and not self.replay_frames)
                        elif reads[0]["stage"] == "native_observation":
                            read("observation_recovery", second, views.labels)
                        else:
                            read("native_recovery", views.first, role="native")
                except (OSError, ValueError, subprocess.SubprocessError) as exc:
                    issues.append(("independent_observation", f"media_preparation_{type(exc).__name__}"))
                issues.extend(views.issues)
                values.update(self.resolve(auditable, reads, catalog, windows, paths, records, hybrid=self.hybrid))
        elif auditable:
            values.update((leaf.id, Evaluation(Status.UNKNOWN, "Authority and interpretation disagree."))
                          for leaf in auditable)
        if authority_ok:
            self.certify(record, roots, auditable, values, reads, issues)
        result = (evaluate(roots, values, standalone) if authority_ok else
                  Evaluation(Status.CONFLICTING, "Independent authority audit disagrees. " + audit["concern"]))
        category = {
            Status.SATISFIED: "verified", Status.CONTRADICTED: "genuinely_ineligible",
            Status.NOT_APPLICABLE: "no_applicable_condition", Status.CONFLICTING: "contradiction",
            Status.UNSUPPORTED_CONDITION: "unsupported_condition",
        }.get(result.status, "missing_evidence")
        if result.status not in {Status.SATISFIED, Status.CONTRADICTED, Status.NOT_APPLICABLE} and any(
                "model_" in reason or "preparation_" in reason for _, reason in issues):
            category = "technical_failure"
        evidence_key = key([req.case_id, item.key, req.cutoff, context["delivery_ids"], authorities, catalog,
                            paths, windows, str(crop), segments,
                            [sorted((tag, item["sha256"]) for tag, item in read["evidence"].items())
                             for read in reads]])
        record("creative_conditions", proof_key=evidence_key, source_ids=list(authorities), cutoff=req.cutoff,
               delivery_ids=item.delivery_ids, segment_ids=segments, windows=windows, interpretation=raw,
               authority_confirmed=authority_ok, issues=issues, conditions={lid: asdict(v) for lid, v in values.items()},
               result=asdict(result), category=category)
        return result, category, {"media": any(ref in paths for ref in result.refs),
                                  "catalog": ad_id in result.refs,
                                  "render": {"visible_top_fraction": float(crop)} if crop is not None else None}

    def recommendations(self, source, req, approved):
        if not self.hybrid or not approved:
            return approved
        facts = {str(index): row for index, row in enumerate(approved)}

        def validate(raw):
            fields(raw, ("recommendations",))
            result = []
            used = set()
            if not isinstance(raw["recommendations"], list):
                raise ValueError("Malformed creative recommendations")
            for rec in raw["recommendations"]:
                fields(rec, ("fact_id", "action", "element", "direction"))
                fact = rec["fact_id"]
                if (fact not in facts or fact in used or rec["action"] not in {"keep", "test"}
                        or not all(isinstance(rec[name], str) and rec[name].strip() and len(rec[name]) <= 400
                                   for name in ("element", "direction"))):
                    raise ValueError("Creative direction needs a unique verified source")
                used.add(fact)
                result.append({**facts[fact], "element": rec["element"],
                               "proposed_change": ("Future test. " if rec["action"] == "test" else "") + rec["direction"]})
            return result or approved
        try:
            return self.calls.run(source.record, "creative_recommendations", prompts.RECOMMEND,
                                  {"question": req.question, "verified_facts": facts}, (), RECOMMENDATIONS,
                                  validate, role="recommendation")
        except ModelError:
            return approved

    def certify(self, record, roots, leaves, values, reads, issues):
        negated = set().union(*(negated_leaves(root) for root in roots))
        material = {leaf.id: leaf for leaf in leaves if (self.hybrid or leaf.medium == Medium.PACKAGE or leaf.id in negated)
                    and values[leaf.id].status in {Status.SATISFIED, Status.CONTRADICTED}}
        if not material:
            return

        def check(raw):
            fields(raw, ("checks",))
            result = {}
            if not isinstance(raw["checks"], list):
                raise ValueError("Malformed semantic certificate")
            for row in raw["checks"]:
                fields(row, ("id", "supported", "reason"))
                if (row["id"] not in material or row["id"] in result or type(row["supported"]) is not bool
                        or not isinstance(row["reason"], str) or not row["reason"].strip()):
                    raise ValueError("Unbound semantic certificate")
                result[row["id"]] = row
            if set(result) != set(material):
                raise ValueError("Incomplete semantic certificate")
            return result

        conditions = []
        for lid, leaf in material.items():
            positive = values[lid].status == Status.SATISFIED
            selected = [{key: row[key] for key in ("detail", "quote", "witnesses")}
                        for read in reads for row in read["observations"] if row["id"] == lid
                        and (row["verdict"] == "present" if positive else row["verdict"] in {"absent", "contrary"})]
            conditions.append({"id": lid, "subject": leaf.subject, "predicate": leaf.expected,
                               "authority_clause": leaf.anchor,
                               "positive_proposition": positive, "bound_evidence": values[lid].reason,
                               "observations": selected})
        try:
            certificates = self.calls.run(record, "certify_semantics",
                                          prompts.HYBRID_CERTIFY if self.hybrid else prompts.CERTIFY,
                                          {"conditions": conditions},
                                          (), CERTIFICATES, check, role="certification")
        except ModelError as exc:
            issues.append(("certify_semantics", f"model_{exc.category}"))
            certificates = {lid: {"supported": False, "reason": "Independent semantic confirmation unavailable."}
                            for lid in material}
        record("semantic_certificate", conditions=conditions, checks=certificates)
        for lid, certificate in certificates.items():
            if not certificate["supported"]:
                values[lid] = Evaluation(Status.UNKNOWN, certificate["reason"], values[lid].refs)

    @staticmethod
    def resolve(leaves, reads, catalog, windows, paths, records=None, *, hybrid=False):
        values = {}
        for leaf in leaves:
            observations = []
            originals = []
            for read in reads:
                row = next((row for row in read["observations"] if row["id"] == leaf.id), None)
                evaluation = match_reading(leaf, row, read["evidence"], catalog, windows, paths, records)
                if evaluation.status != Status.UNKNOWN:
                    observations.append((read["stage"], evaluation))
                    originals.append((read, row, evaluation))
            if leaf.test == Test.LITERAL and leaf.medium in {Medium.IMAGE, Medium.VIDEO} and any(
                    evidence.status == Status.SATISFIED for _, evidence in observations):
                hit = next((entry for read in reads for entry in read["evidence"].values()
                            if entry["role"] in {"image", "frame"} and contains_text(entry.get("ocr", ""), leaf.expected)),
                           None)
                if hit:
                    location = f" at original {hit['original_ms']:g} ms" if hit["original_ms"] is not None else ""
                    observations.append(("local_ocr", Evaluation(
                        Status.SATISFIED, f"Local OCR{location} corroborates {leaf.expected!r}.",
                        (leaf.source, hit["source"]))))
            statuses = {value.status for _, value in observations}
            refs = tuple(dict.fromkeys(ref for _, value in observations for ref in value.refs))
            if len(statuses) > 1:
                if hybrid and leaf.medium == Medium.VIDEO and leaf.test in {Test.SEMANTIC, Test.LITERAL}:
                    resolved = resolve_video_absence(originals, refs)
                    if resolved:
                        values[leaf.id] = resolved
                        continue
                values[leaf.id] = Evaluation(Status.CONFLICTING, "Source-bound evidence contradicts across reads.", refs)
                continue
            if len(observations) >= 2:
                # An isolated verification needs at least one directly bound non-sheet point for spatial detail,
                # or a frame ID baked into a sheet with known source PTS for a sequence.
                precise = leaf.medium != Medium.VIDEO or any(
                    any(w["role"] == "frame" for w in read["evidence"].values()) and
                    any(row["id"] == leaf.id and any(
                        read["evidence"].get(tag, {}).get("role") == "frame" for tag in row["witnesses"])
                        for row in read["observations"]) for read in reads)
                continuous = leaf.test == Test.THROUGHOUT or all(
                    row["verdict"] == "absent" for read in reads for row in read["observations"] if row["id"] == leaf.id)
                if precise or continuous:
                    values[leaf.id] = Evaluation(next(iter(statuses)), " ".join(dict.fromkeys(
                        value.reason for _, value in reversed(observations))), refs)
                    continue
            values[leaf.id] = Evaluation(Status.UNKNOWN, "Insufficient independently bound evidence.", (leaf.source,))
        return values


def resolve_video_absence(readings, refs):
    """Two targeted observations can disprove a continuous reader's claim of absence."""
    negative = [row for _, row, result in readings if result.status == Status.CONTRADICTED]
    if not negative or any(row["verdict"] != "absent" for row in negative):
        return None
    targeted = []
    for read, row, result in readings:
        if result.status != Status.SATISFIED:
            continue
        evidence = [read["evidence"].get(tag, {}) for tag in row["witnesses"]]
        if evidence and all(entry.get("role") == "frame" and entry.get("point") is not None
                            for entry in evidence):
            targeted.append((read["stage"], result))
    if len({name for name, _ in targeted}) < 2:
        return None
    reason = "Two checks found the cue at bound source frames. " + " ".join(
        dict.fromkeys(value.reason for _, value in targeted))
    return Evaluation(Status.SATISFIED, reason, refs)
