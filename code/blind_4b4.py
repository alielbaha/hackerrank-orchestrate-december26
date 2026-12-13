"""Run the frozen perception layer without development references or monetary tracking."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
import json
import logging
import os
from pathlib import Path
import sqlite3
import sys
from uuid import uuid4

from select_4b4 import INVENTORY, OUT, ROOT, freeze


FROZEN = OUT / "baseline/code"
SDK = ROOT / "development/phase4b2/sdk"
DEFAULT_FFMPEG = Path("C:/Users/Pro/AppData/Local/CapCut/Apps/9.5.0.4050/ffmpeg.exe")


class TokenOnlyRates:
    @staticmethod
    def nano(*_args):
        return 0


class BlindLedger:
    """Write attempt metadata and only validated cache entries in a new study database."""

    def __init__(self, path):
        self.path = path
        with closing(self.connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS attempts(id TEXT PRIMARY KEY, request TEXT, status TEXT, details TEXT);
                CREATE TABLE IF NOT EXISTS cache(request TEXT PRIMARY KEY, digest TEXT, record TEXT);
            """)

    def connect(self):
        return sqlite3.connect(self.path, timeout=30)

    def lookup(self, request):
        with closing(self.connect()) as db:
            row = db.execute("SELECT digest, record FROM cache WHERE request=?", (request,)).fetchone()
        if not row:
            return None
        digest, record = row
        if sha256(record.encode()).hexdigest() != digest:
            raise ValueError("Blind cache integrity check failed")
        return json.loads(record)

    def reserve(self, request, _amount, details):
        uid = uuid4().hex
        kept = {k: v for k, v in details.items() if k not in {"reserved_usd", "input_token_estimate_bound"}}
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM cache WHERE request=?", (request,)).fetchone():
                return None
            if db.execute("SELECT 1 FROM attempts WHERE request=? AND status='reserved'", (request,)).fetchone():
                raise ValueError("An identical blind request is already in progress")
            db.execute("INSERT INTO attempts VALUES (?,?,?,?)", (uid, request, "reserved", json.dumps(kept)))
        return uid

    def finish(self, uid, status, details, _cost, record=None):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            request, raw = db.execute("SELECT request,details FROM attempts WHERE id=? AND status='reserved'", (uid,)).fetchone()
            db.execute("UPDATE attempts SET status=?, details=? WHERE id=?",
                       (status, json.dumps({**json.loads(raw), **details}), uid))
            if status == "completed" and record is not None:
                raw = json.dumps(record, ensure_ascii=False, sort_keys=True, allow_nan=False)
                db.execute("INSERT INTO cache VALUES (?,?,?)", (request, sha256(raw.encode()).hexdigest(), raw))

    def report(self):
        with closing(self.connect()) as db:
            return [{"usage_id": uid, "request_sha256": req, "status": state, **json.loads(raw)}
                    for uid, req, state, raw in db.execute("SELECT * FROM attempts ORDER BY rowid")]


def assert_frozen():
    cfg = json.loads((OUT / "baseline_configuration.json").read_bytes())
    for name, expected in cfg["files_sha256"].items():
        if sha256((OUT / "baseline" / name).read_bytes()).hexdigest() != expected:
            raise ValueError("Frozen implementation bytes changed")
    seal = json.loads((OUT / "selection_freeze.json").read_bytes())
    raw = (OUT / "selection.json").read_bytes()
    if sha256(raw).hexdigest() != seal["sha256"]:
        raise ValueError("Frozen selection changed")
    return cfg, json.loads(raw)


def install_read_boundary(allowed_roots, allowed_files):
    roots = tuple(Path(p).resolve() for p in allowed_roots)
    files = {Path(p).resolve() for p in allowed_files}

    def audit(event, args):
        if event not in {"open", "os.listdir", "os.scandir", "sqlite3.connect"} or not args:
            return
        p = args[0]
        if isinstance(p, int):
            return
        if isinstance(p, bytes):
            p = p.decode(sys.getfilesystemencoding(), errors="surrogateescape")
        if p == os.devnull:
            return
        path = Path(p or ".").resolve()
        if path not in files and not any(path.is_relative_to(root) for root in roots):
            raise PermissionError("The blind worker attempted to read outside its allowlist")

    sys.addaudithook(audit)


def execute(stage, ffmpeg, workers):
    cfg, selection = assert_frozen()
    work = OUT / stage
    work.mkdir(parents=True, exist_ok=True)
    receipt = work / "freeze.json"
    if receipt.exists():
        raise ValueError("The initial blind observation run is already frozen")
    # Import the exact frozen modules, rather than any post-baseline implementation.
    sys.path[:0] = [str(FROZEN), str(SDK)]
    import gemini_observer as gemini
    from native_video import frames_near, prepare_bounded_video, read_ocr
    from observation_cache import ObservationCache, digest, position
    from pilot_4b3 import DEFAULT_FOCUS, HIGH, candidate_windows
    from prepare_media import video_timeline

    gemini.PROJECT_ROOT = ROOT
    logging.disable(logging.CRITICAL)
    sources = {}
    for item in selection["views"]:
        meta = item["view"]["reference"]
        path = (ROOT / "dataset" / meta["path"]).resolve()
        if not path.is_relative_to(ROOT / "dataset/media"):
            raise ValueError("Blind media must be inside the kickoff media directory")
        image = (INVENTORY / item["image"]["path"]).resolve() if item["image"] else None
        sources[item["id"]] = path, image
    allowed = [ROOT / ".env", *[p for pair in sources.values() for p in pair if p]]
    locations = [FROZEN, SDK, work, Path(sys.base_prefix), Path("C:/Windows")]
    install_read_boundary(locations, allowed)
    try:
        (ROOT / "code/docs/phase4b2_review.json").open("rb")
    except PermissionError:
        pass
    else:
        raise ValueError("The blind reference read probe was unexpectedly permitted")

    ledger = BlindLedger(work / "attempts.sqlite")
    cache = ObservationCache(work / "observations")
    with gemini.GoogleTransport(cfg["model"], gemini.VideoProfile()) as transport:
        model = transport.verify_model()

    def observe(identity, media, profile, focus):
        with gemini.GoogleTransport(cfg["model"], profile) as transport:
            observer = gemini.GeminiObserver(ledger, transport, rates=TokenOnlyRates(), max_attempts=2)
            return observer.observe(identity, media, focus)[0]

    def process(item):
        view_id = item["id"]
        directory = work / view_id
        directory.mkdir(exist_ok=True)
        summary = directory / "record.json"
        if summary.is_file():
            return json.loads(summary.read_bytes())
        source, still = sources[view_id]
        identity = item["view"]["identity"]
        result = {"id": view_id, "view_sha256": item["view_sha256"], "asset_sha256": item["asset_sha256"],
                  "medium": identity["modality"]}
        try:
            if digest(source) != item["asset_sha256"]:
                raise ValueError("Original media hash mismatch")
            if still:
                prepared = item["image"]
                if digest(still) != prepared["sha256"]:
                    raise ValueError("Prepared still hash mismatch")
                media = [gemini.MediaInput(still, prepared["sha256"], "prepared_still")]
                record = observe(identity, media, None, "Describe visible elements and transcribe legible words.")
                result["media"] = [m.provenance() for m in media]
                local = directory / "ocr.png"
                local.write_bytes(still.read_bytes())
                result["ocr"] = read_ocr(local)
            else:
                timeline = video_timeline(ffmpeg, source)
                bounds = identity["observed_intervals_ms"]
                metadata = item["view"]["reference"]
                if timeline.frames[0].pts != metadata["first_video_pts"] or float(timeline.duration) != metadata["duration_ms"]:
                    raise ValueError("Decoded source timeline mismatch")
                clips = [prepare_bounded_video(ffmpeg, source, timeline, tuple(window), directory / f"served-{i}.mp4")
                         for i, window in enumerate(bounds)]
                result["media"] = [clip.evidence() for clip in clips]
                record = observe(identity, [c.media for c in clips], gemini.VideoProfile(), DEFAULT_FOCUS)
                if window := candidate_windows(record, bounds):
                    lo, hi = window
                    result["targeted_window_ms"] = window
                    extracted = frames_near(ffmpeg, source, timeline, window, [(lo+hi)/2], (hi-lo)/2,
                                            directory / "frames")
                    selected = list(extracted.values())
                    result["frames"] = [{"sha256": f["sha256"], "point": f["point"],
                                          "original_ms": str(position(f["point"])), "path": str(f["path"].relative_to(work))}
                                         for f in selected]
                    for index in sorted({0, len(selected)//2, len(selected)-1}) if selected else ():
                        result["frames"][index]["ocr"] = read_ocr(selected[index]["path"])
                    try:
                        clip = prepare_bounded_video(ffmpeg, source, timeline, window, directory / "target.mp4")
                        enhanced = observe(identity, [clip.media], gemini.VideoProfile(24, HIGH), DEFAULT_FOCUS)
                        result["targeted_record_key"] = cache.write(enhanced, view=identity)
                        result["targeted_media"] = clip.evidence()
                    except (ValueError, gemini.ObserverError) as exc:
                        result["targeted_error"] = type(exc).__name__
            key = cache.write(record, view=identity)
            result.update(record_key=key, facts=len(record["facts"]))
        except (ValueError, OSError, gemini.ObserverError) as exc:
            result["error"] = {"category": type(exc).__name__, "reason": str(exc).splitlines()[0][:200]}
        freeze(summary, result)
        print(json.dumps({"id": view_id, "medium": result["medium"], "facts": result.get("facts"),
                          "error": result.get("error"), "targeted_error": result.get("targeted_error")}), flush=True)
        return result

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(process, selection["views"]))
    attempts = ledger.report()
    freeze(work / "predictions.json", {"model": model, "views": results, "attempts": attempts})
    files = [work / "predictions.json", *work.glob("v*/record.json"), *work.glob("observations/*/*.json")]
    freeze(receipt, {"files_sha256": {str(p.relative_to(work)): digest(p) for p in files},
                     "selection_size": len(results), "status": Counter(a["status"] for a in attempts),
                     "reference_read_probe": "denied"})
    print(json.dumps({"valid": sum("record_key" in r for r in results), "views": len(results)}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ffmpeg", type=Path, default=DEFAULT_FFMPEG)
    parser.add_argument("--workers", type=int, choices=(1, 2, 3), default=3)
    args = parser.parse_args()
    execute("initial", args.ffmpeg, args.workers)
