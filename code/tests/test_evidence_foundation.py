"""Regressions for documented source, audit, assignment and cohort traps."""

from copy import deepcopy
from fractions import Fraction
import unittest

from evaluation.historical import attach, audit_assignment, check_case
from evidence import AmbiguousSnapshot, DATASET, Evidence, assignment_basis, latest_snapshot
from main import read_requests
from historical import solve
from metrics import report_status
from requirements import ReportDefinition, ReportStage, Requirements


class EvidenceFoundation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ids = ["case_164", "case_642", "case_107", "case_219", "case_82", "case_382", "case_429"]
        cls.requests = {row["case_id"]: row for row in read_requests(DATASET / "marketing_requests.csv", ids)}
        cls.db = attach(DATASET)
        cls.addClassCleanup(cls.db.close)

    def audited(self, case_id):
        row = self.requests[case_id]
        plan, trace = solve(row)
        self.assertEqual(check_case(self.db, row, plan, trace), [])
        return plan, trace

    def test_signed_reconciliation_before_latest_revision(self):
        row = self.requests["case_164"]
        definition = Requirements.from_request(row).outcome
        self.assertEqual(definition.window_hours, 168)
        plan, trace = self.audited("case_164")
        candidate = next(metric for metric in plan["decision_metrics_json"] if metric["delivery_ids"] == ["delivery_923"])
        self.assertEqual(candidate["qualifying_outcomes"], 23)
        cited = {item["source_id"] for item in plan["evidence_refs_json"]}
        self.assertIn("outcome-report_1879", cited)
        self.assertNotIn("outcome-report_5212", cited)
        self.assertNotIn("outcome-report_1882", cited)
        wrong = deepcopy(plan)
        wrong["evidence_refs_json"].append({"source_id": "outcome-report_5212", "detail": "Operational count as confirmation."})
        self.assertTrue(any("future or missing evidence" in error for error in check_case(self.db, row, wrong, trace)))

    def test_fixed_partial_audit_bounds_are_separate_from_settled_rate(self):
        row = self.requests["case_642"]
        plan, _ = self.audited("case_642")
        bounded, = [metric["secondary"] for metric in plan["decision_metrics_json"]
                    if metric["secondary"]["status"] == "partial_window"]
        self.assertEqual((bounded["value"], bounded["best_case_pct"], bounded["worst_case_pct"]),
                         (None, 0, 2))
        self.assertEqual((bounded["denominator"], bounded["adjudicated"], bounded["additional_events_allowed"]),
                         (100, 98, 2))
        self.assertTrue(bounded["meets_limit"])
        revised = dict(row, question=row["question"].replace("0 misroutes", "1 misroute"))
        reconsidered, trace = solve(revised)
        self.assertEqual(check_case(self.db, revised, reconsidered, trace), [])
        now = next(metric["secondary"] for metric in reconsidered["decision_metrics_json"]
                   if metric["secondary"]["status"] == "partial_window")
        self.assertEqual(now["worst_case_pct"], 3)
        self.assertFalse(now["meets_limit"])

    def test_independent_disjoint_batches_reconstruct_one_arm_and_one_placement(self):
        plan, trace = self.audited("case_107")
        treated = next(metric for metric in plan["decision_metrics_json"] if len(metric["delivery_ids"]) == 2)
        self.assertEqual(treated["delivery_ids"], ["delivery_574", "delivery_575"])
        self.assertEqual((treated["spend_usd"], treated["qualifying_outcomes"]), (582.48, 168))
        self.assertEqual((treated["secondary"]["numerator"], treated["secondary"]["denominator"]), (80, 936))
        comparison, = plan["comparisons_json"]
        self.assertIn(treated["delivery_ids"], [arm["delivery_ids"] for arm in comparison["arm_results"]])
        self.assertEqual(sum(event["step"] == "cohort_aggregation" for event in trace), 1)
        bad = deepcopy(plan)
        bad["comparisons_json"][0]["creative_attribution"] = "verified"
        self.assertIn("Unsupported creative causal attribution",
                      check_case(self.db, self.requests["case_107"], bad, trace))
        bad["comparisons_json"][0]["held_fixed"].append("video opening")
        self.assertIn("Comparison reports unsupported fixed creative conditions",
                      check_case(self.db, self.requests["case_107"], bad, trace))

    def test_refill_never_inherits_the_matched_arm_claim(self):
        plan, trace = self.audited("case_219")
        self.assertEqual(plan["comparisons_json"], [])
        self.assertEqual(plan["allocations_json"], [])
        self.assertFalse(any(event["step"] == "cohort_aggregation" for event in trace))

    def test_shared_limit_applies_once_across_variants_with_dated_versions(self):
        plan, trace = self.audited("case_82")
        event, = [row for row in trace if row["step"] == "shared_spend_limit"]
        self.assertEqual(event["amount_usd"], 110)
        self.assertEqual(sum(allocation["allocation_usd"] for allocation in plan["allocations_json"]), 110)
        self.assertEqual(plan["unallocated_budget_usd"], 15)

    def test_separate_zero_gate_and_first_attempt_floor_both_apply(self):
        eligible, _ = self.audited("case_382")
        passing = [m for m in eligible["decision_metrics_json"] if m["secondary"]["meets_limit"]]
        self.assertEqual(len(passing), 1)
        separate, = passing[0]["additional_secondary"]
        self.assertEqual((separate["numerator"], separate["value"], separate["meets_limit"]), (0, 0, True))
        held, _ = self.audited("case_429")
        self.assertEqual(held["allocations_json"], [])
        self.assertTrue(all(m["additional_secondary"][0]["meets_limit"] is True for m in held["decision_metrics_json"]))

    def test_random_word_does_not_establish_random_assignment(self):
        valid = {"assignment_method": "The control group was drawn at random."}
        for note in (
            "Group was not randomized.",
            "A nonrandomized cohort.",
            "Subjects were not randomly assigned.",
            "Subjects weren’t randomly assigned.",
            "Random assignment was not used.",
            "There is no evidence of random assignment.",
            "A random planning sample informed targeting.",
            "Automatically replenished by audience expansion after random assignment.",
        ):
            with self.subTest(note=note):
                links = (valid, {"assignment_method": note})
                self.assertIsNone(assignment_basis(links))
                self.assertIsNone(audit_assignment(links))
        links = (valid, {"assignment_method": "The second arm received a randomized share."})
        self.assertEqual(assignment_basis(links), "recorded random assignment")
        self.assertEqual(audit_assignment(links), "recorded random assignment")

    def test_partial_observation_window_is_not_a_full_funnel_count(self):
        with Evidence(DATASET, "window-test") as source:
            partial = source.outcome("delivery_717", ReportDefinition("landing_page_session", ReportStage.FUNNEL),
                                     "2026-01-23")
            full = source.outcome("delivery_717", ReportDefinition("landing_page_session", ReportStage.FUNNEL, window_hours=48),
                                  "2026-01-23")
            observed = source.outcome("delivery_717", ReportDefinition("landing_page_session", ReportStage.FUNNEL, window_hours=30),
                                      "2026-01-23")
        self.assertEqual(partial["report_id"], "outcome-report_1491")
        self.assertEqual(report_status(partial, "count"), "partial_window")
        self.assertIsNone(full)
        self.assertEqual(observed["report_id"], partial["report_id"])

    def test_duplicate_identical_snapshot_deduplicates_but_conflicting_tie_fails(self):
        snapshot = {"reported_on": "2026-01-20", "count": 3}
        self.assertEqual(latest_snapshot([snapshot, dict(snapshot)], "2026-01-20"), snapshot)
        with self.assertRaises(AmbiguousSnapshot):
            latest_snapshot([snapshot, dict(snapshot, count=9)], "2026-01-20")

    def test_inclusive_thresholds_stay_exact_on_either_side(self):
        guard = Requirements.from_request(self.requests["case_642"]).guardrail
        self.assertTrue(guard.check(Fraction(2)))
        self.assertFalse(guard.check(Fraction(2) + Fraction(1, 10**15)))
        floor = type(guard)(guard.metric, ">=", Fraction(2))
        self.assertTrue(floor.check(Fraction(2)))
        self.assertFalse(floor.check(Fraction(2) - Fraction(1, 10**15)))
