"""Prepare an independent review surface from authorized sources only."""

import argparse
from fractions import Fraction
from pathlib import Path
import json

from PIL import Image, ImageDraw

from native_video import bounded_frames
from observation_cache import digest, position, write_json
from prepare_media import video_timeline, write_frames
from select_4b4 import INVENTORY, OUT, ROOT


def contact(entries, directory):
    for offset in range(0, len(entries), 16):
        block = entries[offset:offset + 16]
        width, height = 310, 253
        sheet = Image.new("RGB", (4 * width, ((len(block) + 3)//4) * height), "white")
        draw = ImageDraw.Draw(sheet)
        for i, entry in enumerate(block):
            x, y = i % 4 * width, i // 4 * height
            with Image.open(entry["path"]) as im:
                im.thumbnail((width - 6, height - 20))
                sheet.paste(im, (x, y))
            draw.text((x + 5, y + height - 17), f"{float(position(entry['point'])):.1f} ms · frame {entry['ordinal']}",
                      fill="black")
        sheet.save(directory / f"sheet-{offset//16:02}.png")


def build(ids, ffmpeg, dense):
    if not (OUT / "initial/freeze.json").is_file() or not (OUT / "initial_decisions_freeze.json").is_file():
        raise ValueError("Independent review awaits both immutable blind receipts")
    data = json.loads((OUT / "selection.json").read_bytes())["views"]
    for item in data:
        if item["id"] not in ids:
            continue
        directory = OUT / "reference_sources" / item["id"]
        directory.mkdir(parents=True, exist_ok=True)
        metadata = item["view"]["reference"]
        source = ROOT / "dataset" / metadata["path"]
        if digest(source) != item["asset_sha256"]:
            raise ValueError("A reference source changed")
        if image := item["image"]:
            prepared = INVENTORY / image["path"]
            if digest(prepared) != image["sha256"]:
                raise ValueError("The review still does not match the documented render")
            with Image.open(prepared) as im:
                im.save(directory / "still.png")
            write_json(directory / "source.json", {"asset_sha256": item["asset_sha256"], "image_sha256": image["sha256"]})
            continue
        timeline = video_timeline(ffmpeg, source)
        ranges = item["view"]["identity"]["observed_intervals_ms"]
        reviewed = []
        for lo, hi in ranges:
            frames = bounded_frames(timeline, lo, hi)
            if dense:
                reviewed.extend(frames)
                continue
            positions = [(frame, position(timeline.point(frame))) for frame in frames]
            targets = [Fraction(lo + delta) for delta in range(0, hi-lo, 250)]
            reviewed.extend(min(positions, key=lambda f: abs(f[1]-target))[0] for target in targets)
            reviewed.append(frames[-1])
        extracted = list(write_frames(ffmpeg, source, timeline, reviewed, directory / "frames").values())
        contact(extracted, directory)
        write_json(directory / "source.json", {"asset_sha256": item["asset_sha256"], "authorized_ms": ranges,
                   "frames": [{**entry, "path": entry["path"].name,
                               "original_ms": str(position(entry["point"]))} for entry in extracted]})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("views", nargs="+")
    parser.add_argument("--ffmpeg", required=True, type=Path)
    parser.add_argument("--dense", action="store_true")
    args = parser.parse_args()
    build(set(args.views), args.ffmpeg, args.dense)
