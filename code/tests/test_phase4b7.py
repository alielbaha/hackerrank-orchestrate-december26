"""Luna transport, evidence binding and independent-review regressions."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import patch

from conditions import Evaluation, Status
from evaluation.luna_review import SemanticReviewer
from production.gemini import ModelError
from production.luna import HybridTransport, Luna, credential
from production.media import Asset
from production.provider import match_reading, resolve_video_absence
from production.rules import AUDIT, Condition, Medium, Test
from production.usage import usage_report


class Responses:
    def __init__(self):
        self.request = {}

    def create(self, **request):
        self.request = request
        return NS(status="completed", output_text='{"faithful":true,"concern":""}',
                  usage=NS(input_tokens=2000, input_tokens_details=NS(cached_tokens=1000),
                           output_tokens=150, output_tokens_details=NS(reasoning_tokens=100), total_tokens=2150))


class LunaTransport(TestCase):
    def test_strict_stateless_original_image_and_billable_reasoning(self):
        responses = Responses()
        client = NS(responses=responses)
        still = Asset("frame", "image/png", b"synthetic", "media/frame.png", "frame", "hash")
        raw, use, finish = Luna(None, client=client).generate("gpt-6-luna", "Review", {}, [still], AUDIT, "high")
        self.assertEqual(finish, "STOP")
        self.assertIn("faithful", raw)
        self.assertEqual(responses.request["reasoning"], {"effort": "high"})
        self.assertFalse(responses.request["store"])
        self.assertTrue(responses.request["text"]["format"]["strict"])
        self.assertEqual(responses.request["input"][0]["content"][-1]["detail"], "original")
        self.assertEqual(use["candidatesTokenCount"], 50)
        text = usage_report([{"step": "model_call", "provider": "OpenAI", "model": "gpt-6-luna",
                              "status": "ok", "usage": use}], 1, "synthetic")
        self.assertTrue(responses.request["input"][0]["content"][-1]["image_url"].startswith("data:image/png;base64,"))
        self.assertIn("0.00018500", text)

    def test_credentials_are_read_only_and_environment_wins(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / ".env").write_text('OPENAI_API_KEY="fixture-only"\nOTHER=unused\n', encoding="utf-8")
            with patch.dict("os.environ", {}, clear=True):
                self.assertEqual(credential("OPENAI_API_KEY", root), "fixture-only")
                self.assertNotIn("OPENAI_API_KEY", os.environ)
            with patch.dict("os.environ", {"OPENAI_API_KEY": "from-env"}, clear=True):
                self.assertEqual(credential("OPENAI_API_KEY", root), "from-env")

    def test_native_media_routes_to_gemini_and_is_rejected_by_luna(self):
        responses = Responses()
        luna = Luna(None, client=NS(responses=responses))
        video = Asset("clip", "video/mp4", b"synthetic", "media/demo.mp4", "video", "hash")
        gemini = NS(generate=lambda *args: args)
        route = HybridTransport(luna, gemini)
        self.assertIn([video], route.generate("gemini-test", "", {}, [video], AUDIT, "LOW"))
        with self.assertRaisesRegex(ModelError, "unsupported_luna_input"):
            route.generate("gpt-6-luna", "", {}, [video], AUDIT, "high")
        with self.assertRaisesRegex(ModelError, "luna_requires_high_effort"):
            route.generate("gpt-6-luna", "", {}, [], AUDIT, "max")
        self.assertEqual(responses.request, {})

    def test_rate_limit_retains_server_delay_without_exposing_error_body(self):
        class RateError(Exception):
            status_code = 429
            code = "rate_limit_exceeded"
            response = NS(headers={"retry-after": "8"})
        responses = NS(create=lambda **_: self.fail("Mocked below"))
        with patch.object(responses, "create", side_effect=RateError("private provider body")):
            with self.assertRaises(ModelError) as error:
                Luna(None, client=NS(responses=responses)).generate("gpt-6-luna", "", {}, [], AUDIT, "high")
        self.assertEqual(error.exception.retry_after, 8)
        self.assertEqual(str(error.exception), "retryable: 429")


class SemanticBinding(TestCase):
    def test_catalog_alias_is_equivalent_only_with_a_real_quote(self):
        leaf = Condition("clause", "brief", "workshop preview", Medium.COPY, Test.SEMANTIC,
                         "copy", "workshop preview", "", "", "")
        catalog = {Medium.COPY: ("Explore our stained-glass workshop.", "synthetic-ad"),
                   Medium.CTA: ("Explore", "synthetic-ad")}
        row = {"verdict": "present", "detail": "The workshop preview names stained glass.",
               "quote": "Explore our stained-glass workshop.", "witnesses": ["catalog.copy"], "points_ms": []}
        self.assertEqual(match_reading(leaf, row, {}, catalog, (), ()).status, Status.SATISFIED)
        invented = {**row, "quote": "Explore our watercolor workshop."}
        self.assertEqual(match_reading(leaf, invented, {}, catalog, (), ()).status, Status.UNKNOWN)

    def test_documentary_claim_must_cite_a_current_exact_assertion(self):
        leaf = Condition("destination", "current", "frozen routing", Medium.RECORD, Test.SEMANTIC,
                         "assigned destination", "training simulator", "", "", "")
        observations = {"verdict": "present", "detail": "The current record identifies the destination.",
                        "quote": "The assigned destination remains the training simulator.",
                        "witnesses": ["current"], "points_ms": []}
        self.assertEqual(match_reading(leaf, observations, {}, {}, (), (),
                                       {"current": observations["quote"]}).status, Status.SATISFIED)
        self.assertEqual(match_reading(leaf, observations, {}, {}, (), (),
                                       {"stale": observations["quote"]}).status, Status.UNKNOWN)

    def test_localized_confirmations_can_disprove_absence_only(self):
        yes = Evaluation(Status.SATISFIED, "Cue observed in the exact source frame.", ("media",))
        no = Evaluation(Status.CONTRADICTED, "Cue not seen.", ("media",))
        frame = {"role": "frame", "point": {"pts": 40}}
        first = ({"stage": "verification", "evidence": {"f1": frame}}, {"witnesses": ["f1"]}, yes)
        second = ({"stage": "recovery", "evidence": {"f2": frame}}, {"witnesses": ["f2"]}, yes)
        absent = ({"stage": "native"}, {"verdict": "absent"}, no)
        self.assertEqual(resolve_video_absence([first, second, absent], ("media",)).status, Status.SATISFIED)
        self.assertIsNone(resolve_video_absence([first, absent], ("media",)))
        self.assertIsNone(resolve_video_absence([first, second, (absent[0], {"verdict": "contrary"}, no)], ("media",)))

    def test_independent_audit_does_not_receive_the_solver_verdict(self):
        class Calls:
            def run(self, record, task, prompt, context, assets, schema, validate):
                self.context = context
                return validate({"checks": [{"id": "scope/ad/c", "judgement": "insufficient",
                                              "finding": "The only proof is too broad."}]})
        calls = Calls()
        proof = {"step": "creative_conditions", "scope_id": "scope", "ad_id": "ad",
                 "authority_confirmed": True, "interpretation": {"conditions": [{
                     "id": "c", "medium": "package", "test": "semantic", "expected": "technical tutorial"}]},
                 "conditions": {"c": {"status": "SATISFIED"}}, "source_ids": ["record"], "windows": []}
        pending, receipts = SemanticReviewer(None, calls).review({"case_id": "test"}, [proof])
        self.assertNotIn("SATISFIED", str(calls.context))
        self.assertIn("too broad", pending[0])
        self.assertEqual(receipts[0]["step"], "independent_semantic_judgment")
