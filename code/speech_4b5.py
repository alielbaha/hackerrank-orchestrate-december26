"""Create an independent local transcript from the sealed sample's authorized audio."""

from argparse import ArgumentParser
import json
from pathlib import Path
import sys
import wave

from blind_4b4 import DEFAULT_FFMPEG
from native_video import audio_only, prepare_bounded_video
from observation_cache import digest, write_json
from prepare_media import ffmpeg_run, video_timeline
from replay_4b5 import OUT, ROOT


def transcribe(ffmpeg, *, download=False):
    work = OUT.parent / "speech"
    sdk = work.with_name("speech-sdk")
    sys.path.insert(0, str(sdk))
    from faster_whisper import WhisperModel
    import numpy as np

    model = WhisperModel("small.en", device="cpu", compute_type="int8", download_root=str(work / "weights"),
                         local_files_only=not download)
    views = json.loads((OUT / "input.json").read_bytes())["views"]
    for view in views:
        if not view["view"]["requires_audio_review"]:
            continue
        directory = work / view["id"]
        directory.mkdir(parents=True, exist_ok=True)
        source = ROOT / "dataset" / view["view"]["reference"]["path"]
        if digest(source) != view["asset_sha256"]:
            raise ValueError("The soundtrack source differs from the sealed study view")
        timeline = video_timeline(ffmpeg, source)
        reports = []
        for i, span in enumerate(view["view"]["identity"]["observed_intervals_ms"]):
            clip = prepare_bounded_video(ffmpeg, source, timeline, tuple(span), directory / f"clip-{i}.mp4")
            track, signal = audio_only(ffmpeg, clip, directory / f"authorized-{i}.wav")
            if track is None or signal != "nonzero_signal":
                reports.append({"window": span, "signal": signal, "segments": []})
                continue
            pcm = directory / f"whisper-{i}.wav"
            ffmpeg_run(ffmpeg, ["-v", "error", "-y", "-i", str(track.path), "-ar", "16000", "-ac", "1",
                                 "-c:a", "pcm_s16le", str(pcm)])
            with wave.open(str(pcm), "rb") as handle:
                samples = np.frombuffer(handle.readframes(handle.getnframes()), dtype="<i2").astype(np.float32) / 32768
            segments, info = model.transcribe(samples, language="en", beam_size=5, word_timestamps=True,
                                              condition_on_previous_text=False, vad_filter=False)
            words = [{"word": word.word, "start_ms": track.clip_origin_ms + 1000 * word.start,
                      "end_ms": min(track.interval_ms[1], track.clip_origin_ms + 1000 * word.end),
                      "probability": word.probability} for segment in segments for word in segment.words
                     if track.clip_origin_ms + 1000 * word.start < track.interval_ms[1]]
            reports.append({"window": span, "signal": signal, "track_sha256": track.sha256,
                            "words": words, "language": info.language,
                            "transcript": "".join(word["word"] for word in words).strip()})
        write_json(directory / "transcription.json", {"method": "Whisper small.en, local CPU",
                   "asset_sha256": view["asset_sha256"], "view_id": view["id"], "reports": reports})
        print(f"{view['id']}: independently transcribed {sum(len(r.get('words', ())) for r in reports)} words")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--ffmpeg", type=Path, default=DEFAULT_FFMPEG)
    parser.add_argument("--download", action="store_true", help="Allow fetching the Whisper weights if needed.")
    args = parser.parse_args()
    transcribe(args.ffmpeg, download=args.download)
