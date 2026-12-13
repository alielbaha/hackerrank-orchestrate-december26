"""Bind independent observations to the current candidate's approved creative."""

from dataclasses import asdict
from fractions import Fraction
import re

from conditions import (Evaluation, Status, combine, conflicting_requirements, contains_text,
                        enforce_permission_guards, numeric_value, reconcile, validate_program)
from eligibility import signed_creative_condition
from observation_cache import digest, key, position
from requirements import Resolution
from reviewed_media import Gate


EXPLICIT = re.compile(
    r"\b(?:placement approval requires the shipped creative to use [^.]+|"
    r"(?:the )?(?:delivered|shipped|served) (?:creative|artwork|video|image) must "
    r"(?:show|include|contain|display|use|omit) [^.]+)", re.I
)
ADMIN = (
    "Signed trafficking handoff for both trial variants in this placement.",
    "The approved package uses the delivered ad and its associated asset, caption, and CTA.",
    "Check the media as served.",
    "Apply the limit to the footage that actually played in this placement.",
    "A preview master is available for production reference.",
)


def instruction(question, signed):
    """Use a specific active authorization, or the explicit request clause."""
    explicit = EXPLICIT.search(question)
    if signed and signed_creative_condition({"reason": signed}):
        remainder = signed
        for sentence in ADMIN:
            remainder = remainder.replace(sentence, "")
        sentences = [piece.strip() for piece in re.split(r"(?<=[.!?])\s+(?=[A-Z“])", remainder.strip())
                     if piece.strip()]
        # A specific user requirement and a different signed condition must both be upheld.
        if explicit:
            sentences.append(explicit[0])
        return sentences
    if explicit:
        return [explicit[0]]
    return []


def compile_explicit_package(sentences, media):
    """Ground documented copy, visual and message requirements directly in the request."""
    if len(sentences) != 1:
        return None
    match = re.fullmatch(
        r"Placement approval requires the shipped creative to use (.+?) (wording and visual|creative and copy|guide message)",
        sentences[0], re.I,
    )
    if not match:
        return None
    topic, form = match.groups()
    message = form.casefold() == "guide message"
    if message:
        topic += " guide"
    modalities = ("copy",) if message else ("copy", media)
    leaves = [{"id": modality, "sentence": 0, "anchor": topic, "modality": modality,
               "predicate": "description", "subject": f"{topic} in the {modality}",
               "expected": topic, "temporal": "", "spatial": ""} for modality in modalities]
    return {"leaves": leaves, "expression": modalities[0] if len(modalities) == 1 else {"all": list(modalities)}}


def observed_claim(leaf, raw, evidence, metadata):
    uid = metadata["response_id"]
    missing = Evaluation(Status.UNKNOWN, f"{leaf['subject']}: evidence inconclusive in {uid}.")
    if leaf["predicate"] == "unsupported":
        return Evaluation(Status.UNSUPPORTED_CONDITION, f"{leaf['anchor']!r} has no supported observable mapping.")
    if not isinstance(raw, dict) or set(raw) != {"finding", "witnesses", "detail", "quote", "amount", "unit"}:
        return missing
    mode, witnesses, detail, quote = (raw[field] for field in ("finding", "witnesses", "detail", "quote"))
    if (mode not in {"present", "absent", "contrary"} or not isinstance(witnesses, list) or not witnesses
            or not isinstance(detail, str) or not detail.strip() or not isinstance(quote, str)):
        return missing
    medium = leaf["modality"]
    allowed = {"video": {"video", "frame"}, "image": {"image"}, "audio": {"audio", "video"}}
    if any(not isinstance(ref, str) or ref not in evidence
           or evidence[ref]["medium"] not in allowed.get(medium, {medium}) for ref in witnesses):
        # Catalog clauses have an independent deterministic binding path when
        # the exact quote establishes the source even if a response mislabels it.
        located = [ref for ref, item in evidence.items() if medium in {"copy", "cta", "record"}
                   and item["medium"] == medium and quote and contains_text(item.get("text", ""), quote)]
        if len(located) != 1:
            return missing
        witnesses = located
    quoted = [evidence[ref].get("text") for ref in witnesses if "text" in evidence[ref]]
    if quoted and (not quote or not any(contains_text(text, quote) for text in quoted)):
        return missing
    if (mode == "absent" and medium == "video" and not metadata.get("dense")
            or leaf["predicate"] == "throughout" and medium == "video" and not metadata.get("dense")
            or mode == "absent" and medium in {"copy", "cta", "record"}):
        return missing
    if leaf["predicate"] == "literal_text" and mode == "present" and not quote:
        return missing
    points = [position(evidence[ref]["point"]) for ref in witnesses if "point" in evidence[ref]]
    if medium == "video" and metadata["role"] == "independent_frames":
        if not points:
            return missing
        if leaf["predicate"] == "before" and mode == "present" and (len(points) < 2 or points[0] >= points[1]):
            return missing
        if leaf["predicate"] == "opening" and (metadata.get("first_pts") is None
                                                or Fraction(metadata["first_pts"]) not in points):
            return missing
        if mode == "contrary" and leaf["predicate"] not in {"opening", "before"} and not metadata.get("dense"):
            return missing
    if leaf["predicate"] == "quantity" and mode == "present":
        # The compiled structure uses a measurable operator and value, never a model-supplied verdict alone.
        comparison = re.fullmatch(r"(==|<=|>=|<|>)\s*([\d.,]+)\s*(ms|s|seconds|usd|%|count)", leaf["expected"], re.I)
        try:
            if not comparison:
                return Evaluation(Status.UNSUPPORTED_CONDITION, "The quantitative requirement has no bound operator.")
            op, amount, unit = comparison.groups()
            expected_unit, expected = numeric_value(amount, unit)
            actual_unit, actual = numeric_value(raw["amount"], raw["unit"])
        except (KeyError, TypeError, ValueError, AttributeError, ZeroDivisionError):
            return missing
        if expected_unit != actual_unit:
            return missing
        if not {"==": actual == expected, "<=": actual <= expected, ">=": actual >= expected,
                "<": actual < expected, ">": actual > expected}[op]:
            mode = "contrary"
    refs = tuple(evidence[ref]["source_ref"] for ref in witnesses)
    timing = ", ".join(f"{float(pts):.1f} ms" for pts in points)
    explanation = detail + (f" Verbatim evidence {quote!r}." if quote and (
        quoted or leaf["predicate"] == "literal_text") else "")
    if timing:
        explanation += f" Observed at original PTS {timing}."
    return Evaluation(Status.SATISFIED if mode == "present" else Status.CONTRADICTED,
                      explanation, tuple(dict.fromkeys((*refs, uid))))


def check_packet(packet):
    data = packet["candidate"]
    if packet["first"]["model"] == packet["second"]["model"]:
        raise ValueError("Independent evidence passes must use distinct model revisions")
    program = validate_program(packet["program"], data["sentences"], source_id=data["source_id"],
                               scope=[data["case_id"], data["scope_id"], data["ad_id"], data["as_of"]])
    try:
        program = enforce_permission_guards(program)
    except ValueError as exc:
        return program, {}, Evaluation(Status.UNSUPPORTED_CONDITION, str(exc))
    passes = [packet["first"], packet["second"]]
    results = {}
    for lid, leaf in program["leaves"].items():
        evaluated = []
        for attempt in passes:
            finding = attempt["result"].get(lid)
            if isinstance(finding, dict) and leaf["predicate"] == "literal_text" and finding.get("quote") in (
                    program["sentences"]) and not contains_text(leaf["expected"], finding["quote"]):
                finding = None  # Quoting a rule is no evidence of text within the render.
            evaluated.append(observed_claim(leaf, finding, attempt["evidence"], attempt))
        results[lid] = reconcile(*evaluated)
    faithful = all(attempt["faithful"] for attempt in passes)
    if not faithful:
        overall = Evaluation(Status.UNSUPPORTED_CONDITION,
                             "An independent pass flagged incomplete or nonliteral instruction interpretation.")
    elif conflicting_requirements(program):
        overall = Evaluation(Status.CONFLICTING, "Applicable source instructions require opposite evidence.")
    else:
        overall = combine(program["expression"], results)
        source = " ".join(data["sentences"])
        modalities = {leaf["modality"] for leaf in program["leaves"].values()}
        if (overall.status == Status.CONTRADICTED and EXPLICIT.search(source)
                and re.search(r"\b(?:explainer|walkthrough)\b", source, re.I)
                and not re.search(r"\b(?:on screen|in (?:the )?(?:artwork|image|video|caption|copy))\b", source, re.I)
                and ("copy" not in modalities or not modalities & {"image", "video"})):
            overall = Evaluation(Status.UNKNOWN,
                                 "The placement specifies the shipped explainer package. A single modality "
                                 "cannot establish that the complete package lacks the required explanation.",
                                 overall.refs)
        package = re.search(r"\b(?:creative and copy|wording and visual)\b", source, re.I)
        copy_checks = [results[lid] for lid, leaf in program["leaves"].items() if leaf["modality"] == "copy"]
        complementary = [lid for lid, leaf in program["leaves"].items() if leaf["modality"] in {"image", "video"}
                         and leaf["predicate"] == "description" and results[lid].status == Status.CONTRADICTED]
        if (overall.status == Status.CONTRADICTED and package and complementary
                and copy_checks and all(value.status == Status.SATISFIED for value in copy_checks)
                and any(isinstance(attempt["result"].get(lid), dict)
                        and attempt["result"][lid].get("finding") == "absent"
                        for lid in complementary for attempt in passes)):
            overall = Evaluation(Status.UNKNOWN, "The copy supports the theme. The required relationship between "
                                 "the creative and the copy is unresolved from the visual observations.", overall.refs)
    return program, results, overall


class BoundConditionGate:
    """Apply only revalidated evidence for this source, creative, scope and cutoff."""

    def __init__(self, packets):
        self.packets = {}
        for packet in packets:
            candidate = packet["candidate"]
            name = (candidate["case_id"], candidate["scope_id"], candidate["ad_id"])
            if name in self.packets:
                raise ValueError("Multiple creative evidence packets for one placement")
            self.packets[name] = packet

    def applies(self, case_id, placement_key):
        return (case_id, *placement_key) in self.packets

    def __call__(self, source, item, _text, bounds, segment_refs, crop_percent):
        packet = self.packets.get((source.case_id, *item.key))
        if packet is None:
            return None
        candidate = packet["candidate"]
        limit_id = item.limit["limit_id"] if item.limit else None
        signed = item.limit["reason"] if item.limit else None
        path = item.ad["media_path"] or ""
        if (candidate["as_of"] != str(item.req.cutoff) or candidate["path"] != path
                or candidate["limit_id"] != limit_id or candidate["signed"] != signed
                or candidate["sentences"] != instruction(item.req.question, signed)
                or candidate["copy_sha256"] != key([item.ad["ad_copy"], item.ad["cta"]])
                or set(candidate["delivery_ids"]) != set(item.delivery_ids)
                or set(candidate["segment_ids"]) != set(segment_refs)
                or crop_percent not in (None, Fraction(100)) or "\n" in path):
            return None
        identity = candidate["identity"]
        if identity["modality"] == "video" and (len(bounds) != len(item.delivery_ids) or any(
                row["observed_intervals_ms"] != identity["observed_intervals_ms"] for row in bounds)):
            return None
        resolved = (source.dataset / path).resolve()
        if (not resolved.is_relative_to((source.dataset / "media").resolve()) or not resolved.is_file()
                or digest(resolved) != identity["asset_sha256"] or identity["crop_pixels"] is not None):
            return None
        program, results, overall = check_packet(packet)
        refs = (candidate["source_id"], item.key[1], path, *segment_refs, *overall.refs)
        source.record("creative_conditions", ad_id=item.key[1], scope_id=item.key[0], program=program,
                      conditions={k: asdict(v) for k, v in results.items()}, result=asdict(overall))
        status = {Status.SATISFIED: Resolution.VERIFIED, Status.CONTRADICTED: Resolution.FAILED}.get(
            overall.status, Resolution.UNRESOLVED)
        return Gate(status, overall.reason, tuple(dict.fromkeys(refs)))
