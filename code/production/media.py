"""Build source-bound media witnesses without a review cache."""

from dataclasses import dataclass
from fractions import Fraction
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw

from native_video import audio_only, bounded_frames, prepare_bounded_video, read_ocr, read_ocr_frames
from observation_cache import digest, position
from prepare_media import crop_view, video_timeline, write_frames, write_image


IMAGE_TYPES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
VIDEO_TYPES = {".mp4", ".mov", ".m4v", ".webm"}


@dataclass(frozen=True)
class Asset:
    id: str
    mime: str
    data: bytes
    source: str
    role: str
    source_sha256: str
    point: dict | None = None
    interval: tuple | None = None
    crop: tuple | None = None
    text: str = ""
    coverage: bool = False

    def describe(self):
        return {"id": self.id, "source": self.source, "role": self.role, "sha256": sha256(self.data).hexdigest(),
                "source_sha256": self.source_sha256, "point": self.point,
                "original_ms": float(position(self.point)) if self.point else None, "interval": self.interval,
                "crop": self.crop, "ocr": self.text, "complete": self.coverage}


def media_path(dataset, path):
    source = (dataset / path).resolve()
    if not source.is_relative_to((dataset / "media").resolve()):
        raise ValueError("Catalog media path escapes media directory")
    return source


def playback_windows(item, rows):
    windows = [tuple(map(tuple, row["observed_intervals_ms"])) for row in rows]
    return windows[0] if len(windows) == len(item.delivery_ids) and len(set(windows)) == 1 else ()


def jpeg(image):
    buffer = BytesIO()
    image.convert("RGB").save(buffer, format="JPEG", quality=92)
    return buffer.getvalue()


def frame_sheets(frames):
    for offset in range(0, len(frames), 16):
        batch = frames[offset:offset + 16]
        sheet = Image.new("RGB", (1440, ((len(batch) + 3) // 4) * 230), "#202020")
        for offset_in_sheet, (frame_id, path, point) in enumerate(batch):
            x, y = offset_in_sheet % 4 * 360, offset_in_sheet // 4 * 230
            with Image.open(path) as image:
                image.thumbnail((360, 204))
                sheet.paste(image, (x, y))
            ImageDraw.Draw(sheet).text((x + 4, y + 207), f"{frame_id} · {float(position(point)):g} ms", fill="white")
        yield jpeg(sheet)


class MediaViews:
    def __init__(self, ffmpeg, ocr, allow=None):
        self.ffmpeg = ffmpeg
        self.ocr = ocr
        self.allow = allow or (lambda path, windows, crop: True)

    def review(self, source, paths, windows, crop, *, audio=False, video=False, prepare_native=True):
        return ReviewViews(self, source, paths, windows, crop, audio=audio, video=video, prepare_native=prepare_native)


class ReviewViews:
    def __init__(self, tools, source, paths, windows, crop, *, audio, video, prepare_native):
        self.tools, self.source = tools, source
        self.paths, self.windows, self.crop = paths, windows, crop
        self.audio, self.video = audio, video
        self.prepare_native = prepare_native
        self.first, self.second, self.issues, self.streams, self.labels = [], [], [], [], []
        self.temp = None

    def __enter__(self):
        if not self.paths:
            return self
        self.temp = TemporaryDirectory(prefix="orchestrate-")
        folder = Path(self.temp.name)
        for index, relative in enumerate(self.paths):
            try:
                path = media_path(self.source.dataset, relative)
                suffix = path.suffix.lower()
                bounds = self.windows if suffix in VIDEO_TYPES else ()
                if not self.tools.allow(relative, bounds, self.crop):
                    self.issues.append((relative, "outside_authorized_sample"))
                    continue
                if not path.is_file():
                    self.issues.append((relative, "missing_asset"))
                    continue
                if suffix in IMAGE_TYPES:
                    if suffix == ".gif":
                        with Image.open(path) as image:
                            if image.n_frames > 1:
                                self.issues.append((relative, "animated_image_requires_timeline"))
                                continue
                    self.add_image(folder, index, path, relative)
                elif suffix in VIDEO_TYPES and (self.video or self.audio):
                    if not self.windows:
                        self.issues.append((relative, "missing_served_window"))
                    else:
                        self.add_video(folder, index, path, relative)
                else:
                    self.issues.append((relative, "unsupported_media"))
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                self.issues.append((relative, f"media_preparation_{type(exc).__name__}"))
        return self

    def __exit__(self, *_):
        if self.temp:
            self.temp.cleanup()

    def add_image(self, folder, index, path, relative):
        render = crop_view(path, self.crop)
        image = write_image(path, render, folder / f"image-{index}.png")
        reading = read_ocr(image["path"], self.tools.ocr)
        original = digest(path)
        payload = image["path"].read_bytes()
        self.first.append(Asset(f"image{index}", "image/png", payload, relative, "image", original,
                                crop=render, coverage=True))
        self.second.append(Asset(f"still{index}", "image/png", payload, relative, "image", original, crop=render,
                                 text=reading["text"], coverage=True))
        if reading["status"] in {"unavailable", "failed"}:
            self.issues.append((relative, "ocr_unavailable"))

    def add_video(self, folder, index, path, relative):
        ffmpeg = self.tools.ffmpeg
        timeline = video_timeline(ffmpeg, path)
        original = digest(path)
        for number, (start, end) in enumerate(self.windows):
            tag = f"{index}_{number}"
            bounds = (start, min(end, timeline.duration))
            frames = bounded_frames(timeline, *bounds)
            self.streams.append((tag, path, relative, original, timeline, bounds, frames))
            if not self.prepare_native:
                continue
            try:
                clip = prepare_bounded_video(ffmpeg, path, timeline, (start, end), folder / f"clip-{tag}.mp4",
                                             include_audio=self.audio)
                coverage = clip.media.interval_ms[0] == start and clip.media.interval_ms[1] == end
                self.first.append(Asset(f"video{tag}", "video/mp4", clip.media.path.read_bytes(), relative, "video",
                                        original, interval=clip.media.interval_ms, coverage=coverage))
                if self.audio:
                    audio, state = audio_only(ffmpeg, clip, folder / f"audio-{tag}.wav")
                    if audio:
                        self.second.append(Asset(f"audio{tag}", "audio/wav", audio.path.read_bytes(), relative,
                                                 "audio", original, interval=audio.interval_ms, coverage=coverage))
                    else:
                        self.issues.append((relative, state))
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                # Keep the frame path usable when native encoding or the audio track fails.
                self.issues.append((relative, f"native_preparation_{type(exc).__name__}"))

    def verification(self, suggestions, *, dense=False):
        assets = list(self.second)
        labels = []
        for tag, path, relative, original, timeline, bounds, frames in self.streams:
            if not self.video:
                continue
            positions = {frame: position(timeline.point(frame)) for frame in frames}
            step = max(Fraction(125), (bounds[1] - bounds[0]) / 60)
            coarse = {frames[0], frames[-1]}
            covered = set()
            for frame in frames:
                bucket = int((positions[frame] - bounds[0]) / step)
                if bucket not in covered:
                    coarse.add(frame)
                    covered.add(bucket)
            relevant = [time for time in suggestions if bounds[0] <= time < bounds[1]][:12]
            targeted = {frames[0], frames[-1]}
            for time in relevant:
                center = min(range(len(frames)), key=lambda n: abs(positions[frames[n]] - time))
                step_frames = 4 if dense else 1
                targeted.update(frames[max(0, center - step_frames):center + step_frames + 1])
            if dense or not relevant:
                stride = max(1, len(coarse) // 12)
                targeted.update(sorted(coarse, key=lambda frame: frame.ordinal)[::stride])
            selected = sorted(targeted, key=lambda frame: frame.ordinal)
            folder = Path(self.temp.name) / f"frames-{tag}"
            decoded = write_frames(self.tools.ffmpeg, path, timeline, coarse | set(selected), folder)
            frame_rows = []
            for item in decoded.values():
                frame_id = f"f{tag}_{item['ordinal']}"
                frame_rows.append((frame_id, item["path"], item["point"]))
                labels.append({"id": frame_id, "source": relative, "source_sha256": original,
                               "point": item["point"], "sha256": item["sha256"]})
            for index, data in enumerate(frame_sheets(frame_rows)):
                assets.append(Asset(f"sheet{tag}_{index}", "image/jpeg", data, relative, "sheet", original,
                                    interval=tuple(map(float, bounds))))
            readings = read_ocr_frames([decoded[frame.ordinal]["path"] for frame in selected], self.tools.ocr)
            for frame, reading in zip(selected, readings, strict=True):
                item = decoded[frame.ordinal]
                data = item["path"].read_bytes()
                assets.append(Asset(f"f{tag}_{frame.ordinal}", "image/png", data, relative, "frame", original,
                                    point=item["point"], text=reading["text"]))
        self.labels = labels
        return assets
