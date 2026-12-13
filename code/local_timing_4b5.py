"""Collect reference-free OCR witnesses at exact source timestamps."""

from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys

from blind_4b4 import DEFAULT_FFMPEG, install_read_boundary
from native_video import bounded_frames, read_ocr
from observation_cache import digest, position, write_json
from prepare_media import video_timeline, write_frames
from replay_4b5 import OUT, ROOT, STUDY


def scan(ffmpeg):
    work = OUT.parent / "local_timing"
    work.mkdir(exist_ok=True)
    sample = json.loads((OUT / "input.json").read_bytes())["views"]
    videos = [view for view in sample if view["view"]["identity"]["modality"] == "video"]
    paths = {v["id"]: ROOT / "dataset" / v["view"]["reference"]["path"] for v in videos}
    install_read_boundary([work, Path(sys.base_prefix), Path("C:/Windows"), ffmpeg.parent],
                          [*paths.values(), ROOT / "code/frame_ocr.ps1"])
    try:
        (STUDY / "adjudicated_reference.json").open("rb").close()
    except PermissionError:
        pass
    else:
        raise ValueError("Local timing worker can see oracle evidence")

    with ThreadPoolExecutor(max_workers=8) as pool:
        for view in videos:
            vid = view["id"]
            folder = work / vid
            report = folder / "ocr.json"
            if report.exists():
                continue
            source = paths[vid]
            if digest(source) != view["asset_sha256"]:
                raise ValueError("Original asset hash mismatch")
            timeline = video_timeline(ffmpeg, source)
            chosen = set()
            for start, end in view["view"]["identity"]["observed_intervals_ms"]:
                eligible = bounded_frames(timeline, start, min(end, timeline.duration))
                # Scene-agnostic 125 ms coverage plus the first and last exact presentations.
                chosen.update((eligible[0], eligible[-1]))
                times = {f: position(timeline.point(f)) for f in eligible}
                for tick in range(start, end, 125):
                    chosen.add(min(eligible, key=lambda f: abs(times[f]-tick)))
            frames = write_frames(ffmpeg, source, timeline, chosen, folder / "frames")
            records = pool.map(read_ocr, [frame["path"] for frame in frames.values()])
            values = {f"f{i}": {"ocr": ocr, "point": frame["point"], "sha256": frame["sha256"]}
                      for (i, frame), ocr in zip(frames.items(), records, strict=True)}
            write_json(report, {"asset_sha256": view["asset_sha256"], "frames": values})
            print(f"{vid}: scanned {len(values)} exact source frames", flush=True)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--ffmpeg", type=Path, default=DEFAULT_FFMPEG)
    scan(parser.parse_args().ffmpeg)
