"""Run production solve on the previously authorized sample, with no reference reads."""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from main import read_requests, solve
from observation_cache import digest, write_json
from production.provider import live_provider


ROOT = Path(__file__).resolve().parents[2]
DATASET = ROOT / "dataset"
STUDY = ROOT / "development/phase4b4"
REPLAY = ROOT / "development/phase4b5/autonomous_replay"


def install_read_boundary(roots, files):
    roots = tuple(path.resolve() for path in roots)
    files = {path.resolve() for path in files}

    def audit(event, args):
        if event not in {"open", "os.listdir", "os.scandir", "sqlite3.connect"} or not args:
            return
        source = args[0]
        if isinstance(source, int) or source == os.devnull or event == "sqlite3.connect" and source == ":memory:":
            return
        path = Path(os.fsdecode(source or ".")).resolve()
        if path not in files and not any(path.is_relative_to(root) for root in roots):
            raise PermissionError("The sample worker attempted to read outside its allowlist")

    sys.addaudithook(audit)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ffmpeg", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=16)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--first", type=int, help="Limit to a smoke subset of already approved cases")
    args = parser.parse_args()
    out = args.out.resolve()
    if not out.is_relative_to(ROOT / "development/phase4b6"):
        raise ValueError("Sample runs must stay in development/phase4b6")
    out.mkdir(exist_ok=False, parents=True)
    assets = json.loads((STUDY / "selection.json").read_bytes())
    if (digest(STUDY / "selection.json") != json.loads((STUDY / "selection_freeze.json").read_bytes())["sha256"]
            or len(assets["views"]) != 22 or assets["reserve_views"] != 35):
        raise ValueError("The existing sample has changed")
    inputs = REPLAY / "input.json"
    if digest(inputs) != json.loads((REPLAY / "freeze.json").read_bytes())["source_sha256"]:
        raise ValueError("The existing sample bindings have changed")
    selection = json.loads(inputs.read_bytes())
    allowed = {(p["case_id"], p["scope_id"], p["ad_id"]) for p in selection["candidates"]}
    allowed_views = {(view["view"]["reference"]["path"],
                      tuple(map(tuple, view["view"]["identity"]["observed_intervals_ms"] or ())))
                     for view in assets["views"] if view["view"]["identity"]["crop_pixels"] is None}
    allowed_ids = sorted({case for case, _, _ in allowed})[:args.first]
    requests = read_requests(DATASET / "marketing_requests.csv", allowed_ids)
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        api_key = next(line.split("=", 1)[1].strip().strip("\"'") for line in
                       (ROOT / ".env").read_text(encoding="utf-8").splitlines() if line.startswith("GEMINI_API_KEY="))
    provider = live_provider(api_key=api_key, ffmpeg=args.ffmpeg.resolve(), batch=True,
                             profile="gemini",
                             allow_media=lambda path, windows, crop: (path, windows) in allowed_views and
                             crop in (None, 1), allow_placement=lambda *key: key in allowed)
    sandbox = out / "temporary"
    sandbox.mkdir()
    tempfile.tempdir = str(sandbox)
    permitted = [DATASET / path for path, _ in allowed_views]
    permitted.extend(DATASET.glob("*.sqlite"))
    permitted.append(ROOT / "code/frame_ocr.ps1")
    roots = {out, DATASET / "campaign_briefs", Path(sys.base_prefix), Path(sys.prefix), args.ffmpeg.resolve().parent,
             Path(os.getenv("SystemRoot", "/usr"))}
    install_read_boundary(roots, permitted)
    for forbidden in (STUDY / "adjudicated_reference.json", REPLAY / "packets.json", ROOT / "code/docs/holdout.json",
                      DATASET / "sample_output.csv"):
        try:
            forbidden.open("rb").close()
        except PermissionError:
            continue
        raise RuntimeError("Reference read boundary failed")
    receipts = {}
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        jobs = {pool.submit(solve, row, DATASET, evidence_provider=provider): row["case_id"] for row in requests}
        for job in as_completed(jobs):
            case_id = jobs[job]
            plan, trace = job.result()
            # Trace items contain Fraction fields from the numerical audit.
            from main import compact_json
            file = out / f"{case_id}.json"
            write_json(file, json.loads(compact_json({"plan": plan, "trace": trace})))
            receipts[file.name] = digest(file)
            print(case_id, len(plan["allocations_json"]), flush=True)
    write_json(out / "freeze.json", {"cases": receipts, "reference_read_probes": "denied",
                                    "candidate_count": sum(case in allowed_ids for case, _, _ in allowed)})


if __name__ == "__main__":
    main()
