"""Pilot limits, observation integrity and independent allocation regressions."""

from contextlib import chdir, closing, redirect_stdout
from decimal import Decimal
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from evaluation.main import attach
from evaluation.semantic import audit_scored_plan
from evidence import DATASET, Evidence
from gemini_observer import (MODEL, PROPERTIES, GeminiObserver, InvalidObservation, MediaInput, PilotLedger,
                             ProviderError, Rates, SpendingLimit, load_project_credentials, provider_usage)
from main import read_requests
from historical import solve
from observation_cache import key, view_identity
from pilot_4b2 import CASES, pilot


class Transport:
    def __init__(self, *answers):
        self.answers = iter(answers)
        self.calls = 0

    def generate(self, _prompt, _media, _payloads):
        self.calls += 1
        answer = next(self.answers)
        if isinstance(answer, Exception):
            raise answer
        return SimpleNamespace(text=answer, model_version="test revision", usage_metadata=SimpleNamespace(
            prompt_token_count=1200, candidates_token_count=90, thoughts_token_count=10,
            cached_content_token_count=200, total_token_count=1300))


def fact(**kwargs):
    return json.dumps({"facts": [{"kind": "visible_text", "status": "observed", "value": "A caption",
                                  "literal_text": "Example", "uncertainty": None, "box": None, "input": 0,
                                  "start_ms": None, "end_ms": None, **kwargs}]})


class ProjectCredentialTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name)
        self.enterContext(patch("gemini_observer.PROJECT_ROOT", self.project))
        self.enterContext(patch.dict(os.environ, {}, clear=True))

    def test_project_file_resolves_from_other_working_directory(self):
        other = self.project / "other"
        other.mkdir()
        (other / ".env").write_text("GEMINI_API_KEY=dummy-other\n", encoding="utf-8")
        (self.project / ".env").write_text("GEMINI_API_KEY=dummy-project\n", encoding="utf-8-sig")
        with chdir(other):
            self.assertIs(load_project_credentials(), True)
        self.assertTrue(os.environ.get("GEMINI_API_KEY") == "dummy-project")

    def test_process_value_has_priority_over_project_file(self):
        (self.project / ".env").write_text("GEMINI_API_KEY=dummy-project\n", encoding="utf-8")
        with patch.dict(os.environ, {"GEMINI_API_KEY": "dummy-process"}):
            self.assertIs(load_project_credentials(), True)
            self.assertTrue(os.environ.get("GEMINI_API_KEY") == "dummy-process")

    def test_missing_project_file_and_process_value_return_false(self):
        self.assertIs(load_project_credentials(), False)


class GeminiTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        path = self.root / "input.png"
        path.write_bytes(b"mocked provider input")
        content_hash = sha256(path.read_bytes()).hexdigest()
        self.media = [MediaInput(path, content_hash, "prepared_still")]
        self.view = view_identity(content_hash, "image", extraction={"decoder": "synthetic"})
        self.ledger = PilotLedger(self.root / "pilot.sqlite")

    def observer(self, transport, **kwargs):
        return GeminiObserver(self.ledger, transport, pause=lambda _: None, **kwargs)

    def test_malformed_and_missing_evidence_are_retried_then_rejected(self):
        transport = Transport('{"facts":[]}', fact(input=1))
        with self.assertRaises(InvalidObservation):
            self.observer(transport).observe(self.view, self.media, "Check text")
        self.assertEqual(transport.calls, 2)
        self.assertEqual([a["status"] for a in self.ledger.report()], ["invalid_response"] * 2)
        self.assertEqual([a["retry"] for a in self.ledger.report()], [0, 1])
        for attempt in self.ledger.report():
            self.assertIsNone(self.ledger.lookup(attempt["request_sha256"]))

    def test_box_scale_matches_schema_and_bad_box_never_enters_cache(self):
        source = Transport(fact(box=[125, 100, 750, 500]), fact(box=[0.125, 0.1, 0.75, 0.5]))
        observer = self.observer(source, max_attempts=1)
        self.assertEqual(PROPERTIES["box"]["items"], {"type": "number", "minimum": 0, "maximum": 1})
        with self.assertRaisesRegex(InvalidObservation, r"\$\.facts\[0\]\.box"):
            observer.observe(self.view, self.media, "Check text")
        rejected, = self.ledger.report()
        self.assertEqual(rejected["validation_error"]["received"], [125, 100, 750, 500])
        self.assertIsNone(self.ledger.lookup(rejected["request_sha256"]))
        record, hit = observer.observe(self.view, self.media, "Check text")
        self.assertFalse(hit)
        self.assertEqual(record["facts"][0]["box"], [0.125, 0.1, 0.75, 0.5])

    def test_missing_transcription_and_truncated_response_have_safe_diagnostics(self):
        source = Transport(fact(literal_text=None))
        observer = self.observer(source, max_attempts=1)
        with self.assertRaisesRegex(InvalidObservation, r"\$\.facts\[0\]\.literal_text"):
            observer.observe(self.view, self.media, "Check text")
        response = SimpleNamespace(candidates=[SimpleNamespace(finish_reason="MAX_TOKENS")],
                                   text='{"facts":[{"value":"dummy sentinel"')
        with patch.object(source, "generate", return_value=response):
            with self.assertRaisesRegex(InvalidObservation, r"finishReason"):
                observer.observe(self.view, self.media, "Check text")
        rejected = self.ledger.report()[-1]
        self.assertEqual(rejected["validation_error"]["received"], {"type": "str", "length": 10})
        self.assertEqual(rejected["finish_reason"], "MAX_TOKENS")
        self.assertNotIn("dummy sentinel", json.dumps(rejected))
        self.assertIsNone(self.ledger.lookup(rejected["request_sha256"]))

    def test_missing_or_changed_media_bytes_never_call_provider(self):
        transport = Transport()
        self.media[0].path.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.observer(transport).observe(self.view, self.media, "Check text")
        self.assertEqual(transport.calls, 0)

    def test_cache_reuse_requires_same_question_and_input(self):
        transport = Transport(fact(), fact(), fact())
        first, hit = self.observer(transport).observe(self.view, self.media, "Check text")
        self.assertFalse(hit)
        again, hit = self.observer(transport).observe(self.view, self.media, "Check text")
        self.assertTrue(hit)
        self.assertEqual(first, again)
        self.observer(transport).observe(self.view, self.media, "Check composition")
        cropped = view_identity(self.view["asset_sha256"], "image", crop=[0, 0, 10, 8],
                                extraction=self.view["extraction"])
        _, hit = self.observer(transport).observe(cropped, self.media, "Check text")
        self.assertFalse(hit)
        self.assertEqual(transport.calls, 3)

    def test_clip_timestamp_cannot_cross_gap_or_exceed_transmitted_picture(self):
        path = self.media[0].path
        asset = self.media[0].sha256
        view = view_identity(asset, "video", intervals=[(100, 500), (900, 1200)], extraction={"fps": 4})
        clip = [MediaInput(path, asset, "native_clip", interval_ms=(100, 475))]
        transport = Transport(fact(start_ms=400, end_ms=950), fact(start_ms=410, end_ms=495))
        with self.assertRaises(InvalidObservation):
            self.observer(transport).observe(view, clip, "Check timing")
        result, _ = self.observer(Transport(fact(start_ms=100, end_ms=475))).observe(view, clip, "Check timing")
        self.assertEqual(result["facts"][0]["interval_ms"], [100, 475])

    def test_reservation_blocks_spend_before_provider_and_applies_across_instances(self):
        self.ledger = PilotLedger(self.root / "pilot.sqlite", Decimal("0.001"))
        transport = Transport()
        with self.assertRaises(SpendingLimit):
            self.observer(transport).observe(self.view, self.media, "Check text")
        self.assertEqual(transport.calls, 0)
        ceiling = Decimal("0.013")
        self.ledger = PilotLedger(self.root / "pilot.sqlite", ceiling)
        transport = Transport(ProviderError(503, retryable=True))
        with self.assertRaises(SpendingLimit):
            self.observer(transport).observe(self.view, self.media, "Check text")
        self.assertEqual(transport.calls, 1)
        self.ledger = PilotLedger(self.root / "pilot.sqlite", ceiling)
        with self.assertRaises(SpendingLimit):
            self.observer(transport).observe(self.view, self.media, "Check something else")

    def test_cached_and_thinking_tokens_are_charged_once(self):
        response = Transport(fact()).generate(None, None, None)
        counts, cost = provider_usage(response, Rates())
        self.assertEqual(counts, {"input": 1200, "output": 90, "thinking": 10, "cached_input": 200, "total": 1300})
        self.assertEqual(cost, 556_000)

    def test_usage_overrun_suspends_later_dispatch(self):
        attempt = self.ledger.reserve("first view", 1, {})
        with self.assertRaises(SpendingLimit):
            self.ledger.finish(attempt, "completed", {}, 2)
        with self.assertRaises(SpendingLimit):
            PilotLedger(self.root / "pilot.sqlite").reserve("second view", 1, {})

    def test_live_pilot_dispatches_remaining_views_only_after_successful_smoke(self):
        later = view_identity(self.view["asset_sha256"], "image", crop=[0, 0, 10, 8],
                              extraction=self.view["extraction"])
        prepared = {key(view): ({"identity": view, "reference": {}}, self.media, "Check text")
                    for view in (self.view, later)}
        for smoke_passed, smoke_only, answers in ((False, False, ('{"facts":[]}',)), (True, True, (fact(),)),
                                                  (True, False, (fact(), fact()))):
            with self.subTest(smoke_passed=smoke_passed, smoke_only=smoke_only):
                args = SimpleNamespace(evidence=None, output=self.root / f"{smoke_passed}-{smoke_only}", ffmpeg=None,
                                       encoder=None, live=True, model=MODEL, rates=None,
                                       ceiling=Decimal("0.50"), smoke_only=smoke_only)
                transport = Transport(*answers)
                with (patch("pilot_4b2.prepare", return_value=prepared), patch("pilot_4b2.decisions", return_value={}),
                      patch("pilot_4b2.GoogleTransport") as client, redirect_stdout(StringIO())):
                    client.return_value.__enter__.return_value = transport
                    with patch.object(transport, "verify_model", return_value={"name": args.model}, create=True):
                        self.assertEqual(pilot(args), 0 if smoke_passed else 1)
                report = json.loads((args.output / "pilot_usage.json").read_bytes())
                self.assertEqual(report["smoke_view_sha256"], key(self.view))
                self.assertIs(report["smoke_passed"], smoke_passed)
                proceeded = smoke_passed and not smoke_only
                self.assertEqual(transport.calls, 2 if proceeded else 1)
                self.assertEqual(key(later) in report["results"], proceeded)


class ReviewedAllocationTests(unittest.TestCase):
    def test_reviewed_video_without_served_records_remains_on_hold(self):
        request, = read_requests(DATASET / "marketing_requests.csv", ("case_236",))
        with patch.object(Evidence, "segment_reports", return_value=[]):
            plan, trace = solve(request)
        candidate, = [event for event in trace if event["step"] == "placement_authorization"
                      and event["ad_id"] == "ad_13"]
        self.assertEqual(candidate["status"], "unavailable")
        self.assertEqual(plan["allocations_json"], [])

    def test_pilot_allocations_pass_independent_numerical_audit(self):
        expected = {"case_103": ("ad_55", 108), "case_236": ("ad_13", 105), "case_268": ("ad_202", 130),
                    "case_379": ("ad_207", 125), "case_614": ("ad_21", 116), "case_627": ("ad_203", 130),
                    "case_638": ("ad_71", 150)}
        with closing(attach(DATASET)) as db:
            for request in read_requests(DATASET / "marketing_requests.csv", CASES):
                case = request["case_id"]
                with self.subTest(case=case):
                    plan, trace = solve(request)
                    self.assertEqual(audit_scored_plan(db, request, plan, trace), [])
                    self.assertEqual([(a["ad_variant_id"], a["allocation_usd"]) for a in plan["allocations_json"]],
                                     [expected[case]] if case in expected else [])
                    if case == "case_236":
                        approvals = {event["ad_id"]: event for event in trace if event["step"] == "placement_authorization"}
                        self.assertEqual(approvals["ad_12"]["status"], "failed")
                        self.assertEqual(approvals["ad_13"]["status"], "verified")
                        self.assertIn("video-segment_475", approvals["ad_13"]["source_ids"])
                    if case == "case_638":
                        comparison, = plan["comparisons_json"]
                        self.assertEqual(comparison["assignment_status"], "unresolved")
                        self.assertNotIn("arm_results", comparison)
