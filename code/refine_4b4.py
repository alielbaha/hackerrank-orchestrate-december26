"""Replay targeted reliability corrections without any reference data."""

from argparse import ArgumentParser
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
import logging
from math import ceil, floor
from pathlib import Path
import sys

from blind_4b4 import (DEFAULT_FFMPEG, FROZEN, SDK, BlindLedger, TokenOnlyRates, assert_frozen,
                       install_read_boundary)
from select_4b4 import INVENTORY, OUT, ROOT, freeze


def adaptive_windows(record, authorized, *, interval_jitter=250):
    """Keep a small number of start/end brackets inside the documentary bounds."""
    cues = []
    for f in record.get("facts", ()):
        if "interval_ms" not in f or f["status"] != "observed":
            continue
        text = str(f.get("value", "")).casefold()
        transition = f["kind"] in {"motion", "transition"}
        control = f["kind"] == "visible_text" and any(s in text for s in ("menu", "dropdown", "dialog", "control", "option"))
        if transition or control:
            start, end = f["interval_ms"]
            cues.append((not control, end-start, start, end))
    windows = []
    if cues:
        _, _, start, end = min(cues)
        for lo, hi in authorized:
            if lo <= start < end <= hi:
                windows.extend([(max(lo, floor(start - interval_jitter)), min(hi, ceil(start + interval_jitter))),
                                (max(lo, floor(end - 2*interval_jitter)), min(hi, ceil(end + interval_jitter)))])
    if not windows:
        lo, hi = authorized[0]
        center = (lo+hi)/2
        windows.append((max(lo, floor(center-interval_jitter)), min(hi, ceil(center+interval_jitter))))
    return list(dict.fromkeys(w for w in windows if w[0] < w[1]))


def refined(ffmpeg, workers):
    cfg, selected = assert_frozen()
    initial = OUT / "initial"
    baseline = json.loads((initial / "predictions.json").read_bytes())["views"]
    seal = json.loads((initial / "freeze.json").read_bytes())
    work = OUT / "refined"
    work.mkdir(exist_ok=True)
    sys.path[:0] = [str(FROZEN), str(SDK)]
    import gemini_observer as gemini
    from native_video import audio_only, frames_near, prepare_bounded_video, read_ocr
    from observation_cache import ObservationCache, digest, position
    from pilot_4b3 import AUDIO_FOCUS, DEFAULT_FOCUS, HIGH
    from prepare_media import video_timeline

    if any(digest(initial / path) != expected for path, expected in seal["files_sha256"].items()):
        raise ValueError("Blind output failed its immutability check before replay")
    gemini.PROJECT_ROOT = ROOT
    logging.disable(logging.CRITICAL)
    media_files = {}
    for item in selected["views"]:
        reference = ROOT / "dataset" / item["view"]["reference"]["path"]
        image = INVENTORY / item["image"]["path"] if item["image"] else None
        media_files[item["id"]] = reference, image
    locations = [FROZEN, SDK, initial, work, Path(sys.base_prefix), Path("C:/Windows")]
    install_read_boundary(locations, [ROOT / ".env", *[p for pairs in media_files.values() for p in pairs if p]])
    ledger = BlindLedger(work / "attempts.sqlite")
    old_cache = ObservationCache(initial / "observations")
    new_cache = ObservationCache(work / "observations")

    def request(identity, media, profile, focus):
        with gemini.GoogleTransport(cfg["model"], profile) as transport:
            observer = gemini.GeminiObserver(ledger, transport, rates=TokenOnlyRates(), max_attempts=1)
            result, _ = observer.observe(identity, media, focus)
        return new_cache.write(result, view=identity), result

    def process(bundle):
        item, before = bundle
        label = item["id"]
        directory = work / label
        directory.mkdir(exist_ok=True)
        path = directory / "record.json"
        if path.exists():
            return json.loads(path.read_bytes())
        result = {"id": label, "medium": before["medium"], "view_sha256": item["view_sha256"]}
        identity = item["view"]["identity"]
        record = (old_cache.read(item["view_sha256"], before["record_key"], view=identity)
                  if before.get("record_key") else {"facts": []})
        source, still = media_files[label]
        if digest(source) != item["asset_sha256"]:
            raise ValueError("Replay media no longer matches the frozen selection")
        if still and not before.get("record_key"):
            # Retain the strict box contract. A targeted lexical recovery does not need coordinates.
            if digest(still) != item["image"]["sha256"]:
                raise ValueError("Replay still no longer matches its source")
            copy = directory / "ocr.png"
            copy.write_bytes(still.read_bytes())
            result["ocr"] = read_ocr(copy)
            media = [gemini.MediaInput(still, item["image"]["sha256"], "prepared_still")]
            try:
                result["record_key"], record = request(identity, media, None,
                    "Describe visible elements and transcribe legible words. For this lexical pass set every box to null.")
            except gemini.ObserverError as exc:
                result["error"] = str(exc)
        if not still:
            timeline = video_timeline(ffmpeg, source)
            bounds = identity["observed_intervals_ms"]
            clips = []
            if not before.get("record_key") or item["view"]["requires_audio_review"]:
                clips = [prepare_bounded_video(ffmpeg, source, timeline, tuple(span), directory / f"clip-{i}.mp4")
                         for i, span in enumerate(bounds)]
            if not before.get("record_key") and clips:
                try:
                    result["record_key"], record = request(identity, [c.media for c in clips], gemini.VideoProfile(), DEFAULT_FOCUS)
                except gemini.ObserverError as exc:
                    result["error"] = str(exc)
            if item["view"]["requires_audio_review"] and len(clips) == 1:
                sound, result["audio_status"] = audio_only(ffmpeg, clips[0], directory / "soundtrack.wav")
                if sound and result["audio_status"] == "nonzero_signal":
                    try:
                        result["audio_record_key"], _ = request(identity, [sound], gemini.VideoProfile(), AUDIO_FOCUS)
                    except gemini.ObserverError as exc:
                        result["audio_error"] = str(exc)
            result["branches"] = []
            for i, window in enumerate(adaptive_windows(record, bounds)):
                lo, hi = window
                frames = frames_near(ffmpeg, source, timeline, window, [(lo+hi)/2], (hi-lo)/2,
                                     directory / f"frames-{i}")
                points = list(frames.values())
                branch = {"bounds_ms": window, "frames": []}
                for ix in sorted({0, len(points)//2, len(points)-1}) if points else ():
                    data = points[ix]
                    branch["frames"].append({"point": data["point"], "original_ms": str(position(data["point"])),
                                             "sha256": data["sha256"], "ocr": read_ocr(data["path"])})
                # Only originally dynamic or missing evidence gets the high-density follow-up.
                if i == 0 and (item["view"]["requires_continuous_review"] or not before.get("record_key")) and points:
                    try:
                        target = prepare_bounded_video(ffmpeg, source, timeline, window, directory / f"target-{i}.mp4")
                        branch["record_key"], _ = request(identity, [target.media], gemini.VideoProfile(24, HIGH), DEFAULT_FOCUS)
                        branch["media"] = target.evidence()
                    except (gemini.ObserverError, ValueError) as exc:
                        branch["error"] = str(exc).splitlines()[0]
                result["branches"].append(branch)
        freeze(path, result)
        print(json.dumps({"id": label, "model_recovered": "record_key" in result,
                          "errors": [k for k in ("error", "audio_error") if k in result],
                          "branches": len(result.get("branches", []))}), flush=True)
        return result

    baseline_by_id = {p["id"]: p for p in baseline}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(process, ((item, baseline_by_id[item["id"]]) for item in selected["views"])))
    attempts = ledger.report()
    freeze(work / "predictions.json", {"views": results, "attempts": attempts, "reference_inputs": 0})
    freeze(work / "freeze.json", {"views": len(results), "attempt_statuses": Counter(a["status"] for a in attempts),
                                 "files_sha256": {str(p.relative_to(work)): digest(p) for p in
                                     [work / "predictions.json", *work.glob("v*/record.json"), *work.glob("observations/*/*.json")]}})


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--ffmpeg", default=DEFAULT_FFMPEG, type=Path)
    parser.add_argument("--workers", type=int, choices=(1, 2, 3), default=2)
    args = parser.parse_args()
    refined(args.ffmpeg, args.workers)
