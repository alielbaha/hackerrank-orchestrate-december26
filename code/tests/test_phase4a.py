"""Independent release checks and adversarial tests for the documentary resolvers."""

from contextlib import closing
from copy import deepcopy
import csv
from decimal import Decimal
from fractions import Fraction
import io
from types import SimpleNamespace
import unittest

from bookings import block_sensitivity
from evaluation.historical import attach, check_case
from evaluation.semantic import audit_scored_plan
from evidence import DATASET, assignment_basis
from experiments import parse_slots
from main import solve, write_plan_rows
from requirements import BookingConstraints, EconomicTerms, Objective, ReportDefinition, ReportSource, Requirements
from historical_authorization import catalog_gate
from semantic import language_of_copy, zero_followup


class Phase4Release(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with (DATASET / "marketing_requests.csv").open(encoding="utf-8-sig", newline="") as file:
            cls.rows = {row["case_id"]: row for row in csv.DictReader(file)}

    def released(self, case_id):
        row = self.rows[case_id]
        plan, trace = solve(row, reviewed_media=False)
        with closing(attach(DATASET)) as db:
            self.assertEqual(audit_scored_plan(db, row, plan, trace), [])
        return plan, trace

    def test_primary_revision_and_secondary_audit_are_bound_independently(self):
        for case, expected in (("case_431", ([55, 75], [(108, 126), (96, 122)], "ad_24")),
                               ("case_349", ([126, 90], [(93, 120), (104, 130)], "ad_25"))):
            with self.subTest(case=case), closing(attach(DATASET)) as db:
                row = self.rows[case]
                req = Requirements.from_request(row)
                self.assertIsNone(req.outcome.source)
                plan, trace = self.released(case)
                self.assertEqual([m["qualifying_outcomes"] for m in plan["decision_metrics_json"]], expected[0])
                self.assertEqual([(m["secondary"]["numerator"], m["secondary"]["denominator"])
                                  for m in plan["decision_metrics_json"]], expected[1])
                self.assertEqual([(x["ad_variant_id"], x["allocation_usd"]) for x in plan["allocations_json"]],
                                 [(expected[2], 140)])
                self.assertEqual(check_case(db, row, plan, trace), [])
        self.assertEqual(Requirements.from_request(self.rows["case_164"]).outcome.source, ReportSource.SIGNED)

    def test_explicit_primary_audit_still_honored_when_a_secondary_audit_is_also_mentioned(self):
        row = self.rows["case_431"] | {
            "question": "The signed US audience audit sets the floor. For the primary qualifying count use the "
                        "signed download audit. Count each confirmed delivery once."
        }
        req = Requirements.from_request(row)
        self.assertEqual(req.outcome.source, ReportSource.SIGNED)
        self.assertEqual(req.outcome.definition_includes, ("signed download audit",))

    def test_maximum_slot_rejects_long_playback_and_leaves_unseen_content_open(self):
        plan, trace = self.released("case_249")
        result = {e["ad_id"]: e for e in trace if e["step"] == "placement_authorization"}
        self.assertEqual(result["ad_193"]["status"], "failed")
        self.assertIn("Observed playback exceeds", result["ad_193"]["detail"])
        self.assertEqual(result["ad_192"]["status"], "unresolved")
        self.assertFalse(plan["allocations_json"])
        self.assertTrue(any(m["observed_playback"] for m in plan["decision_metrics_json"]))

    def test_caption_only_scope_uses_catalog_and_rejects_the_attached_video(self):
        plan, trace = self.released("case_570")
        self.assertEqual([a["ad_variant_id"] for a in plan["allocations_json"]], ["ad_12"])
        self.assertEqual({e["ad_id"]: e["status"] for e in trace if e["step"] == "placement_authorization"},
                         {"ad_12": "verified", "ad_13": "failed"})
        item = SimpleNamespace(ad={"ad_copy": "Choose a pickup time in the app", "cta": "Install Now",
                                   "media_path": "media/looks-like-an-empty-slot.jpg"})
        note = "Caption-only placement. Show the pickup-time promise in copy with Install Now and send no attached image or video."
        self.assertEqual(catalog_gate(item, note)[0], "failed")
        item.ad.update(media_path="", cta="Learn More")
        self.assertEqual(catalog_gate(item, note)[0], "failed")

    def test_known_still_fact_is_reusable_without_promoting_a_guardrail_failure(self):
        plan, trace = self.released("case_101")
        self.assertEqual([r["ad_variant_id"] for r in plan["allocations_json"]], ["ad_102"])
        self.assertTrue(any(e["step"] == "inspect_still" for e in trace))
        blocked, trace = self.released("case_513")
        self.assertFalse(blocked["allocations_json"])
        self.assertEqual(next(e["state"] for e in trace if e["step"] == "obligations"), "legitimate_no_spend")
        self.assertTrue(any(e["status"] == "unresolved" for e in trace if e["step"] == "placement_authorization"))

    def test_crop_is_explicit_and_does_not_clear_the_storefront(self):
        for case, fraction in (("case_638", 0.76), ("case_639", 1)):
            plan, trace = self.released(case)
            self.assertFalse(plan["allocations_json"])
            result = [e for e in trace if e["step"] == "placement_authorization"]
            self.assertTrue(all(e["required_render"]["visible_top_fraction"] == fraction for e in result))
            comparison, = plan["comparisons_json"]
            self.assertEqual(comparison["assignment_status"], "unresolved")
            self.assertNotIn("arm_results", comparison)
            self.assertEqual({r["copy_language"] for r in comparison["delivery_results"]}, {"en", "mr"})

    def test_cadbury_timing_changes_outcome_with_same_price_and_ledger(self):
        first, _ = self.released("case_138")
        second, _ = self.released("case_426")
        comparisons = [plan["comparisons_json"][0] for plan in (first, second)]
        self.assertEqual([plan["unallocated_budget_usd"] for plan in (first, second)], [46, 46])
        self.assertEqual([c["estimated_cost_usd"] for c in comparisons], [46, 46])
        self.assertEqual([c["estimated_result_date"] for c in comparisons], ["2026-12-13", "2026-12-14"])
        self.assertEqual([c["fits_deadline"] for c in comparisons], [True, False])

    def test_postman_slot_choice_accounts_for_enrollment_and_unpublished_revision(self):
        good, _ = self.released("case_433")
        bad, trace = self.released("case_459")
        trial = good["comparisons_json"][0]
        self.assertEqual((trial["selected_slot"], trial["estimated_cost_usd"], trial["enrollment_per_arm"]),
                         ("accelerated", 22, 16))
        trial = bad["comparisons_json"][0]
        self.assertIsNone(trial["selected_slot"])
        self.assertEqual([(opt["slot"], opt["fits_deadline"], opt["fits_enrollment"])
                          for opt in trial["slot_options"]], [("standard", False, True), ("accelerated", True, False)])
        self.assertNotIn("ad-limit_702", {ref["source_id"] for ref in bad["evidence_refs_json"]})
        mutated = deepcopy(bad)
        mutated["comparisons_json"][0]["slot_options"][1]["fits_enrollment"] = True
        with closing(attach(DATASET)) as db:
            self.assertIn("Test enrollment exceeds the eligible roster",
                          audit_scored_plan(db, self.rows["case_459"], mutated, trace))

    def test_peer_proxy_matches_only_with_same_definition_and_window(self):
        for case, expected in (("case_193", True), ("case_190", False), ("case_68", False), ("case_384", True)):
            plan, _ = self.released(case)
            bench = plan["decision_metrics_json"][0]["benchmark"]
            self.assertEqual(bench["engagement_comparable"], expected)
            self.assertFalse(bench["qualifying_outcome_comparable"])
            self.assertTrue(plan["allocations_json"])

    def test_revised_multi_delivery_count_and_rate_are_weighted(self):
        plan, trace = self.released("case_161")
        comparison, = plan["comparisons_json"]
        challenger = next(arm for arm in comparison["arm_results"] if len(arm["delivery_ids"]) == 2)
        self.assertEqual((challenger["qualifying_outcomes"], challenger["secondary"]["numerator"],
                          challenger["secondary"]["denominator"]), (113, 57, 545))
        self.assertEqual(Decimal(str(challenger["spend_usd"])), Decimal("638.85"))
        self.assertFalse(challenger["secondary"]["meets_limit"])
        self.assertEqual([allocation["ad_variant_id"] for allocation in plan["allocations_json"]], ["ad_92"])

    def test_translation_only_and_translation_with_button_change(self):
        for case, attribution, varied in (("case_640", "isolated", ["copy language"]),
                                          ("case_641", "whole_variants", ["copy language", "CTA label"])):
            plan, _ = self.released(case)
            comparison, = plan["comparisons_json"]
            self.assertEqual(comparison["creative_attribution"], attribution)
            self.assertEqual(comparison["varied"], varied)
            self.assertEqual({entry["audience_locale"] for entry in comparison["language_metadata"].values()},
                             {"te-IN"})
        self.assertIsNone(language_of_copy("Oferta"))
        self.assertEqual(language_of_copy("ఫ్లిప్‌కార్ట్‌లో కొత్తవారా?"), "te")

    def test_funnel_reconciliation_serializes_in_the_normal_output_shape(self):
        plan, _ = self.released("case_65")
        stats = plan["decision_metrics_json"][0]["requested_breakdown"]
        self.assertTrue(stats["funnel_reports"])
        self.assertTrue(all(x["delivery_id"] in stats["delivery_ids"] for x in stats["funnel_reports"]))
        output = io.StringIO()
        write_plan_rows(output, [plan])
        rows = csv.DictReader(io.StringIO(output.getvalue()))
        with (DATASET / "output.csv").open(encoding="utf-8-sig", newline="") as header:
            self.assertEqual(rows.fieldnames, next(csv.reader(header)))
        self.assertEqual(next(rows)["case_id"], plan["case_id"])


class AdversarialDocumentaryRules(unittest.TestCase):
    def test_nonpositive_daily_capacity_and_incomplete_reporting_lag_are_rejected(self):
        quote = ("Start June 2. Media is $20 per arm with no setup charge. The slot takes 11 unique eligible "
                 "people per arm, with 14 available per arm and room to assign 6 per arm each day. "
                 "Allow two days after delivery for review.").casefold()
        slot, = parse_slots(quote, "2026-06-01")
        self.assertEqual(slot.evaluate(Fraction(40), None)["estimated_result_date"], "2026-06-06")
        self.assertEqual(parse_slots(quote.replace("6 per arm each day", "0 per arm each day"), "2026-06-01"), ())
        self.assertEqual(parse_slots(quote.replace("Allow two days after delivery for review.".lower(), ""),
                                     "2026-06-01"), ())
        self.assertEqual(parse_slots(quote, "2026-06-03"), ())

    def test_randomized_multiple_deliveries_do_not_prove_independence(self):
        links = [{"assignment_method": "Each subject was randomly assigned", "held_fixed": "Roster"}] * 3
        self.assertIsNone(assignment_basis(links))
        lhs = {"assignment_method": "At random"}
        rhs = {"assignment_method": "Random assignment was not used"}
        self.assertIsNone(assignment_basis([lhs, rhs]))

    def test_zero_trigger_rejects_missing_and_positive_counts(self):
        def req():
            return SimpleNamespace(case_id="test", question="Recommend a follow-up creative test for ad_9 only if "
                                   "the current cohort has a settled count of zero.", outcome=ReportDefinition("result"),
                                   guardrail=SimpleNamespace(display_name="return rate", operator="<=", limit=Fraction(8)),
                                   objective=Objective.COST_PER_OUTCOME)
        source = SimpleNamespace(record=lambda *args, **kwargs: None)
        for count, status in ((None, "unavailable"), (1, "failed"), (0, "verified")):
            item = SimpleNamespace(key=("scope", "ad_9"), needs_cohort_review=False, count=count,
                                   outcome={"report_id": "signed-report"})
            ob, comparison = zero_followup(source, req(), [item])
            self.assertEqual(ob.status, status)
            self.assertEqual(bool(comparison), count == 0)
        ob, comparison = zero_followup(source, req(), [item, item])
        self.assertEqual((ob.status, comparison), ("unavailable", None))

    def test_block_semantics_remain_open_if_highest_rate_requires_splitting(self):
        req = SimpleNamespace(question="We can run one more $100 block.", budget=Fraction(100),
                              objective=Objective.NET_VALUE, booking=BookingConstraints(), shared_limits=())
        terms = SimpleNamespace(unit=EconomicTerms(Fraction(12)), quote=None)
        items = []
        for ad, count, cap in (("a", 100, 60), ("b", 50, 100)):
            items.append(SimpleNamespace(key=("s", ad), req=req, spend=Fraction(100), count=count,
                                         eligibility=SimpleNamespace(blockers=(), cap=Fraction(cap)),
                                         scope={"max_spend_usd": 100}, economic_terms=terms))
        ledger = [{"ad_variant_id": ad, "scope": {"scope_id": "s"}, "allocation_usd": amount}
                  for ad, amount in (("a", 60), ("b", 40))]
        source = SimpleNamespace(record=lambda *args, **kwargs: None)
        self.assertFalse(block_sensitivity(source, items, req, ledger))


if __name__ == "__main__":
    unittest.main()
