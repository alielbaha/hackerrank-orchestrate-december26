"""Run a Phase 4B.7 benchmark arm on the sealed 22-view development partition."""

from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor, as_completed
from functools import cache
import json
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from main import compact_json, read_requests, solve
from observation_cache import digest, write_json
from production.provider import live_provider
from production.luna import credential
from production.media import media_path
from tools.phase4b6_sample import DATASET, REPLAY, ROOT, STUDY, install_read_boundary


def read(path):
    return json.loads(path.read_bytes())


@cache
def source_digest(path):
    return digest(path)


class FrozenReads:
    """Expose only machine claims and their media manifests from sealed production artifacts."""

    def __init__(self, directory, allowed_views):
        self.allowed_views = allowed_views
        seal = read(directory / "freeze.json")
        if seal["reference_read_probes"] != "denied":
            raise ValueError("Frozen observations need reference isolation")
        self.by_case = {}
        for name, expected in seal["cases"].items():
            path = directory / name
            if digest(path) != expected:
                raise ValueError("Frozen observation trace changed")
            trace = read(path)["trace"]
            self.by_case[path.stem] = [event for event in trace if event["step"] == "creative_observations"]

    def __call__(self, dataset, case_id, item, windows):
        paths = set((item.ad["media_path"] or "").splitlines())
        witnesses, claims = {}, []
        for index, event in enumerate(self.by_case[case_id]):
            if (event["scope_id"], event["ad_id"]) != item.key:
                continue
            accepted = {}
            for tag, witness in event["evidence"].items():
                source = witness["source"]
                kind = witness["role"]
                observed = windows if kind != "image" else ()
                if source not in paths or (source, observed) not in self.allowed_views:
                    continue
                if source_digest(media_path(dataset, source)) != witness["source_sha256"]:
                    raise ValueError("Frozen observation is attached to a different creative")
                point, interval = witness.get("original_ms"), witness.get("interval")
                if point is not None and not any(lo <= point < hi for lo, hi in windows):
                    continue
                if interval and not any(lo <= interval[0] < interval[1] <= hi for lo, hi in windows):
                    continue
                accepted[tag] = f"frozen{index}_{tag}"
                witnesses[accepted[tag]] = {**witness, "id": accepted[tag]}
            for row in event["observations"]:
                refs = [accepted[tag] for tag in row["witnesses"] if tag in accepted]
                if refs:
                    claims.append({"detail": row["detail"], "quote": row["quote"], "witnesses": refs,
                                   "points_ms": row["points_ms"]})
        for tag, witness in witnesses.items():
            if witness.get("ocr"):
                claims.append({"detail": "Local OCR", "quote": witness["ocr"], "witnesses": [tag],
                               "original_ms": witness.get("original_ms")})
        return witnesses, claims


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("arm", choices=("B", "C", "D"))
    parser.add_argument("output", type=Path)
    parser.add_argument("--ffmpeg", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=12)
    args = parser.parse_args()
    out = args.output.resolve()
    if not out.is_relative_to(ROOT / "development/phase4b7"):
        raise ValueError("Benchmarks must stay in development/phase4b7")
    if digest(STUDY / "selection.json") != read(STUDY / "selection_freeze.json")["sha256"]:
        raise ValueError("The frozen media sample has changed")
    selection = read(STUDY / "selection.json")
    if selection["reserve_views"] != 35 or len(selection["views"]) != 22:
        raise ValueError("Unexpected sample partition")
    inputs = REPLAY / "input.json"
    if digest(inputs) != read(REPLAY / "freeze.json")["source_sha256"]:
        raise ValueError("The existing sample bindings have changed")
    allowed = {(p["case_id"], p["scope_id"], p["ad_id"]) for p in read(inputs)["candidates"]}
    views = {(entry["view"]["reference"]["path"],
              tuple(map(tuple, entry["view"]["identity"]["observed_intervals_ms"] or ())))
             for entry in selection["views"] if entry["view"]["identity"]["crop_pixels"] is None}
    requests = read_requests(DATASET / "marketing_requests.csv", sorted({case for case, _, _ in allowed}))
    frozen_dir = ROOT / "development/phase4b6/production-candidate"
    replay = FrozenReads(frozen_dir, views) if args.arm in {"B", "C"} else None
    out.mkdir(exist_ok=False, parents=True)
    (out / "temporary").mkdir()
    tempfile.tempdir = str(out / "temporary")
    provider = live_provider(api_key=credential("GEMINI_API_KEY", ROOT),
                             openai_key=credential("OPENAI_API_KEY", ROOT), root=ROOT,
                             ffmpeg=args.ffmpeg.resolve(), batch=True, replay=replay, replay_frames=args.arm == "C",
                             allow_media=lambda path, windows, crop: (path, windows) in views and crop in (None, 1),
                             allow_placement=lambda *key: key in allowed)
    provider.calls.transport.luna.client = provider.calls.transport.luna.connect()
    permitted = [DATASET / path for path, _ in views] + list(DATASET.glob("*.sqlite")) + [ROOT / "code/frame_ocr.ps1"]
    roots = {out, DATASET / "campaign_briefs", Path(sys.base_prefix), Path(sys.prefix),
             args.ffmpeg.resolve().parent, Path(os.getenv("SystemRoot", "/usr"))}
    install_read_boundary(roots, permitted)
    for forbidden in (STUDY / "adjudicated_reference.json", REPLAY / "packets.json",
                      frozen_dir / "scored.json", ROOT / "code/docs/holdout.json", DATASET / "sample_output.csv"):
        try:
            forbidden.open("rb").close()
        except PermissionError:
            continue
        raise RuntimeError("Reference read boundary failed")
    receipts = {}
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        jobs = {pool.submit(solve, row, DATASET, evidence_provider=provider): row["case_id"] for row in requests}
        for job in as_completed(jobs):
            case = jobs[job]
            plan, trace = job.result()
            file = out / f"{case}.json"
            write_json(file, json.loads(compact_json({"plan": plan, "trace": trace})))
            receipts[file.name] = digest(file)
            print(case, len(plan["allocations_json"]), flush=True)
    write_json(out / "freeze.json", {"cases": receipts, "reference_read_probes": "denied",
                                    "candidate_count": len(allowed), "arm": args.arm,
                                    "evidence": "frozen Gemini" if replay else "cold live", "effort": "high"})


if __name__ == "__main__":
    main()
