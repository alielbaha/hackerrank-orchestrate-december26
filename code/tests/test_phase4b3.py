"""Contract checks for bounded native video and complementary verification."""

from fractions import Fraction
import json
from pathlib import Path
from types import SimpleNamespace
import unittest

from gemini_observer import MediaInput, VideoProfile, parse_record, provider_modalities
from native_video import bounded_frames
from observation_cache import ObservationFieldError, key, view_identity
from pilot_4b3 import candidate_windows
from prepare_media import Frame, VideoTimeline


class NativeVideoTests(unittest.TestCase):
    def setUp(self):
        self.view = view_identity("a" * 64, "video", intervals=[(2700, 6200)], extraction={"source": "fixture"})
        self.observer = {"method": "deterministic", "name": "fixture", "version": "1"}

    def test_nonzero_source_pts_and_half_open_authorization(self):
        timeline = VideoTimeline(Fraction(1, 1000), tuple(Frame(i, 500 + i * 40, 40) for i in range(5)), 1)
        self.assertEqual([f.pts for f in bounded_frames(timeline, 10, 120)], [540, 580])
        with self.assertRaises(ValueError):
            bounded_frames(timeline, 5, 35)

    def observation(self, **overrides):
        fields = {"kind": "visible_text", "status": "observed", "value": "Selected option", "literal_text": "Weekly",
                  "uncertainty": None, "box": None, "input": 0, "start_ms": 85, "end_ms": 160}
        return json.dumps({"facts": [{**fields, **overrides}]})

    def test_relative_candidate_times_map_to_source_and_fail_outside_clip(self):
        media = MediaInput(Path("unused.mp4"), "b" * 64, "native_clip", interval_ms=(3000, 3233.25),
                           clip_origin_ms=3000, tracks=("video", "audio"))
        record = parse_record(self.observation(), self.view, [media], self.observer)
        self.assertEqual(record["subject"]["key"], key(self.view))
        self.assertEqual(record["facts"][0]["interval_ms"], [3085, 3160])
        with self.assertRaises(ObservationFieldError):
            parse_record(self.observation(start_ms=-1), self.view, [media], self.observer)
        with self.assertRaises(ObservationFieldError):
            parse_record(self.observation(end_ms=234), self.view, [media], self.observer)

    def test_audio_cannot_claim_visual_and_missing_track_cannot_claim_dialogue(self):
        audio = MediaInput(Path("unused.wav"), "b" * 64, "audio_clip", interval_ms=(2700, 6200),
                           clip_origin_ms=2700, tracks=("audio",))
        with self.assertRaises(ObservationFieldError):
            parse_record(self.observation(), self.view, [audio], self.observer)
        video = MediaInput(Path("unused.mp4"), "c" * 64, "native_clip", interval_ms=(2700, 6200),
                           clip_origin_ms=2700, tracks=("video",))
        with self.assertRaises(ObservationFieldError):
            parse_record(self.observation(kind="speech"), self.view, [video], self.observer)
        record = parse_record(self.observation(kind="speech"), self.view, [audio], self.observer)
        self.assertEqual(record["facts"][0]["scope"], "continuous_audio")

    def test_profiles_and_modalities_keep_distinct_supported_configurations(self):
        self.assertEqual([VideoProfile(fps).fps for fps in (4, 8, 12, 24)], [4, 8, 12, 24])
        with self.assertRaises(ValueError):
            VideoProfile(25)
        usage = SimpleNamespace(prompt_tokens_details=[SimpleNamespace(modality="AUDIO", token_count=77),
                                                       SimpleNamespace(modality="VIDEO", token_count=900)])
        self.assertEqual(provider_modalities(SimpleNamespace(usage_metadata=usage)), {"AUDIO": 77, "VIDEO": 900})

    def test_target_window_clamps_to_authorization_without_reference_labels(self):
        record = {"facts": [{"kind": "visible_text", "status": "observed", "interval_ms": [2701, 2789]}]}
        self.assertEqual(candidate_windows(record, [(2700, 6200)]), (2700, 2945))
        self.assertIsNone(candidate_windows(record, [(2900, 6200)]))
