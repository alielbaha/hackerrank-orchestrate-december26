"""Apply independently reviewed media cues to current, documentary placement terms."""

from dataclasses import dataclass
from functools import cache
import json
from pathlib import Path
import re

from observation_cache import digest, position, validate_record
from requirements import Resolution


REVIEW = Path(__file__).with_name("docs") / "phase4b2_review.json"
PICKUP = "show a working pickup-time choice in the video itself"


@dataclass(frozen=True)
class Gate:
    status: Resolution
    detail: str
    refs: tuple[str, ...] = ()


@cache
def reviewed_rows():
    rows = json.loads(REVIEW.read_bytes())
    for row in rows:
        record = row["observation"]
        validate_record(record, view=row["view"], prepared_artifacts=row["artifacts"])
        if record["observer"]["method"] != "manual":
            raise ValueError("Funding-critical cues require an independent review")
        if len(row["cues"]) != len(record["facts"]):
            raise ValueError("Reviewed cues and their factual references differ")
    return rows


def media_gate(source, item, text, bounds, segment_refs, crop_percent):
    question = item.req.question.casefold()
    cue = None
    video = False
    if PICKUP in text and "seattle mobile video clearance" in text:
        cue, video = "pickup_control", True
    elif "physical postal service sign" in text and "purple gift message board" in text:
        cue, video = "postal_sign_and_board", True
    elif "automation setup dialog and its trigger fields" in text:
        cue, video = "automation_setup", True
    elif "generated draft with its highlights section visible" in text:
        cue, video = "release_draft_highlights", True
    elif "discussion shot with the laptop out of frame" in text:
        cue, video = "discussion_without_laptop", True
    elif "opening shot with the presenter visibly at an open laptop" in text:
        cue, video = "opening_with_laptop", True
    elif "use provider and model as the dimensions for tracing ai spend" in text:
        cue = "provider_and_model_dimensions"
    elif ("confirmed panchvati copy" in question and "displays no other store address" in question
          and crop_percent is not None):
        cue = "panchvati_render"
    if cue is None:
        return None

    paths = (item.ad["media_path"] or "").splitlines()
    if video and not paths:
        return Gate(Resolution.FAILED, "The signed video condition requires an attachment. The catalog field is empty.",
                    (item.key[1],))
    if len(paths) != 1:
        return Gate(Resolution.UNAVAILABLE, "A single bound media attachment is required for this check.")
    if video and (not bounds or len(bounds) != len(item.delivery_ids)):
        return Gate(Resolution.UNAVAILABLE, "A cutoff-visible served window is missing for a candidate delivery.")

    relative = paths[0]
    path = (source.dataset / relative).resolve()
    if not path.is_relative_to((source.dataset / "media").resolve()) or not path.is_file():
        return Gate(Resolution.UNAVAILABLE, "The catalog attachment is unavailable within the supplied media directory.")
    asset_hash = digest(path)
    facts = {}
    for row in reviewed_rows():
        view = row["view"]
        if view["asset_sha256"] != asset_hash or video != (view["modality"] == "video"):
            continue
        if video:
            if any(entry["observed_intervals_ms"] != view["observed_intervals_ms"] for entry in bounds):
                continue
        else:
            pixels = view["crop_pixels"]
            exact_crop = [0, 0, row["original_size"][0], int(row["original_size"][1] * crop_percent / 100)] if (
                crop_percent is not None and crop_percent < 100) else None
            if pixels != exact_crop:
                continue
        facts.update(zip(row["cues"], row["observation"]["facts"], strict=True))
    refs = (item.key[1], relative, *segment_refs)

    def evidence(codes, status):
        details = []
        for code in codes:
            fact = facts[code]
            timing = ""
            if "point" in fact:
                timing = f" at {float(position(fact['point'])):.1f} ms"
            elif "interval_ms" in fact:
                left, right = fact["interval_ms"]
                timing = f" within {left}–{right} ms"
            literal = f" ({fact['literal_text']!r})" if "literal_text" in fact else ""
            details.append(f"{fact['value']}{literal}{timing}")
        return Gate(status, "; ".join(details) + ".", refs)

    if cue == "panchvati_render":
        copy = item.ad["ad_copy"] or ""
        if "different_store_address" in facts:
            return evidence(("different_store_address",), Resolution.FAILED)
        location = re.search(r"\bpanchvati\s*,?\s*nashik|पंचवटी\s*,?\s*नाशिक", copy, re.I)
        if "no_other_store_address" in facts and location:
            return evidence(("no_other_store_address",), Resolution.VERIFIED)
    elif cue == "pickup_control":
        if {"order_ahead", "pickup_asap", "pickup_schedule"} <= facts.keys():
            if re.search(r"order in the starbucks app and choose a pickup time", item.ad["ad_copy"] or "", re.I):
                return evidence(("order_ahead", "pickup_asap", "pickup_schedule"), Resolution.VERIFIED)
    elif cue in facts and facts[cue]["status"] == "observed":
        return evidence((cue,), Resolution.VERIFIED)
    else:
        competing = {"postal_sign_and_board": "animated_santa_card", "automation_setup": "output_without_setup",
                     "release_draft_highlights": "setup_without_output", "discussion_without_laptop":
                     "laptop_throughout"}.get(cue)
        if competing in facts:
            return evidence((competing,), Resolution.FAILED)
    return Gate(Resolution.UNRESOLVED, "No independently verified cue resolves this exact render and served window.")
