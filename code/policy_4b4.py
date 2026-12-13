"""Detect evidence gaps and route deterministic, source-bound confirmation."""

from itertools import combinations
import json
from math import ceil, floor

from PIL import Image

from native_video import read_ocr
from observation_cache import ObservationCache, digest, valid_box
from refine_4b4 import adaptive_windows
from select_4b4 import INVENTORY, OUT, freeze


def overlaps(a, b):
    if not a or not b:
        return a == b
    return max(a[0], b[0]) < min(a[1], b[1])


def contradictory(facts):
    for left, right in combinations(facts, 2):
        if left["kind"] != right["kind"] or not overlaps(left.get("interval_ms"), right.get("interval_ms")):
            continue
        same_claim = left.get("value") == right.get("value") and bool(left.get("value"))
        opposed = {left["status"], right["status"]} == {"observed", "absent_in_reviewed_view"}
        shared_box = left.get("box") is not None and left["box"] == right.get("box")
        different_text = bool(left.get("literal_text") and right.get("literal_text")
                              and left["literal_text"].casefold() != right["literal_text"].casefold())
        if (same_claim and opposed) or (shared_box and different_text and left["status"] == right["status"] == "observed"):
            return True
    return False


def verification_reasons(facts, item):
    identity = item["view"]["identity"]
    needed = []
    if not facts:
        needed.append("missing_observation")
    if any(f["status"] == "indeterminate" for f in facts):
        needed.append("indeterminate")
    if any(f["kind"] == "visible_text" and f.get("box") and
           (f["box"][2]-f["box"][0] < .16 or f["box"][3]-f["box"][1] < .05) for f in facts):
        needed.append("small_text")
    if contradictory(facts):
        needed.append("contradictory_claims")
    if any(f["kind"] in {"motion", "transition"} and f.get("interval_ms") and
           f["interval_ms"][1] - f["interval_ms"][0] < 1000 for f in facts):
        needed.append("rapid_transition")
    if item["view"]["requires_continuous_review"] or any(
        f.get("interval_ms") and f["interval_ms"][1] - f["interval_ms"][0] > 1200
        for f in facts if f["kind"] in {"visible_text", "motion", "transition"}
    ):
        needed.append("uncertain_temporal_boundary")
    if item["view"]["requires_audio_review"]:
        needed.append("independent_audio_needed")
    if item["binding_count"]:
        needed.append("decision_sensitive_unverified")
    windows = adaptive_windows({"facts": facts}, identity["observed_intervals_ms"]) if identity["modality"] == "video" else []
    return {"reasons": needed, "candidate_windows_ms": windows,
            "temporal_claims_are_approximate": bool(windows),
            "continuous_visibility_requires_dense_review": item["view"]["requires_continuous_review"],
            "review_required": bool(item["binding_count"] or "contradictory_claims" in needed)}


def still_crops(item, facts, out):
    image = item["image"]
    if not image:
        return []
    source = INVENTORY / image["path"]
    if digest(source) != image["sha256"]:
        raise ValueError("Parent still failed verification")
    rows = []
    text = [f for f in facts if f["kind"] == "visible_text" and f.get("box") and valid_box(f["box"])]
    # Independently OCR the smallest native-visible regions. Preserve the exact parent render.
    ordered = sorted(text, key=lambda f: (f["box"][2]-f["box"][0]) * (f["box"][3]-f["box"][1]))
    for i, fact in enumerate(ordered[:2]):
        l, t, r, b = fact["box"]
        with Image.open(source) as im:
            width, height = im.size
            bounds = (max(0, floor((l-.035)*width)), max(0, floor((t-.035)*height)),
                      min(width, ceil((r+.035)*width)), min(height, ceil((b+.035)*height)))
            target = out / f"{item['id']}-{i}.png"
            im.crop(bounds).save(target)
        rows.append({"parent_render_sha256": image["sha256"], "pixels": bounds,
                     "crop_sha256": digest(target), "ocr": read_ocr(target)})
    return rows


def run():
    original = OUT / "initial"
    correction = OUT / "refined"
    sample = json.loads((OUT / "selection.json").read_bytes())["views"]
    before = {r["id"]: r for r in json.loads((original / "predictions.json").read_bytes())["views"]}
    after = {r["id"]: r for r in json.loads((correction / "predictions.json").read_bytes())["views"]}
    output = correction / "spatial_crops"
    output.mkdir(exist_ok=True)
    decisions = {}
    for item in sample:
        label, view = item["id"], item["view_sha256"]
        root, row = (correction, after[label]) if after[label].get("record_key") else (original, before[label])
        facts = ObservationCache(root / "observations").read(view, row["record_key"], view=item["view"]["identity"])["facts"] \
            if row.get("record_key") else []
        plan = verification_reasons(facts, item)
        plan["spatial_ocr"] = still_crops(item, facts, output)
        decisions[label] = plan
    freeze(correction / "verification_policy.json", decisions)


if __name__ == "__main__":
    run()
