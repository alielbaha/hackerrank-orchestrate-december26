"""Versioned, content-addressed facts about prepared media and catalog copy."""

from fractions import Fraction
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile


SCHEMA = "campaign-creative-observation/1"
VIEW_SCHEMA = "campaign-media-view/2"
FACT_KINDS = {"visible_detail", "visible_text", "product_identity", "composition", "scene", "transition",
              "motion", "speech", "language", "cta", "audio"}
METHODS = {"full_still", "still_crop", "sampled_frames", "continuous_video", "continuous_audio", "catalog_copy"}
STATUSES = {"observed", "absent_in_reviewed_view", "indeterminate"}
DIGEST = re.compile(r"[a-f0-9]{64}")


def key(value):
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(encoded.encode("utf-8")).hexdigest()


def digest(path):
    with path.open("rb") as source:
        return file_digest(source, "sha256").hexdigest()


def write_json(path, document):
    """Write one complete UTF-8 record even if the process stops during publication."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8", newline="\n", delete=False) as file:
        temporary = Path(file.name)
        try:
            json.dump(document, file, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
            file.write("\n")
        except BaseException:
            file.close()
            temporary.unlink()
            raise
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def view_identity(asset_sha256, modality, *, crop=None, intervals=None, extraction):
    if not isinstance(asset_sha256, str) or not DIGEST.fullmatch(asset_sha256):
        raise ValueError("Invalid media content hash")
    if modality not in ("image", "video") or not isinstance(extraction, dict) or not extraction:
        raise ValueError("A media type and extraction settings are required")
    if crop is not None and (modality != "image" or len(crop) != 4 or not all(type(n) is int for n in crop)
                             or not (0 <= crop[0] < crop[2] and 0 <= crop[1] < crop[3])):
        raise ValueError("A crop must use exact oriented image pixels")
    if intervals is not None:
        if modality != "video" or not intervals:
            raise ValueError("Only a video can carry nonempty original-timeline intervals")
        previous = -1
        for start, end in intervals:
            if type(start) is not int or type(end) is not int or not 0 <= start < end or start <= previous:
                raise ValueError("Timeline intervals must be merged, sorted and disjoint")
            previous = end
    return {"schema": VIEW_SCHEMA, "asset_sha256": asset_sha256, "modality": modality,
            "crop_pixels": list(crop) if crop else None,
            "observed_intervals_ms": [list(pair) for pair in intervals] if intervals else None,
            "extraction": extraction}


def position(timing):
    if (not isinstance(timing, dict) or set(timing) != {"pts", "origin_pts", "time_base"} or
            any(type(timing[field]) is not int for field in ("pts", "origin_pts")) or
            not isinstance(timing["time_base"], str) or not re.fullmatch(r"\d+/[1-9]\d*", timing["time_base"])):
        raise ValueError("A video point requires original integer PTS, origin and a positive time base")
    time_base = Fraction(timing["time_base"])
    if time_base <= 0:
        raise ValueError("A video time base must be positive")
    return Fraction(timing["pts"] - timing["origin_pts"]) * time_base * 1000


def valid_box(box):
    return (isinstance(box, list) and len(box) == 4 and all(type(n) in (int, float) and 0 <= n <= 1 for n in box)
            and box[0] < box[2] and box[1] < box[3])


class ObservationFieldError(ValueError):
    def __init__(self, path, expected, received, reason):
        super().__init__(reason)
        self.path = path
        self.expected = expected
        self.received = received


def validate_record(record, *, view=None, prepared_artifacts=None):
    """Reject decisions, ungrounded timestamps and whole-interval claims from sampled frames."""
    fields = {"schema", "subject", "observer", "facts"}
    if set(record) != fields or record["schema"] != SCHEMA:
        raise ValueError("Invalid observation schema or unexpected case-dependent fields")
    subject, observer, facts = record["subject"], record["observer"], record["facts"]
    if set(subject) != {"kind", "key"} or subject["kind"] not in {"media_view", "catalog_copy"}:
        raise ValueError("Invalid observation subject")
    if not DIGEST.fullmatch(subject["key"]):
        raise ValueError("The subject key must be content addressed")
    if view is not None and (subject["kind"] != "media_view" or subject["key"] != key(view)):
        raise ValueError("The observation does not match the supplied media view")
    if (not isinstance(observer, dict) or not {"method", "name", "version"} <= observer.keys()
            or not all(isinstance(observer[field], str) and observer[field].strip()
                       for field in ("method", "name", "version"))
            or observer["method"] not in {"manual", "local_model", "hosted_model", "deterministic"}
            or set(observer) - {"method", "name", "version", "provider", "model_revision", "prompt_sha256",
                               "usage_id", "configuration_sha256"}):
        raise ValueError("Observation provenance is incomplete")
    if observer["method"] in {"local_model", "hosted_model"} and (
        not all(observer.get(name) for name in ("provider", "model_revision", "usage_id"))
        or not all(DIGEST.fullmatch(observer.get(name, ""))
                   for name in ("prompt_sha256", "configuration_sha256"))
    ):
        raise ValueError("Model observations require model revision, prompt, configuration and usage provenance")
    if not isinstance(facts, list) or not facts:
        raise ValueError("An observation must contain factual entries")
    for ordinal, fact in enumerate(facts):
        path = f"$.facts[{ordinal}]"
        allowed = {"kind", "status", "scope", "value", "literal_text", "box", "point", "interval_ms",
                   "uncertainty", "source"}
        if (set(fact) - allowed or not {"kind", "status", "scope", "value", "source"} <= fact.keys()
                or fact["kind"] not in FACT_KINDS or fact["status"] not in STATUSES or fact["scope"] not in METHODS):
            raise ValueError("Invalid media fact")
        if fact["value"] is not None and not isinstance(fact["value"], (str, int, float, bool)):
            raise ValueError("A fact value must be a scalar")
        if fact["status"] == "observed" and fact["value"] is None:
            raise ObservationFieldError(f"{path}.value", "nonempty observed value", None,
                                        "A positive finding needs an observed value")
        if "literal_text" in fact and (not isinstance(fact["literal_text"], str) or not fact["literal_text"].strip()):
            raise ValueError("A transcription must contain verbatim text")
        if (fact["status"] == "observed" and fact["kind"] in {"visible_text", "speech"}
                and "literal_text" not in fact):
            raise ObservationFieldError(f"{path}.literal_text", "nonempty verbatim transcription", None,
                                        "Visible text or speech requires a transcription")
        if "uncertainty" in fact and (not isinstance(fact["uncertainty"], str) or not fact["uncertainty"].strip()):
            raise ValueError("Uncertainty must state the review limitation")
        if fact["status"] in {"indeterminate", "absent_in_reviewed_view"} and not fact.get("uncertainty"):
            raise ObservationFieldError(f"{path}.uncertainty", "nonempty review limitation", None,
                                        "Observation limits must accompany indeterminate or negative findings")
        if "box" in fact and not valid_box(fact["box"]):
            raise ObservationFieldError(f"{path}.box", "four numbers in [0, 1] with left < right and top < bottom",
                                        fact["box"], "A box must be normalized to the supplied view")
        source = fact["source"]
        if (not isinstance(source, dict) or not {"artifact_sha256", "input_kind"} <= source.keys()
                or not DIGEST.fullmatch(source["artifact_sha256"])
                or set(source) - {"artifact_sha256", "input_kind", "legacy_annotation_sha256"}):
            raise ValueError("A fact requires input provenance")
        artifact = prepared_artifacts.get(source["artifact_sha256"]) if prepared_artifacts is not None else None
        if prepared_artifacts is not None and artifact is None:
            raise ValueError("Fact cites an artifact outside the prepared inputs")
        if artifact is not None and "input_kind" in artifact and artifact["input_kind"] != source["input_kind"]:
            raise ValueError("Fact input kind does not match the actual artifact")
        if fact["scope"] == "catalog_copy" and (
            subject["kind"] != "catalog_copy" or source["input_kind"] != "catalog_copy"
        ):
            raise ValueError("A catalog transcription must cite the catalog content key")
        if fact["scope"] in {"full_still", "still_crop"}:
            cropped = fact["scope"] == "still_crop"
            if (subject["kind"] != "media_view" or (view is not None and
                (view["modality"] != "image" or bool(view["crop_pixels"]) != cropped)) or
                source["input_kind"] not in ({"prepared_still"} if cropped else {"original_image", "prepared_still"})):
                raise ValueError("A still observation must match the full image or exact prepared crop")
        if fact["scope"] in {"sampled_frames", "continuous_video", "continuous_audio"} and (
            subject["kind"] != "media_view" or (view is not None and view["modality"] != "video")
        ):
            raise ValueError("A timeline observation requires a video subject")
        if fact["scope"] == "sampled_frames":
            if ("interval_ms" in fact or "point" not in fact or fact["kind"] in {"motion", "audio", "speech", "transition"}
                    or source["input_kind"] != "frame"):
                raise ObservationFieldError(f"{path}.kind", "still-visible detail for a sampled frame", fact["kind"],
                                            "A sampled frame can establish only timestamped frame facts")
            instant = position(fact["point"])
            intervals = view["observed_intervals_ms"] if view else None
            if instant < 0 or (intervals and not any(start <= instant < end for start, end in intervals)):
                raise ValueError("Frame lies outside the inspected video view")
            if artifact is not None and artifact.get("point") != fact["point"]:
                raise ValueError("Observation timestamp differs from the supplied frame")
        elif fact["scope"] in {"continuous_video", "continuous_audio"}:
            if source["input_kind"] != "original_video" or "interval_ms" not in fact:
                raise ValueError("Continuous claims require an original stream and a reviewed interval")
            window = fact["interval_ms"]
            if not isinstance(window, list) or len(window) != 2 or not all(type(n) in (int, float) for n in window):
                raise ValueError("Continuous review needs two original-timeline offsets")
            start, end = window
            intervals = view["observed_intervals_ms"] if view else None
            if (not 0 <= start < end or (intervals and not any(lo <= start < end <= hi for lo, hi in intervals))
                    or (artifact and artifact.get("duration_ms") is not None and end > artifact["duration_ms"])):
                raise ValueError("Continuous observation exceeds reviewable bounds or spans a gap")
        elif "point" in fact or "interval_ms" in fact:
            raise ValueError("Only video or audio observations can cite a timeline")
    return record


class ObservationCache:
    def __init__(self, root):
        self.root = Path(root)

    def write(self, record, **evidence):
        validate_record(record, **evidence)
        record_key = key(record)
        path = self.root / record["subject"]["key"] / f"{record_key}.json"
        if not path.exists():
            write_json(path, record)
        else:
            self.read(record["subject"]["key"], record_key, **evidence)
        return record_key

    def read(self, subject_key, record_key, **evidence):
        if not all(DIGEST.fullmatch(digest_value) for digest_value in (subject_key, record_key)):
            raise ValueError("Invalid cache key")
        path = self.root / subject_key / f"{record_key}.json"
        with path.open(encoding="utf-8") as source:
            record = json.load(source)
        if key(record) != record_key or record["subject"]["key"] != subject_key:
            raise ValueError("Observation cache content does not match its keys")
        return validate_record(record, **evidence)
