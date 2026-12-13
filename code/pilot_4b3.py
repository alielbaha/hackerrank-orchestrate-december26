"""Bounded, blind comparison of native video, original frames, and isolated audio."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
import json
from math import ceil, floor
from pathlib import Path
from statistics import mean

from evidence import DATASET
from gemini_observer import MODEL, GeminiObserver, GoogleTransport, MediaInput, ObserverError, PilotLedger, VideoProfile
from native_video import BoundedVideo, audio_only, frames_near, prepare_bounded_video, read_ocr
from observation_cache import ObservationCache, key, position, write_json
from pilot_4b2 import EVIDENCE, OUTPUT as PRIOR_OUTPUT, ROOT, SELECTION, source_path
from prepare_media import target_frames, video_timeline, write_frames


OUTPUT = ROOT / "development/phase4b3"
HIGH = "MEDIA_RESOLUTION_HIGH"
BASELINE = VideoProfile()
DEFAULT_FOCUS = ("Record visible scene changes, legible overlays, UI control values and state changes, and audible "
                 "words and sound events. Prioritize the key interaction or scene distinction and its temporal evidence.")
AUDIO_FOCUS = ("Use only the soundtrack. Quote intelligible dialogue, identify language, narration, claimed or "
               "requested actions, and report relevant nonspeech events. Mark unclear words or speech honestly.")
MATRIX_VIEW = "4b8e4cee833b"
MATRIX = {"8-default": VideoProfile(8), "12-default": VideoProfile(12), "24-default": VideoProfile(24),
          "4-high": VideoProfile(4, HIGH), "12-high": VideoProfile(12, HIGH), "24-high": VideoProfile(24, HIGH)}


def load_views(evidence, ffmpeg, only=()):
    inventory = json.loads((evidence / "inventory.json").read_bytes())["views"]
    views = {}
    for view_key, view in inventory.items():
        identity, reference = view["identity"], view["reference"]
        if view_key[:12] not in SELECTION or identity["modality"] != "video" or (only and view_key[:12] not in only):
            continue
        if key(identity) != view_key or identity["asset_sha256"] != reference["sha256"] or "funding" not in view["priority"]:
            raise ValueError("Video identity does not match authorized inventory")
        if not identity["observed_intervals_ms"]:
            raise ValueError("Native inference requires cutoff-visible served intervals")
        source = source_path(DATASET, reference["path"], reference["sha256"])
        timeline = video_timeline(ffmpeg, source)
        if timeline.frames[0].pts != reference["first_video_pts"] or float(timeline.duration) != reference["duration_ms"]:
            raise ValueError("Source presentation map differs from the audited inventory")
        views[view_key[:12]] = (view, source, timeline)
    if only and set(views) != set(only):
        raise ValueError("Select only eligible videos in the fixed pilot")
    return views


def native_clips(ffmpeg, item, output):
    view, source, timeline = item
    return [prepare_bounded_video(ffmpeg, source, timeline, tuple(bounds), output / f"served-{i}.mp4")
            for i, bounds in enumerate(view["identity"]["observed_intervals_ms"])]


def run_tasks(tasks, output, ledger, workers):
    cache = ObservationCache(output / "observations")

    def run(task):
        view_key, name, profile, view, media, focus = task
        try:
            with GoogleTransport(MODEL, profile) as transport:
                record, hit = GeminiObserver(ledger, transport, max_attempts=1).observe(view["identity"], media, focus)
            result = {"record_key": cache.write(record, view=view["identity"]), "cache_hit": hit,
                      "fact_count": len(record["facts"])}
        except ObserverError as exc:
            result = {"error": str(exc)}
        print(json.dumps({"view": view_key, "experiment": name, **result}), flush=True)
        return view_key, name, result

    records = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for view_key, name, result in pool.map(run, tasks):
            records.setdefault(view_key, {})[name] = result
    return records


def frame_review(ffmpeg, item, output):
    view, source, timeline = item
    chosen, _ = target_frames(timeline, view["identity"]["observed_intervals_ms"])
    entries = write_frames(ffmpeg, source, timeline, chosen, output)
    reviewed = []
    for frame in entries.values():
        reviewed.append({**frame, "path": str(frame["path"].relative_to(output.parent)),
                         "ocr": read_ocr(frame["path"])})
    return reviewed


def candidate_windows(record, authorized, padding=200):
    """Use only native candidate timestamps. Never use the adjudication reference to select windows."""
    candidates = []
    for fact in record["facts"]:
        if fact["status"] != "observed" or "interval_ms" not in fact:
            continue
        kind = fact["kind"]
        state = kind == "visible_text" and any(word in (fact.get("value") or "").casefold()
                                               for word in ("menu", "dialog", "dropdown", "control", "option"))
        if kind in {"motion", "transition", "visible_text"}:
            start, end = fact["interval_ms"]
            priority = 0 if kind in {"motion", "transition"} else 1 if state else 2
            candidates.append((priority, end - start, start, end))
    for priority, _, start, end in sorted(candidates):
        for lo, hi in authorized:
            if lo <= start < end <= hi:
                center = end if priority == 1 else (start + end) / 2
                return (max(lo, floor(center - padding)), min(hi, ceil(center + padding)))
    return None


def profile_matrix(args):
    views = load_views(args.evidence, args.ffmpeg, args.views)
    payloads, tasks = {}, []
    for prefix, item in views.items():
        clips = native_clips(args.ffmpeg, item, args.output / prefix / "clips")
        payloads[prefix] = [clip.evidence() for clip in clips]
        media = [clip.media for clip in clips]
        tasks.append((prefix, "4-default", BASELINE, item[0], media, DEFAULT_FOCUS))
        if prefix == MATRIX_VIEW:
            tasks.extend((prefix, label, profile, item[0], media, DEFAULT_FOCUS) for label, profile in MATRIX.items())
        if prefix in {"5c9738a29fab", "3adbdf3112b3"}:
            audio, status = audio_only(args.ffmpeg, clips[0], args.output / prefix / "clips/soundtrack.wav")
            write_json(args.output / prefix / "soundtrack.json", {"signal": status,
                       "input": audio.provenance() if audio else None})
            if audio and status == "nonzero_signal":
                tasks.append((prefix, "audio-only", BASELINE, item[0], [audio], AUDIO_FOCUS))
    write_json(args.output / "bounded_inputs.json", payloads)
    return views, tasks


def targeted(args):
    previous = json.loads((args.output / "matrix.json").read_bytes())
    recovered = args.output / "recover.json"
    if recovered.exists():
        for prefix, labels in json.loads(recovered.read_bytes()).items():
            previous[prefix].update({label: result for label, result in labels.items() if "record_key" in result})
    prefixes = args.views or tuple(prefix for prefix in (MATRIX_VIEW, "5c9738a29fab") if prefix in previous)
    if not prefixes:
        return {}
    views = load_views(args.evidence, args.ffmpeg, prefixes)
    cache = ObservationCache(args.output / "observations")
    receipt = args.output / "targeted_frames.json"
    work, checks = [], json.loads(receipt.read_bytes()) if receipt.exists() else {}
    for prefix, item in views.items():
        view, source, timeline = item
        identity = view["identity"]
        profile = "24-default" if prefix == MATRIX_VIEW else "4-default"
        result = previous[prefix][profile]
        if "record_key" not in result:
            checks[prefix] = {"status": "native_candidate_unavailable"}
            continue
        native = cache.read(key(identity), result["record_key"], view=identity)
        window = candidate_windows(native, identity["observed_intervals_ms"])
        if not window:
            checks[prefix] = {"status": "no_candidate_interval"}
            continue
        lo, hi = window
        output = args.output / prefix
        selected = frames_near(args.ffmpeg, source, timeline, window, [(lo + hi) / 2], (hi - lo) / 2,
                               output / "target_frames")
        entries = list(selected.values())
        for index, frame in enumerate(entries):
            frame["path"] = str(frame["path"].relative_to(output))
            if index in {0, len(entries) // 2, len(entries) - 1}:
                frame["ocr"] = read_ocr(output / frame["path"])
        clip = prepare_bounded_video(args.ffmpeg, source, timeline, window, output / "clips/target.mp4")
        checks[prefix] = {"status": "checked", "candidate_profile": profile, "bounds_ms": window,
                          "frames": entries, "clip": clip.evidence()}
        work.append((prefix, "24-high-target", VideoProfile(24, HIGH), view, [clip.media], DEFAULT_FOCUS))
    write_json(receipt, checks)
    return work


def recover_matrix(args):
    """One repeat of failed matrix cells using the exact existing media bytes and settings."""
    report = json.loads((args.output / "matrix.json").read_bytes())
    bounds = json.loads((args.output / "bounded_inputs.json").read_bytes())
    views = load_views(args.evidence, args.ffmpeg, tuple(report))
    tasks = []
    for prefix, labels in report.items():
        view = views[prefix][0]
        media = [MediaInput(args.output / prefix / "clips" / f"served-{i}.mp4", **entry["media"])
                 for i, entry in enumerate(bounds[prefix])]
        for label, result in labels.items():
            if "error" in result and label != "audio-only":
                tasks.append((prefix, label, MATRIX.get(label, BASELINE), view, media, DEFAULT_FOCUS))
    return tasks


def qualify(args):
    """Validate the explicitly audio-trimmed payloads without replacing the earlier matrix inputs."""
    views = load_views(args.evidence, args.ffmpeg, args.views)
    inputs, tasks = {}, []
    for prefix, item in views.items():
        clips = native_clips(args.ffmpeg, item, args.output / prefix / "qualified_clips")
        inputs[prefix] = [clip.evidence() for clip in clips]
        profile = VideoProfile(8) if prefix == MATRIX_VIEW else BASELINE
        tasks.append((prefix, "audio-trim-qualified", profile, item[0], [clip.media for clip in clips], DEFAULT_FOCUS))
    write_json(args.output / "qualified_inputs.json", inputs)
    return tasks


def soundtrack_checks(args):
    inputs = json.loads((args.output / "qualified_inputs.json").read_bytes())
    views = load_views(args.evidence, args.ffmpeg, args.views or tuple(inputs))
    details, tasks = {}, []
    for prefix, item in views.items():
        rows = []
        for i, receipt in enumerate(inputs[prefix]):
            relative = Path(prefix) / "qualified_clips" / f"served-{i}.mp4"
            clip = source_path(args.output, relative, receipt["media"]["sha256"])
            video = BoundedVideo(MediaInput(clip, **receipt["media"]), tuple(receipt["authorized_bounds_ms"]),
                                 tuple(receipt["source_frame_pts"]), Fraction(receipt["duration_ms_exact"]),
                                 receipt["audio_status"], *receipt["dimensions"])
            audio, status = audio_only(args.ffmpeg, video, clip.with_name(f"audio-{i}.wav"))
            rows.append({"decoded_audio_status": status, "input": audio.provenance() if audio else None})
            if prefix == "0e5e8398c27c" and status == "nonzero_signal":
                tasks.append((prefix, "audio-only-claim", BASELINE, item[0], [audio], AUDIO_FOCUS))
        details[prefix] = rows
    write_json(args.output / "qualified_soundtracks.json", details)
    return tasks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=Path, default=EVIDENCE)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--ffmpeg", required=True, type=Path)
    parser.add_argument("--views", nargs="*", default=())
    parser.add_argument("--workers", type=int, choices=(1, 2, 3), default=3)
    parser.add_argument("--stage", choices=("matrix", "frame-only", "targeted", "recover", "qualify", "soundtrack"),
                        default="matrix")
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    args.output = args.output.resolve()
    if any(args.output.is_relative_to(path.resolve()) or path.resolve().is_relative_to(args.output)
           for path in (DATASET, args.evidence, PRIOR_OUTPUT)):
        parser.error("Use an output directory separate from the source, authorized inventory and prior pilot")
    if args.stage == "frame-only":
        views = load_views(args.evidence, args.ffmpeg, args.views)
        for prefix, item in views.items():
            write_json(args.output / prefix / "frame_only.json",
                       frame_review(args.ffmpeg, item, args.output / prefix / "frame_only"))
        return 0
    if args.stage == "recover" and (args.output / "recover.json").exists():
        parser.error("The controlled recovery has already run for this matrix")
    stages = {"targeted": targeted, "recover": recover_matrix, "qualify": qualify, "soundtrack": soundtrack_checks,
              "matrix": lambda a: profile_matrix(a)[1]}
    tasks = stages[args.stage](args)
    if args.live and tasks:
        ledger = PilotLedger(PRIOR_OUTPUT / "gemini-pilot.sqlite")
        with GoogleTransport(MODEL, BASELINE) as transport:
            model = transport.verify_model()
        result = run_tasks(tasks, args.output, ledger, args.workers)
        report = args.output / f"{args.stage}.json"
        if args.stage == "targeted" and report.exists():
            result = {**json.loads(report.read_bytes()), **result}
        write_json(report, result)
        attempts = [a for a in ledger.report() if a.get("video_profile")]
        latencies = [a["latency_ms"] for a in attempts if "latency_ms" in a]
        write_json(args.output / "usage.json", {"model": model, "attempts": attempts,
                   "mean_latency_ms": mean(latencies) if latencies else None,
                   "cumulative_ledger_charge_usd": round(sum(a["ledger_charge_usd"] for a in ledger.report()), 9)})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
