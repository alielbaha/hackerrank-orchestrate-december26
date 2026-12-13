"""Prepare and optionally run the fixed Phase 4B.2 review set."""

import argparse
from decimal import Decimal
import json
from pathlib import Path
from time import perf_counter

from evidence import DATASET
from gemini_observer import (MODEL, PILOT_LIMIT, GeminiObserver, GoogleTransport, InvalidObservation, MediaInput,
                             ObserverError, PilotLedger, ProviderError, Rates)
from main import read_requests
from historical import solve
from observation_cache import ObservationCache, digest, key, write_json
from prepare_media import ffmpeg_run, video_timeline


ROOT = Path(__file__).resolve().parent.parent
EVIDENCE = ROOT / "development/phase4b1/evidence"
OUTPUT = ROOT / "development/phase4b2"
SELECTION = {
    "1b936c567dd0": ("Trace-dimension wording and the visible spend dashboard labels.", ()),
    "d7e89a59905b": ("Ownership wording versus what the chart actually groups by.", ()),
    "772a9dc0e0ba": ("Visible storefront text and whether an address survives within this exact crop.", ()),
    "c88c9984b35c": ("Visible storefront and literal street or location lines in the full artwork.", ()),
    "5c9738a29fab": ("Order-ahead copy and the on-screen pickup-time control and changing options.", (96, 151, 213)),
    "0e5e8398c27c": ("Sign on the booth and any message board held by a presenter.", (76,)),
    "529f432c0e21": ("Animation, printed message and any physical presenter or sign visible in the clip.", (126,)),
    "4b8e4cee833b": ("Setup dialog and readable trigger labels in this specific interval.", (134,)),
    "38c1127c5ec3": ("Any visible generated output and section headings in this specific interval.", (322,)),
    "3adbdf3112b3": ("Opening presenter framing, laptop, clothing and audible speech if intelligible.", (36,)),
}
CASES = ("case_75", "case_103", "case_236", "case_246", "case_268", "case_379", "case_614", "case_627",
         "case_638", "case_639")


def source_path(root, relative, expected):
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file() or digest(path) != expected:
        raise ValueError("Prepared evidence is missing or differs from its recorded hash")
    return path


def prepare(inventory_dir, output, ffmpeg, encoder="h264_mf"):
    inventory = json.loads((inventory_dir / "inventory.json").read_bytes())
    views = inventory["views"]
    inputs = {}
    for prefix, (focus, ordinals) in SELECTION.items():
        view_key, = (value for value in views if value.startswith(prefix))
        view = views[view_key]
        identity = view["identity"]
        reference = view["reference"]
        if key(identity) != view_key or identity["asset_sha256"] != reference["sha256"] or "funding" not in view["priority"]:
            raise ValueError("Pilot view identity or priority differs from the audited inventory")
        original = source_path(DATASET, reference["path"], reference["sha256"])
        if identity["modality"] == "image":
            still = view["image"]
            media = [MediaInput(source_path(inventory_dir, still["path"], still["sha256"]),
                                still["sha256"], "prepared_still")]
        else:
            if not identity["observed_intervals_ms"] or reference["first_video_pts"] != 0:
                raise ValueError("Native pilot requires a zero-origin video with reported historical intervals")
            timeline = video_timeline(ffmpeg, original)
            if float(timeline.duration) != reference["duration_ms"] or timeline.frames[0].pts != 0:
                raise ValueError("Original decoded timeline differs from the audited inventory")
            media = []
            for start, reported_end in identity["observed_intervals_ms"]:
                stop = min(reported_end, int(timeline.duration))
                if stop <= start:
                    raise ValueError("Reported video interval has no decoded picture")
                path = output / "clips" / f"{view_key}-{start}-{stop}.mp4"
                path.parent.mkdir(parents=True, exist_ok=True)
                # Re-encode with accurate seeking so the API receives only the stated source window.
                ffmpeg_run(ffmpeg, ["-loglevel", "error", "-y", "-ss", f"{start / 1000:.3f}", "-i", str(original),
                                    "-t", f"{(stop - start) / 1000:.3f}", "-map", "0:v:0", "-map", "0:a:0?",
                                    "-map_metadata", "-1", "-c:v", encoder, "-b:v", "3M", "-pix_fmt", "yuv420p",
                                    "-threads", "1", "-c:a", "aac", "-movflags", "+faststart", str(path)])
                clip = video_timeline(ffmpeg, path)
                max_frame_ms = 1000 * max(frame.duration for frame in timeline.frames) * timeline.time_base
                if abs(clip.duration - (stop - start)) > max_frame_ms or (
                    bool(timeline.audio_stream_count) != bool(clip.audio_stream_count)
                ):
                    raise ValueError("Native clip duration or audio differs from the prepared source interval")
                media.append(MediaInput(path, digest(path), "native_clip", interval_ms=(start, stop)))
            frames = {frame["ordinal"]: frame for frame in view["frames"]}
            for ordinal in ordinals:
                frame = frames[ordinal]
                media.append(MediaInput(source_path(inventory_dir, frame["path"], frame["sha256"]),
                                        frame["sha256"], "frame", point=frame["point"]))
        inputs[view_key] = (view, media, focus)
    return inputs


def decisions(dataset=DATASET):
    def summarize(plan, trace):
        return {"state": next(event["state"] for event in trace if event["step"] == "obligations"),
                "allocations": plan["allocations_json"], "unallocated_usd": plan["unallocated_budget_usd"],
                "authorization": [{field: event[field] for field in
                                   ("ad_id", "scope_id", "status", "detail", "source_ids")}
                                  for event in trace if event["step"] == "placement_authorization"]}

    return {request["case_id"]: {
        "baseline": summarize(*solve(request, dataset, reviewed_media=False)),
        "reviewed": summarize(*solve(request, dataset)),
    } for request in read_requests(dataset / "marketing_requests.csv", CASES)}


def pilot(args):
    prepared = prepare(args.evidence, args.output, args.ffmpeg, args.encoder)
    smoke_view = next(iter(prepared))
    write_json(args.output / "selection.json", {view_key: {"original": view["reference"],
               "reported_intervals_ms": view["identity"]["observed_intervals_ms"],
               "crop_pixels": view["identity"]["crop_pixels"], "inputs": [item.provenance() for item in inputs],
               "focus": focus} for view_key, (view, inputs, focus) in prepared.items()})
    write_json(args.output / "decisions.json", decisions())
    ledger = PilotLedger(args.output / "gemini-pilot.sqlite", args.ceiling)
    results, model_metadata, stop = {}, None, None
    model_lookup_latency_ms = None
    try:
        if args.live:
            rates = Rates(*args.rates) if args.rates else None
            if args.model != MODEL and rates is None:
                raise ObserverError("Provide audited alternate-model prices before network access")
            with GoogleTransport(args.model) as transport:
                lookup_started = perf_counter()
                try:
                    model_metadata = transport.verify_model()
                finally:
                    model_lookup_latency_ms = round(1000 * (perf_counter() - lookup_started))
                smoke_observer = GeminiObserver(ledger, transport, model=args.model, rates=rates, max_attempts=1)
                observer = GeminiObserver(ledger, transport, model=args.model, rates=rates)
                cache = ObservationCache(args.output / "observations")
                for view_key, (view, inputs, focus) in prepared.items():
                    current = smoke_observer if view_key == smoke_view else observer
                    try:
                        record, cached = current.observe(view["identity"], inputs, focus)
                    except ObserverError as exc:
                        results[view_key] = {"error": str(exc)}
                        if view_key == smoke_view:
                            raise
                        if not (isinstance(exc, ProviderError) and exc.retryable or isinstance(exc, InvalidObservation)):
                            raise
                    else:
                        record_key = cache.write(record, view=view["identity"])
                        results[view_key] = {"record_key": record_key, "cache_status": "hit" if cached else "miss"}
                        if args.smoke_only:
                            break
    except ObserverError as exc:
        stop = str(exc)
    attempts = ledger.report()
    counted = {name: [attempt["tokens"][name] for attempt in attempts
                      if attempt.get("tokens", {}).get(name) is not None]
               for name in ("input", "output", "thinking", "cached_input", "total")}
    estimated_costs = [attempt["estimated_cost_usd"] for attempt in attempts
                       if attempt.get("estimated_cost_usd") is not None]
    report = {"provider_model_lookup": model_metadata, "requested_live": args.live, "stop": stop, "results": results,
              "smoke_only": args.smoke_only,
              "model_lookup_latency_ms": model_lookup_latency_ms,
              "smoke_view_sha256": smoke_view if args.live else None,
              "smoke_passed": "record_key" in results.get(smoke_view, {}) if args.live else None,
              "ceiling_usd": str(args.ceiling), "observed_attempts": len(attempts), "attempts": attempts,
              "retry_attempts": sum(a["retry"] > 0 for a in attempts),
              "cache_hits_this_run": sum(row.get("cache_status") == "hit" for row in results.values()),
              "reported_tokens": {name: {"sum": sum(values), "attempts_reporting": len(values)}
                                  for name, values in counted.items()},
              "estimated_cost_usd": round(sum(estimated_costs), 9),
              "attempts_with_estimated_cost": len(estimated_costs),
              "conservative_ledger_charge_usd": round(sum(a["ledger_charge_usd"] for a in attempts), 9)}
    write_json(args.output / "pilot_usage.json", report)
    print(json.dumps({"planned_views": len(prepared), "provider_attempts": len(attempts),
                      "validated_views": sum("record_key" in value for value in results.values()), "stop": stop}))
    return 1 if stop or (args.live and any("error" in value for value in results.values())) else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=Path, default=EVIDENCE)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--ffmpeg", required=True, type=Path)
    parser.add_argument("--encoder", choices=("h264_mf", "libx264"), default="h264_mf")
    parser.add_argument("--live", action="store_true", help="Allow live Gemini inference with project .env support")
    parser.add_argument("--smoke-only", action="store_true", help="Stop after the single live Ramp smoke view")
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--rates", nargs=3, type=Decimal, metavar=("INPUT", "OUTPUT", "CACHED"))
    parser.add_argument("--ceiling", type=Decimal, default=PILOT_LIMIT)
    args = parser.parse_args()
    if args.smoke_only and not args.live:
        parser.error("--smoke-only requires --live")
    output = args.output.resolve()
    for protected in (DATASET.resolve(), args.evidence.resolve()):
        if output.is_relative_to(protected) or protected.is_relative_to(output):
            parser.error("Choose an output directory separate from the dataset and Phase 4B.1 evidence")
    return pilot(args)


if __name__ == "__main__":
    raise SystemExit(main())
