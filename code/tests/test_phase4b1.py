"""Review-inventory regressions and adversarial media-cache checks."""

from copy import deepcopy
import csv
from fractions import Fraction
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

from audit_4b1 import CaseEvidence, audit_cues, previous_report, question_specs
from evidence import DATASET, Evidence
from main import solve
from observation_cache import ObservationCache, SCHEMA, key, position, validate_record, view_identity
from prepare_media import Frame, VideoTimeline, crop_view, parse_timeline, target_frames, write_image


class Phase4BCatalog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with (DATASET / "marketing_requests.csv").open(encoding="utf-8-sig", newline="") as file:
            cls.rows = {row["case_id"]: row for row in csv.DictReader(file)}

    def inspect(self, cid):
        row = self.rows[cid]
        _, trace = solve(row, reviewed_media=False)
        obligations, = [event["entries"] for event in trace if event["step"] == "obligations"]
        return row, trace, [entry for entry in obligations if not entry["resolved"]]

    def test_case_236_keeps_both_authorization_rules_and_video_segments(self):
        row, trace, entries = self.inspect("case_236")
        with Evidence(DATASET, row["case_id"]) as source:
            context = CaseEvidence(source, row, trace)
            specs = question_specs(context, audit_cues([row])[row["case_id"]], entries)
            rule, targets = next((prompt, ads) for (kind, prompt), ads in specs.items() if kind == "placement_rule")
            self.assertIn("pickup-time choice", rule)
            self.assertEqual(targets, {"ad_12", "ad_13"})
            video, = [binding for binding in context.bindings["ad_13"].values()
                      if binding["role"] == "current_candidate"]
            self.assertEqual((video["limit_id"], video["delivery_id"]), ("ad-limit_626", "delivery_2097"))
            self.assertIsNone(video["current_authorization"])
            reports = context.segment_reports(video["delivery_id"])
            self.assertEqual([(item["segment_start_ms"], item["segment_end_ms"]) for item in reports],
                             [(0, 3000), (3000, 4000), (4000, 7800), (7800, 10005)])

    def test_peer_creative_is_distinct_from_client_benchmark_extract(self):
        row, trace, entries = self.inspect("case_193")
        with Evidence(DATASET, row["case_id"]) as source:
            context = CaseEvidence(source, row, trace)
            peers, = question_specs(context, audit_cues([row])[row["case_id"]], entries).values()
            self.assertTrue(peers)
            self.assertTrue(peers.isdisjoint(context.benchmark_reference_ads))
            self.assertTrue(all(context.ads[ad]["ad_source"] == "peer" and
                                context.ads[ad]["brand"] == "Gong cha Vietnam" for ad in peers))
        row, trace, entries = self.inspect("case_275")
        with Evidence(DATASET, row["case_id"]) as source:
            context = CaseEvidence(source, row, trace)
            self.assertTrue(context.peer_ids)
            self.assertEqual({context.ads[aid]["brand"] for aid in context.peer_ids}, {"Ford Pro UK"})
            groups = question_specs(context, audit_cues([row])[row["case_id"]], entries).values()
            self.assertTrue(any(context.peer_ids <= group for group in groups))

    def test_historical_copy_only_change_uses_the_catalog_and_assignment(self):
        row, trace, entries = self.inspect("case_47")
        with Evidence(DATASET, row["case_id"]) as source:
            context = CaseEvidence(source, row, trace)
            specs = question_specs(context, audit_cues([row])[row["case_id"]], entries)
            (kind, _), aids = next(iter(specs.items()))
            self.assertEqual(kind, "catalog_comparison_or_followup")
            self.assertEqual(aids, context.historical_ids)
            self.assertTrue(all(not context.ads[aid]["media_path"] for aid in aids))

    def test_prior_question_and_bundle_counts_are_independent(self):
        prior = {"unresolved_categories": {"a": {"case_ids": ["x", "y", "z"]}}}
        stem = {"question": "Same wording", "media_observation_keys": ["still"], "copy_keys": []}
        inventory = {"packets": {"1": {**stem, "cases": {"x": {"missing_served_bounds_or_asset_for": []}}},
                                 "2": {**stem, "copy_keys": ["copy"],
                                       "cases": {"y": {"missing_served_bounds_or_asset_for": ["video"]}}}},
                     "missing_documentary_evidence": {"audit": ["z"]}, "observations": {}}
        report = previous_report(prior, inventory)
        self.assertEqual((report["packet_count"], report["distinct_questions"],
                          report["distinct_evidence_combinations"]), (2, 1, 2))
        self.assertEqual(report["outside_packets"], ["z"])
        self.assertEqual(report["outside_packets_and_legacy_documentary_list"], [])


class MediaCacheTests(unittest.TestCase):
    media_hash = "a" * 64
    artifact_hash = "b" * 64

    def video_view(self, bounds=((0, 1000), (1500, 2400))):
        return view_identity(self.media_hash, "video", intervals=bounds,
                             extraction={"decoder": "test", "sample": "quarter"})

    def record(self, view):
        return {"schema": SCHEMA, "subject": {"kind": "media_view", "key": key(view)},
                "observer": {"method": "manual", "name": "fixture", "version": "v1"},
                "facts": [{"kind": "visible_text", "status": "observed", "scope": "sampled_frames",
                           "value": "Choose a time", "literal_text": "Choose a time",
                           "point": {"pts": 505, "origin_pts": 5, "time_base": "1/1000"},
                           "source": {"artifact_sha256": self.artifact_hash, "input_kind": "frame"}}]}

    def test_cache_keys_change_for_crop_windows_or_extraction_version(self):
        initial = view_identity(self.media_hash, "image", extraction={"decoder": "Pillow", "version": "1"})
        cropped = view_identity(self.media_hash, "image", crop=(0, 0, 100, 75),
                                extraction=initial["extraction"])
        self.assertNotEqual(key(initial), key(cropped))
        self.assertNotEqual(key(self.video_view()), key(self.video_view(((0, 2400),))))
        different = {**initial, "extraction": {"decoder": "Pillow", "version": "2"}}
        self.assertNotEqual(key(initial), key(different))
        with self.assertRaisesRegex(ValueError, "sorted and disjoint"):
            self.video_view(((0, 1000), (990, 1800)))

    def test_sampled_frames_cannot_claim_motion_absence_or_text_outside_bounds(self):
        view = self.video_view()
        record = self.record(view)
        validate_record(record, view=view)
        bad = deepcopy(record)
        bad["facts"][0]["kind"] = "motion"
        bad["facts"][0]["interval_ms"] = [0, 999]
        with self.assertRaisesRegex(ValueError, "sampled frame"):
            validate_record(bad, view=view)
        bad = deepcopy(record)
        bad["facts"][0]["point"]["pts"] = 1100
        with self.assertRaisesRegex(ValueError, "outside"):
            validate_record(bad, view=view)
        bad = deepcopy(record)
        bad["facts"][0]["status"] = "absent_in_reviewed_view"
        with self.assertRaisesRegex(ValueError, "limits must accompany"):
            validate_record(bad, view=view)

    def test_continuous_motion_reports_cannot_cross_an_unobserved_gap(self):
        view = self.video_view()
        record = self.record(view)
        record["facts"] = [{"kind": "motion", "status": "observed", "scope": "continuous_video", "value": "Door moves",
                            "interval_ms": [850, 1600], "source": {"artifact_sha256": self.media_hash,
                                                                  "input_kind": "original_video"}}]
        with self.assertRaisesRegex(ValueError, "gap"):
            validate_record(record, view=view)

    def test_cache_refuses_tampering_case_decisions_and_unlogged_model_observations(self):
        view = self.video_view()
        record = self.record(view)
        with TemporaryDirectory() as directory:
            cache = ObservationCache(directory)
            artifact = {self.artifact_hash: {"input_kind": "frame", "point": record["facts"][0]["point"]}}
            item = cache.write(record, view=view, prepared_artifacts=artifact)
            self.assertEqual(cache.read(key(view), item, view=view, prepared_artifacts=artifact), record)
            path = Path(directory) / key(view) / f"{item}.json"
            path.write_text(json.dumps({**record, "funding_recommendation": True}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "content does not match"):
                cache.read(key(view), item)
        record["observer"] = {"method": "hosted_model", "name": "fictional", "version": "v1"}
        with self.assertRaisesRegex(ValueError, "usage provenance"):
            validate_record(record, view=view)

    def test_timestamps_preserve_boundaries_without_sampling_across_gaps(self):
        timeline = VideoTimeline(Fraction(1, 1000), tuple(Frame(i, 500 + i * 100, 100) for i in range(20)), 1)
        frames, uncovered = target_frames(timeline, [[0, 400], [900, 1200], [1401, 1450]], [200, 1000])
        ticks = [position(timeline.point(frame)) for frame in frames]
        self.assertIn(100, ticks)
        self.assertIn(200, ticks)
        self.assertIn(1100, ticks)
        self.assertFalse(any(400 <= tick < 900 for tick in ticks))
        self.assertEqual(uncovered, [[1401, 1450]])
        decoded = parse_timeline("  Stream #0:1(und): Audio: aac\nStream mapping:\n"
                                 "config in time_base: 1/1000\n n: 0 pts: -5 pts_time:-0.005 duration: 40\n"
                                 " n: 1 pts: 35 pts_time:0.035 duration: 40")
        self.assertEqual((decoded.audio_stream_count, position(decoded.point(decoded.frames[1]))), (1, 40))

    def test_crop_dimensions_come_from_the_oriented_image_and_keep_only_the_top(self):
        with TemporaryDirectory() as directory:
            original = Path(directory) / "source.png"
            image = Image.new("RGB", (4, 5))
            for y in range(5):
                for x in range(4):
                    image.putpixel((x, y), (y, 0, 0))
            image.save(original)
            crop = crop_view(original, 0.76)
            self.assertEqual(crop, (0, 0, 4, 3))
            prepared = write_image(original, crop, Path(directory) / "output.png")
            with Image.open(prepared["path"]) as got:
                self.assertEqual(got.size, (4, 3))
                self.assertEqual(got.getpixel((0, 2)), (2, 0, 0))


if __name__ == "__main__":
    unittest.main()
