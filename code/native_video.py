"""Prepare bounded native media and independent frame evidence on the original timeline."""

from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache
from math import floor
import os
from pathlib import Path
import re
from struct import iter_unpack
import subprocess
import sys
from tempfile import TemporaryDirectory
import wave

from PIL import Image

from gemini_observer import MediaInput
from observation_cache import digest, position
from prepare_media import ffmpeg_run, video_timeline, write_frames


@dataclass(frozen=True)
class BoundedVideo:
    media: MediaInput
    source_bounds: tuple[int, int]
    source_points: tuple[dict, ...]
    duration_ms: Fraction
    audio_status: str
    width: int
    height: int

    def evidence(self):
        return {"media": self.media.provenance(), "authorized_bounds_ms": self.source_bounds,
                "source_frame_pts": self.source_points, "duration_ms_exact": str(self.duration_ms),
                "audio_status": self.audio_status, "dimensions": [self.width, self.height]}


def bounded_frames(timeline, lo, hi):
    """Only pass source frames whose presentation starts in the authorized half-open window."""
    if not 0 <= lo < hi or not timeline.frames:
        raise ValueError("A nonempty authorized video window is required")
    frames = tuple(frame for frame in timeline.frames if lo <= position(timeline.point(frame)) < hi)
    if not frames:
        raise ValueError("No source frame starts in the authorized window")
    return frames


def _seconds(ms):
    return f"{float(ms) / 1000:.9f}"


def _dimensions(ffmpeg, path):
    _, log = ffmpeg_run(ffmpeg, ["-i", str(path), "-map", "0:v:0", "-frames:v", "1", "-f", "null", "-"])
    for line in log.split("Stream mapping:", 1)[0].splitlines():
        if "Video:" in line and (match := re.search(r"\b(\d{2,5})x(\d{2,5})\b", line)):
            return tuple(map(int, match.groups()))
    raise ValueError("Cannot confirm native video dimensions")


def compare_encoded_video(ffmpeg, source, timeline, bounds, clip):
    """Audit dimensions, frame assignment, and quality against the original decoded frames."""
    frames = bounded_frames(timeline, *bounds)
    decoded = video_timeline(ffmpeg, clip)
    actual = [position(decoded.point(frame)) for frame in decoded.frames]
    origin = position(timeline.point(frames[0]))
    expected = [position(timeline.point(frame)) - origin for frame in frames]
    drift = None
    if len(actual) == len(expected):
        drift = max(abs(a - b) for a, b in zip(actual, expected, strict=True))
    graph = (f"[0:v]trim=start_frame={frames[0].ordinal}:end_frame={frames[-1].ordinal + 1},setpts=PTS-STARTPTS[a];"
             "[1:v]setpts=PTS-STARTPTS[b];[a][b]psnr=shortest=1[q]")
    _, log = ffmpeg_run(ffmpeg, ["-i", str(source), "-i", str(clip), "-filter_complex", graph,
                                "-map", "[q]", "-an", "-f", "null", "-"])
    psnr = re.search(r"PSNR .*?average:(inf|[0-9.]+)", log)
    return {"source_frames": len(frames), "encoded_frames": len(actual), "source_dimensions": _dimensions(ffmpeg, source),
            "encoded_dimensions": _dimensions(ffmpeg, clip), "audio_streams": decoded.audio_stream_count,
            "source_origin_ms": float(origin), "presentation_drift_ms": float(drift) if drift is not None else None,
            "encoded_end_minus_authorized_ms": float(origin + decoded.duration - bounds[1]),
            "psnr_db": float(psnr[1]) if psnr and psnr[1] != "inf" else psnr[1] if psnr else None}


def _trim_end(ffmpeg, staged, target, timeline, final_ticks):
    last = len(timeline.frames) - 1
    bsf = f"setts=duration=if(eq(N\\,{last})\\,{final_ticks}\\,DURATION)"
    ffmpeg_run(ffmpeg, ["-v", "error", "-y", "-i", str(staged), "-map", "0:v:0", "-map", "0:a:0?",
                        "-c", "copy", "-bsf:v", bsf, "-video_track_timescale", str(timeline.time_base.denominator),
                        "-movflags", "+faststart", str(target)])


@lru_cache(maxsize=4)
def _video_encoding(ffmpeg):
    encoders, _ = ffmpeg_run(ffmpeg, ["-encoders"])
    if re.search(r"\blibx264\b", encoders):
        return ["-c:v", "libx264", "-preset", "fast", "-crf", "14"]
    return ["-c:v", "h264_mf", "-b:v", "3M", "-threads", "1"]


def prepare_bounded_video(ffmpeg, source, timeline, bounds, target):
    """Encode source-resolution native video with trimmed audio and verify its presentation map."""
    lo, authorized_end = bounds
    hi = min(authorized_end, timeline.duration)
    frames = bounded_frames(timeline, lo, hi)
    origin = position(timeline.point(frames[0]))
    base = timeline.time_base * 1000
    output_ticks = floor((hi - origin) / base)
    last_start = (frames[-1].pts - frames[0].pts)
    if output_ticks <= last_start:
        frames = frames[:-1]
        if not frames:
            raise ValueError("The final video frame has no authorized presentation tick")
    source_zero = timeline.frames[0].pts * base
    end = min(origin + output_ticks * base, position(timeline.point(frames[-1])) + frames[-1].duration * base)
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as folder:
        staged = Path(folder) / "bounded.mp4"
        video = f"trim=start_frame={frames[0].ordinal}:end_frame={frames[-1].ordinal + 1},setpts=PTS-STARTPTS"
        audio = []
        if timeline.audio_stream_count:
            first, last = _seconds(source_zero + origin), _seconds(source_zero + end)
            audio = ["-map", "0:a:0", "-af", f"atrim=start={first}:end={last},asetpts=PTS-{first}/TB",
                     "-c:a", "aac", "-b:a", "192k"]
        encoding = _video_encoding(ffmpeg)
        mux = ["-map_metadata", "-1", "-map_chapters", "-1", "-movflags", "+faststart", str(staged)]
        if encoding[1] == "libx264":
            ffmpeg_run(ffmpeg, ["-v", "error", "-y", "-copyts", "-i", str(source), "-map", "0:v:0",
                                "-vf", video, "-fps_mode", "passthrough", *encoding, "-bf", "0", "-pix_fmt", "yuv420p",
                                "-video_track_timescale", str(timeline.time_base.denominator), *audio, *mux])
        else:
            if source_zero:
                raise ValueError("Nonzero source origins require a presentation-preserving software encoder")
            length = _seconds(end - origin)
            timed_audio = ["-af", f"atrim=start=0:end={length}"] if timeline.audio_stream_count else []
            ffmpeg_run(ffmpeg, ["-v", "error", "-y", "-ss", _seconds(origin), "-i", str(source),
                                "-t", length, "-map", "0:v:0", "-map", "0:a:0?", *encoding, "-pix_fmt", "yuv420p",
                                *timed_audio, "-c:a", "aac", "-b:a", "192k", *mux])
        decoded = video_timeline(ffmpeg, staged)
        if decoded.duration > end - origin:
            last_presentation = position(decoded.point(decoded.frames[-1]))
            last_duration = floor((end - origin - last_presentation) / (decoded.time_base * 1000))
            if last_duration <= 0:
                raise ValueError("Encoded final frame starts outside the authorized interval")
            _trim_end(ffmpeg, staged, target, decoded, last_duration)
        else:
            staged.replace(target)
    decoded = video_timeline(ffmpeg, target)
    expected = [(frame.pts - frames[0].pts) * base for frame in frames]
    actual = [position(decoded.point(frame)) for frame in decoded.frames]
    width, height = _dimensions(ffmpeg, target)
    if (actual != expected or decoded.frames[0].pts != 0 or decoded.duration > end - origin
            or end - origin - decoded.duration >= base or (width, height) != _dimensions(ffmpeg, source)
            or decoded.audio_stream_count != int(bool(timeline.audio_stream_count))):
        raise ValueError("Encoded video, presentation map, or audio does not match the bounded source")
    tracks = ("video", "audio") if decoded.audio_stream_count else ("video",)
    coverage = (float(origin), float(origin + decoded.duration))
    media = MediaInput(target, digest(target), "native_clip", interval_ms=coverage,
                       clip_origin_ms=float(origin), tracks=tracks)
    return BoundedVideo(media, tuple(bounds), tuple(timeline.point(frame) for frame in frames),
                        decoded.duration, "present" if "audio" in tracks else "missing_stream", width, height)


def audio_only(ffmpeg, clip, target):
    """Extract the same authorized soundtrack for a blind audio-only comparison."""
    if "audio" not in clip.media.tracks:
        return None, "missing_stream"
    ffmpeg_run(ffmpeg, ["-v", "error", "-y", "-i", str(clip.media.path), "-map", "0:a:0", "-vn",
                        "-t", _seconds(clip.duration_ms), "-ac", "1", "-c:a", "pcm_s16le", str(target)])
    with wave.open(str(target), "rb") as stream:
        length = Fraction(stream.getnframes() * 1000, stream.getframerate())
        peak = max((abs(n[0]) for n in iter_unpack("<h", stream.readframes(stream.getnframes()))), default=0)
    if length <= 0:
        return None, "missing_samples"
    origin = clip.media.clip_origin_ms
    end = min(clip.media.interval_ms[1], origin + float(length))
    return MediaInput(target, digest(target), "audio_clip", interval_ms=(origin, end), clip_origin_ms=origin,
                      tracks=("audio",)), "digital_silence" if peak == 0 else "nonzero_signal"


def frames_near(ffmpeg, source, timeline, authorization, candidates, radius, output):
    """Decode native-resolution PNG frames around model candidates, preserving exact source PTS."""
    eligible = bounded_frames(timeline, *authorization)
    frames = [frame for frame in eligible if any(abs(position(timeline.point(frame)) - time) <= radius
                                                 for time in candidates)]
    return write_frames(ffmpeg, source, timeline, frames, output)


def read_ocr(frame, executable=None):
    """Read a prepared frame using explicit local OCR. Empty output is retained as such."""
    frame = Path(frame)
    with Image.open(frame) as bitmap:
        scale = min(3, 2400 / max(bitmap.size))
        if scale > 1.25:
            with TemporaryDirectory(dir=frame.parent) as folder:
                enlarged = Path(folder) / "ocr.png"
                bitmap.resize(tuple(round(n * scale) for n in bitmap.size), Image.Resampling.LANCZOS).save(enlarged)
                return _run_ocr(enlarged, executable)
    return _run_ocr(frame, executable)


def _run_ocr(frame, executable):
    arguments = {}
    if executable:
        command = [str(executable), str(frame), "stdout", "--psm", "11"]
    elif sys.platform == "win32":
        source = Path(__file__).with_name("frame_ocr.ps1").read_text(encoding="utf-8")
        command = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", source]
        environment = {name: os.environ[name] for name in ("SystemRoot", "SystemDrive", "WINDIR", "PATH", "TEMP",
                       "TMP", "LOCALAPPDATA", "USERPROFILE", "APPDATA", "ProgramData") if name in os.environ}
        environment["ORCHESTRATE_FRAME_OCR_PATH"] = str(frame.resolve())
        arguments["env"] = environment
    else:
        return {"status": "unavailable", "text": ""}
    try:
        result = subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace", timeout=25,
                                **arguments)
    except (OSError, subprocess.TimeoutExpired):
        return {"status": "unavailable", "text": ""}
    text = result.stdout.strip() if result.returncode == 0 else ""
    return {"status": "observed" if text else "empty" if result.returncode == 0 else "unavailable", "text": text}
