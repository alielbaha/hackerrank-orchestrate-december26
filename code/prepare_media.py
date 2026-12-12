"""Prepare review views without interpreting image, video or audio content."""

from bisect import bisect_left
from dataclasses import dataclass
from fractions import Fraction
from functools import cache
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

from PIL import Image, ImageOps, __version__ as pillow_version

from observation_cache import digest, position


IMAGE_SETTINGS = {"decoder": "Pillow", "version": pillow_version, "orientation": "exif_transposed",
                  "output": "png_rgb_or_rgba", "crop_rounding": "floor_bottom_edge"}
TIMELINE = "first_presented_video_frame"


def ffmpeg_run(executable, arguments):
    command = [str(executable), "-hide_banner", "-nostdin", *arguments]
    result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                            encoding="utf-8", errors="replace", timeout=90)
    if result.returncode:
        raise ValueError(f"Local FFmpeg exited with {result.returncode}\n{result.stderr[-2600:]}")
    return result.stdout, result.stderr


def video_settings(executable):
    result = subprocess.run([str(executable), "-version"], check=True, capture_output=True, text=True,
                            encoding="utf-8", errors="replace", timeout=15)
    return {"decoder": "FFmpeg", "version": result.stdout.splitlines()[0],
            "executable_sha256": digest(executable), "video_stream": "0:v:0",
            "timeline_origin": TIMELINE, "output": "png_rgb24",
            "sampling": "in-range endpoints, quartiles, first second and adjacent reported-boundary frames v1"}


@cache
def image_dimensions(path):
    with Image.open(path) as original:
        return ImageOps.exif_transpose(original).size


def crop_view(path, top_fraction):
    width, height = image_dimensions(path)
    if top_fraction is None or top_fraction == 1:
        return None
    bottom = int(height * Fraction(str(top_fraction)))
    if not 0 < bottom < height:
        raise ValueError("Authorized crop cannot be represented within the source dimensions")
    return (0, 0, width, bottom)


def write_image(path, crop, output):
    output.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(path) as original:
        image = ImageOps.exif_transpose(original)
        if crop:
            if crop[2] > image.width or crop[3] > image.height:
                raise ValueError("Crop exceeds the oriented image")
            image = image.crop(crop)
        image = image.convert("RGBA" if "A" in image.getbands() else "RGB")
        image.save(output, format="PNG", compress_level=6)
        return {"path": output, "sha256": digest(output), "width": image.width, "height": image.height}


@dataclass(frozen=True)
class Frame:
    ordinal: int
    pts: int
    duration: int


@dataclass(frozen=True)
class VideoTimeline:
    time_base: Fraction
    frames: tuple[Frame, ...]
    audio_stream_count: int

    @property
    def duration(self):
        return (self.frames[-1].pts + self.frames[-1].duration - self.frames[0].pts) * self.time_base * 1000

    @property
    def time_base_text(self):
        return f"{self.time_base.numerator}/{self.time_base.denominator}"

    def point(self, frame):
        return {"pts": frame.pts, "origin_pts": self.frames[0].pts, "time_base": self.time_base_text}


TIME_BASE = re.compile(r"config in time_base:\s+(\d+/\d+)")
FRAME_ROW = re.compile(r"\bn:\s*(\d+)\s+pts:\s*(-?\d+).*?\bduration:\s*(\d+)")


def parse_timeline(text):
    splits = text.split("Stream mapping:", maxsplit=1)
    audio = len(re.findall(r"^\s+Stream #0:\d+[^\n]*: Audio:", splits[0], flags=re.M))
    bases = TIME_BASE.findall(text)
    frames = tuple(Frame(*map(int, parts)) for parts in FRAME_ROW.findall(text))
    if not bases or len(set(bases)) != 1 or not frames:
        raise ValueError("Cannot obtain a consistent presentation timeline from local FFmpeg")
    if any(frame.ordinal != index or (index and frame.pts <= frames[index - 1].pts)
           for index, frame in enumerate(frames)):
        raise ValueError("Decoded presentation timestamps are out of order")
    return VideoTimeline(Fraction(bases[0]), frames, audio)


def video_timeline(executable, path):
    _, log = ffmpeg_run(executable, ["-copyts", "-i", str(path), "-map", "0:v:0", "-threads", "1",
                                     "-vf", "showinfo", "-an", "-f", "null", "-"])
    return parse_timeline(log)


def target_frames(timeline, intervals, boundaries=()):
    """Pick only observed PTS values within requested half-open ranges."""
    index = [position(timeline.point(frame)) for frame in timeline.frames]
    ranges = intervals or [(0, timeline.duration)]
    chosen = set()
    uncovered = []
    for start, end in ranges:
        lower, upper = bisect_left(index, start), bisect_left(index, end)
        if lower == upper:
            uncovered.append([start, end])
            continue
        chosen.update((lower, upper - 1))
        targets = [start + Fraction(i, 4) * (end - start) for i in (1, 2, 3)]
        targets.extend(time for time in (250, 500, 750, 999) if start <= time < end)
        for tick in targets:
            chosen.add(min(bisect_left(index, tick, lower, upper), upper - 1))
        for tick in sorted(set(boundaries)):
            if not start <= tick <= end:
                continue
            next_index = bisect_left(index, tick, lower, upper)
            chosen.update(frame_idx for frame_idx in (next_index - 1, next_index) if lower <= frame_idx < upper)
    return [timeline.frames[ordinal] for ordinal in sorted(chosen)], uncovered


def write_frames(executable, source, timeline, frames, output):
    if not frames:
        return {}
    output.mkdir(parents=True, exist_ok=True)
    # Work in small sets so filter arguments fit Windows command-line limits.
    selected = sorted(set(frames), key=lambda frame: frame.ordinal)
    saved = {}
    for offset in range(0, len(selected), 200):
        batch = selected[offset:offset + 200]
        expression = "+".join(f"eq(n\\,{frame.ordinal})" for frame in batch)
        with TemporaryDirectory(dir=output) as folder:
            stage = Path(folder)
            _, log = ffmpeg_run(executable, [
                "-copyts", "-i", str(source), "-map", "0:v:0", "-an", "-vf", f"select={expression},showinfo",
                "-fps_mode", "passthrough", "-c:v", "png", "-pix_fmt", "rgb24", "-threads", "1",
                str(stage / "selected-%06d.png"),
            ])
            actual = parse_timeline(log)
            paths = sorted(stage.glob("selected-*.png"))
            if (len(paths) != len(batch) or actual.time_base != timeline.time_base
                    or [f.pts for f in actual.frames] != [f.pts for f in batch]):
                raise ValueError("Extracted frames do not match the selected original timestamps")
            for frame, temp in zip(batch, paths, strict=True):
                target = output / f"frame-{frame.ordinal:06d}.png"
                temp.replace(target)
                saved[frame.ordinal] = {"path": target, "sha256": digest(target), "point": timeline.point(frame),
                                         "ordinal": frame.ordinal}
    return saved
