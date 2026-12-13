"""Counterfactuals and an end-to-end synthetic release fixture."""

from contextlib import closing, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from conditions import Evaluation, Status
from evaluation.run import evaluate as audit_run, independent_clearance
from main import HEADER, solve
from production import prompts
from production.gemini import ModelCalls, ModelError
from production.media import MediaViews
from production.provider import EvidenceProvider, match_reading
from production.rules import Condition, Medium, Test, evaluate, record_test, validate_program
from production.run import cli
from prepare_media import ffmpeg_run


CASE, BRAND, AD, SCOPE = "tide-case", "Tideglass Instruments", "tide-toy", "retail-scope"
GOOD = "A full-sized blue triangle makes this Tideglass dial easy to spot."
BAD = "The Tideglass dial uses a solid orange crescent."
AUTHORITY = "Release the Tideglass placement only if the caption describes a blue triangle."
VARIANT = "The placement can be booked on the proviso that the text depicts a blue triangle."


def program(source=AUTHORITY, *, permission=True, conditions=None, nodes=None, root="cue"):
    return {"authorities": [{"source": CASE, "anchor": source,
                             "mode": "permission" if permission else "requirement",
                             "root": root, "explanation": "Terms on the proposed placement."}],
            "conditions": conditions or [leaf(source)], "nodes": nodes or [],
            "render": {"source": "", "anchor": "", "top_percent": ""}}


def leaf(source, **fields):
    return {"id": "cue", "source": CASE, "anchor": source, "medium": "copy", "test": "semantic",
            "subject": "caption", "expected": "a blue triangle", "op": "", "amount": "", "unit": "", **fields}


class FixtureGemini:
    """Supply deterministic witness readings and exercise the real provider transport contract."""
    def __init__(self, *, conflict=False, recover=False):
        self.conflict = conflict
        self.recover = recover
        self.observations = 0
        self.calls = []

    def generate(self, model, prompt, context, assets, schema, thinking):
        self.calls.append(model)
        if self.recover:
            self.recover = False
            raise ModelError("retryable", 503)
        if prompt == prompts.COMPILE:
            payload = program(context["sources"][CASE])
        elif prompt == prompts.AUTHORITY:
            payload = {"faithful": True, "concern": ""}
        else:
            self.observations += 1
            copy = context["catalog"]["copy"]
            good = "blue triangle" in copy
            if self.conflict and self.observations == 2:
                good = not good
            payload = {"faithful": True, "concern": "", "suggestions": [],
                       "observations": [{"id": "cue", "verdict": "present" if good else "contrary",
                                         "detail": copy, "quote": copy, "witnesses": ["copy"], "points_ms": []}]}
        return json.dumps(payload), {"promptTokenCount": 22, "candidatesTokenCount": 12, "thoughtsTokenCount": 3}, "STOP"


def fixture_provider(transport=None):
    models = {name: (("fixture-model", "LOW"), ("fixture-fallback", "LOW"))
              for name in ("reasoning", "native", "verification")}
    return EvidenceProvider(ModelCalls(transport or FixtureGemini(), models, delay=lambda _: None),
                            MediaViews("ffmpeg", None))


def synthetic_dataset(path, copy, question=AUTHORITY):
    path.mkdir()
    (path / "campaign_briefs").mkdir()
    (path / "campaign_briefs" / "tide.md").write_text(
        f"# {BRAND}\n\n`tide-campaign`. Optimize fulfilled dial orders within the return rate.", encoding="utf-8")
    (path / "media").mkdir()
    tables = {
        "ads": ("ad_id, campaign_id, ad_copy, cta, media_path, ad_source, brand",
                [(AD, "tide-campaign", copy, "See the dial", "", "campaign", BRAND)]),
        "case_scopes": ("scope_id, case_id, country, region, audience, platform, channel, device, os, language, "
                        "age_band, eligible, max_spend_usd",
                        [(SCOPE, CASE, "FI", "Turku", "Dial buyers", "retail", "web", None, None, "fi", None, 1, 140)]),
        "delivery_report": ("delivery_id, scope_id, delivery_date, impressions, clicks, interactions, video_starts, "
                            "spend_usd, ad_id", [("delivery_901", SCOPE, "2026-02-01", 1000, 110, 22, 0, 140, AD)]),
        "ad_limits": ("limit_id, scope_id, ad_id, max_spend_usd, remaining_capacity, effective_on, reported_on, reason",
                      []),
        "outcome_reports": ("report_id, delivery_id, event, stage, count, reported_on, settles_on, measurement_definition",
                            [("outcome-report_901", "delivery_901", "fulfilled_dial_order", "outcome", 20,
                              "2026-02-02", None, "Fulfilled dial orders"),
                             ("outcome-report_902", "delivery_901", "fulfilled_dial_order", "outcome", 120,
                              "2026-03-02", None, "Fulfilled dial orders")]),
        "secondary_reports": ("report_id, delivery_id, metric, numerator, denominator, window_days, reported_on, settles_on",
                              [("secondary-report_901", "delivery_901", "return_rate", 1, 20, 7, "2026-02-08", None)]),
        "ab_tests": ("comparison_id, arm_id, delivery_id, assignment_method, changed_element, held_fixed, reported_on", []),
        "video_segment_metrics": ("segment_report_id, delivery_id, segment_start_ms, segment_end_ms, playbacks_at_start, "
                                  "playbacks_at_end, cta_clicks, reported_on", []),
    }
    for table, (columns, rows) in tables.items():
        with closing(sqlite3.connect(path / f"{table}.sqlite")) as db, db:
            db.execute(f"CREATE TABLE {table} ({columns})")
            if rows:
                db.executemany(f"INSERT INTO {table} VALUES ({','.join('?' for _ in rows[0])})", rows)
    request = {
        "case_id": CASE, "campaign_id": "tide-campaign", "question": question, "as_of": "2026-02-12",
        "decision_deadline": "2026-02-13", "budget_usd": "120", "objective": "cost_per_outcome",
        "success_event": "fulfilled_dial_order", "outcome_value_usd": "", "incentive_cost_usd": "",
        "secondary_metric": "return_rate", "secondary_operator": "<=", "secondary_limit_pct": "8",
    }
    import csv
    with (path / "marketing_requests.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(request), lineterminator="\n")
        writer.writeheader()
        writer.writerow(request)
    (path / "output.csv").write_text(",".join(HEADER) + "\n", encoding="utf-8", newline="\n")
    return request


class ProductionRules(TestCase):
    def test_permission_cannot_be_encoded_as_optional(self):
        raw = program(conditions=[leaf(AUTHORITY), leaf(AUTHORITY, id="second")],
                      nodes=[{"id": "gate", "op": "if", "children": ["cue", "second"]}], root="gate")
        with self.assertRaisesRegex(ValueError, "Permission gates"):
            validate_program(raw, {CASE: AUTHORITY})
        with self.assertRaisesRegex(ValueError, "Permission encoded as optional"):
            independent_clearance(raw, {"cue": {"status": "CONTRADICTED"}, "second": {"status": "SATISFIED"}})

    def test_unknown_guard_remains_unknown_through_negation_and_exception(self):
        predicates = {"permission": Evaluation(Status.UNKNOWN, "Missing evidence"),
                      "rule": Evaluation(Status.SATISFIED, "Good condition")}
        output = evaluate([{"unless": [{"not": ["permission"]}, "rule"]}], predicates, [])
        self.assertEqual(output.status, Status.UNKNOWN)
        predicates["permission"] = Evaluation(Status.CONTRADICTED, "Condition absent")
        output = evaluate([{"all": ["permission", "rule"]}], predicates, [])
        self.assertEqual(output.status, Status.CONTRADICTED)
        incorrectly_contingent = evaluate([{"if": ["permission", "rule"]}], predicates, [])
        self.assertEqual(incorrectly_contingent.status, Status.UNKNOWN)

    def test_duration_values_move_with_the_served_window(self):
        source = "Deliver a cut shorter than 4.5 seconds."
        leaf_fields = leaf(source, medium="record", test="duration", op="<", amount="4.5", unit="seconds")
        conditions, _, _, _ = validate_program(program(source, conditions=[leaf_fields]), {CASE: source})
        cue = conditions["cue"]
        self.assertEqual(record_test(cue, (), ((1800, 6299),), ()).status, Status.SATISFIED)
        self.assertEqual(record_test(cue, (), ((8200, 12700),), ()).status, Status.CONTRADICTED)
        self.assertEqual(record_test(cue, (), (), ()).status, Status.UNKNOWN)

    def test_before_needs_two_ordered_original_points_from_this_view(self):
        cue = Condition("cue", CASE, "Dial before crest", Medium.VIDEO, Test.BEFORE, "dial", "crest", "", "", "")
        manifest = {"f1": {"role": "frame", "source": "media/synthetic.mp4", "original_ms": 5500, "interval": None},
                    "f2": {"role": "frame", "source": "media/synthetic.mp4", "original_ms": 5700, "interval": None}}
        note = {"verdict": "present", "detail": "Dial then crest", "quote": "", "witnesses": ["f1", "f2"],
                "points_ms": [5500, 5700]}
        valid = match_reading(cue, note, manifest, {}, ((5400, 5900),), ("media/synthetic.mp4",))
        self.assertEqual(valid.status, Status.SATISFIED)
        clip = {"clip": {"role": "video", "source": "media/synthetic.mp4", "interval": (5400, 5900),
                         "original_ms": None}}
        local_points = {**note, "witnesses": ["clip"], "points_ms": [100, 300]}
        result = match_reading(cue, local_points, clip, {}, ((5400, 5900),), ("media/synthetic.mp4",))
        self.assertEqual(result.status, Status.SATISFIED)
        self.assertIn("5500 ms, 5700 ms", result.reason)
        for points in ([100, 300], [5700, 5500], [5500, 5600]):
            result = match_reading(cue, {**note, "points_ms": points}, manifest, {}, ((5400, 5900),),
                                   ("media/synthetic.mp4",))
            self.assertEqual(result.status, Status.UNKNOWN)

    def test_visual_negation_rejects_absence_in_sampled_or_incomplete_frames(self):
        cue = Condition("cue", CASE, "Forbidden crescent", Medium.VIDEO, Test.SEMANTIC, "badge", "crescent", "", "", "")
        manifest = {"f1": {"role": "frame", "source": "media/new.mp4", "original_ms": 1200, "interval": None,
                           "complete": False}}
        note = {"verdict": "absent", "detail": "No crescent in this frame.", "quote": "", "witnesses": ["f1"],
                "points_ms": [1200]}
        result = match_reading(cue, note, manifest, {}, ((1000, 1500),), ("media/new.mp4",))
        self.assertEqual(result.status, Status.UNKNOWN)

    def test_linked_package_cannot_be_rejected_by_the_still_alone(self):
        cue = Condition("cue", CASE, "show how it works", Medium.PACKAGE, Test.SEMANTIC,
                        "shipped package", "first setup steps", "", "", "")
        image = {"role": "image", "source": "media/novel.png", "complete": True}
        catalog = {Medium.COPY: ("Plug in the dial, then align it to zero.", AD), Medium.CTA: ("Start", AD)}
        negative = {"verdict": "absent", "detail": "No instructions printed in image.", "quote": "",
                    "witnesses": ["image1"], "points_ms": []}
        result = match_reading(cue, negative, {"image1": image}, catalog, (), ("media/novel.png",))
        self.assertEqual(result.status, Status.UNKNOWN)
        positive = {**negative, "verdict": "present", "witnesses": ["image1", "copy", "cta"],
                    "detail": "Catalog copy explains setup and the attached dial is the device it describes."}
        result = match_reading(cue, positive, {"image1": image}, catalog, (), ("media/novel.png",))
        self.assertEqual(result.status, Status.SATISFIED)
        mislabeled = {**positive, "witnesses": ["image1"], "quote": "Plug in the dial, then align it to zero."}
        result = match_reading(cue, mislabeled, {"image1": image}, catalog, (), ("media/novel.png",))
        self.assertEqual(result.refs, (CASE, AD, "media/novel.png"))

    def test_semantic_certification_can_only_narrow_supported_claims(self):
        class Confirm:
            def run(self, record, task, prompt, context, assets, schema, validate, **kwargs):
                return validate({"checks": [{"id": "cue", "supported": False,
                                             "reason": "A cost example does not establish the installation process."}]})

        cue = Condition("cue", CASE, "installation process", Medium.PACKAGE, Test.SEMANTIC,
                        "guide", "installation process", "", "", "")
        values = {"cue": Evaluation(Status.SATISFIED, "Shows an installation cost.", (CASE,))}
        EvidenceProvider(Confirm(), None).certify(lambda *args, **kwargs: None, ["cue"], [cue], values, [], [])
        self.assertEqual(values["cue"].status, Status.UNKNOWN)
        self.assertIn("cost example", values["cue"].reason)


class ProductionIntegration(TestCase):
    def test_native_clip_and_isolated_audio_share_the_shifted_window(self):
        executable = os.getenv("PHASE4B6_TEST_FFMPEG")
        if not executable:
            self.skipTest("Set PHASE4B6_TEST_FFMPEG to exercise the local media integration")
        with TemporaryDirectory() as temp:
            dataset = Path(temp)
            media = dataset / "media"
            media.mkdir()
            path = media / "previously-unseen.mp4"
            ffmpeg_run(executable, ["-f", "lavfi", "-i", "color=blue:size=96x64:rate=25:duration=2",
                                    "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
                                    "-c:v", "mpeg4", "-pix_fmt", "yuv420p", "-c:a", "aac",
                                    "-shortest", str(path)])
            window = (("media/previously-unseen.mp4",), ((600, 1400),))
            tools = MediaViews(executable, None)
            source = SimpleNamespace(dataset=dataset)
            with (patch("production.media.read_ocr_frames",
                        side_effect=lambda paths, _: [{"status": "empty", "text": ""} for _ in paths]),
                  tools.review(source, *window, None, audio=True, video=True) as review):
                self.assertEqual(review.issues, [])
                self.assertEqual(review.first[0].interval, (600, 1400))
                self.assertEqual(review.second[0].interval, (600, 1400))
                self.assertEqual(review.second[0].role, "audio")
                frames = [asset.describe() for asset in review.verification([920]) if asset.role == "frame"]
                self.assertTrue(any(frame["original_ms"] == 920 for frame in frames))
                self.assertTrue(all(600 <= frame["original_ms"] < 1400 for frame in frames))

    def test_paraphrase_permission_and_changed_creative(self):
        for body, expected in ((GOOD, 120), (BAD, 0)):
            with self.subTest(body=body), TemporaryDirectory() as temp:
                path = Path(temp) / "dataset"
                row = synthetic_dataset(path, body, question=VARIANT)
                plan, trace = solve(row, path, evidence_provider=fixture_provider())
                self.assertEqual(sum(a["allocation_usd"] for a in plan["allocations_json"]), expected)
                self.assertEqual(plan["unallocated_budget_usd"], 120 - expected)
                self.assertEqual(plan["decision_metrics_json"][0]["qualifying_outcomes"], 20)
                statuses = [e["category"] for e in trace if e["step"] == "placement_authorization"]
                self.assertEqual(statuses, ["verified" if expected else "genuinely_ineligible"])

    def test_two_conflicting_witnesses_hold_funding(self):
        with TemporaryDirectory() as temp:
            dataset = Path(temp) / "dataset"
            row = synthetic_dataset(dataset, GOOD)
            plan, trace = solve(row, dataset, evidence_provider=fixture_provider(FixtureGemini(conflict=True)))
            self.assertEqual(plan["allocations_json"], [])
            self.assertEqual([e["category"] for e in trace if e["step"] == "placement_authorization"], ["contradiction"])

    def test_cli_recovers_a_transient_failure_and_evaluator_checks_lineage(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            dataset, output, evidence = root / "dataset", root / "output.csv", root / "evaluation"
            synthetic_dataset(dataset, GOOD)
            provider = fixture_provider(FixtureGemini(recover=True))
            args = ["main.py", "--dataset", str(dataset), "--output", str(output), "--evaluation", str(evidence)]
            with (patch.dict(os.environ, {"GEMINI_API_KEY": "synthetic-only", "OPENAI_API_KEY": "synthetic-only"}),
                  patch("sys.argv", args), patch("production.run.live_provider", return_value=provider),
                  redirect_stdout(StringIO())):
                cli(solve, dataset)
            verdicts = audit_run(dataset, dataset / "marketing_requests.csv", output, evidence)
            self.assertEqual(verdicts, {"PASS": 1})
            self.assertIn("fixture-fallback", (evidence / "usage_report.md").read_text(encoding="utf-8"))
            trace = [json.loads(line) for line in (evidence / "trace.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertIn("retryable", {e.get("status") for e in trace if e["step"] == "model_call"})
            output.write_bytes(output.read_bytes().replace(b"120", b"119", 1))
            with self.assertRaisesRegex(ValueError, "recorded run"):
                audit_run(dataset, dataset / "marketing_requests.csv", output, evidence)
