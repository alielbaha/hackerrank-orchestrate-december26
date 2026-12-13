"""Phase 2 integration, Phase 1 regressions and evaluator mutations."""

from copy import deepcopy
from fractions import Fraction
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from decision import Placement
from evaluation.historical import attach, check_case, check_economics, read_plans
from evidence import DATASET, assignment_basis, latest_snapshot
from main import fixture_inputs, read_requests, solve_fixture, write_csv
from historical import solve
from metrics import report_status
from requirements import Requirements


class Phase2(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = attach(DATASET)
        cls.addClassCleanup(cls.db.close)
        cls.requests = {
            row["case_id"]: row for row in read_requests(
                DATASET / "sample_marketing_requests.csv", ["case_06", "case_32"],
            )
        }
        cls.plans = {cid: solve(row) for cid, row in cls.requests.items()}
        fixture_path = Path(__file__).resolve().parents[1] / "docs" / "discrete-economics.fixture.json"
        cls.fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
        cls.economics, cls.economics_trace = solve_fixture(**fixture_inputs(cls.fixture))

    def audit(self, case_id, plan, trace):
        return check_case(self.db, self.requests[case_id], plan, trace)

    def assert_mutation(self, case_id, mutate, message):
        plan, trace = deepcopy(self.plans[case_id])
        mutate(plan, trace)
        decision, = [event for event in trace if event["step"] == "decision"]
        decision["output"] = deepcopy(plan)
        errors = self.audit(case_id, plan, trace)
        self.assertTrue(any(message in error for error in errors), errors)

    def test_official_csv_round_trip_and_independent_verdicts(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "output.csv"
            write_csv(path, [plan for plan, _ in self.plans.values()])
            self.assertNotIn(b"\r", path.read_bytes())
            plans = read_plans(path)
            self.assertEqual(plans.keys(), self.requests.keys())
            for cid, plan in plans.items():
                self.assertEqual(self.audit(cid, plan, self.plans[cid][1]), [])

    def test_postman_pooled_downloads_forms_and_market_caps(self):
        plan, trace = self.plans["case_06"]
        self.assertEqual([(a["ad_variant_id"], a["scope"]["scope_id"], a["allocation_usd"])
                          for a in plan["allocations_json"]],
                         [("ad_27", "scope_02", 74), ("ad_27", "scope_104", 86)])
        pool, = [event for event in trace if event["step"] == "pooled_renewal"]
        self.assertEqual((pool["spend_usd"], pool["qualifying_outcomes"], pool["form_submissions"]), (105, 37, 81))
        self.assertAlmostEqual(pool["cost_per_outcome"], 105 / 37)
        self.assertAlmostEqual(pool["cost_per_form"], 105 / 81)
        self.assertEqual(plan["unallocated_budget_usd"], 0)
        self.assertIn("48 hours", plan["rationale"])

    def test_chagee_matched_arms_rollout_and_isolated_followup(self):
        plan, trace = self.plans["case_32"]
        allocation, = plan["allocations_json"]
        self.assertEqual((allocation["ad_variant_id"], allocation["allocation_usd"]), ("ad_102", 40))
        completed, proposed = plan["comparisons_json"]
        self.assertEqual([(a["arm_id"], a["spend_usd"], a["qualifying_outcomes"], a["primary"]["value"],
                           a["secondary"]["value"]) for a in completed["arm_results"]],
                         [("arm_01", 36, 18, 2, 2), ("arm_02", 36, 12, 3, 3)])
        self.assertEqual(completed["observed_difference"]["additional_qualifying_outcomes"], 6)
        self.assertEqual(completed["observed_difference"]["relative_lift_pct"], 50)
        self.assertEqual(proposed["varied"], ["cup count"])
        self.assertEqual(sum(e["step"] == "inspect_still" for e in trace), 2)

    def test_economics_matches_independently_calculated_fixture(self):
        self.assertEqual(check_economics(self.fixture, self.economics), [])
        expected = self.fixture["expected"]
        self.assertEqual(self.economics["booking"], expected["booking"])
        self.assertEqual(self.economics["unallocated_usd"], expected["unallocated_usd"])
        for option in self.economics["options"]:
            reference = expected[option["id"]]
            self.assertEqual(option["projected_whole_outcomes"], reference["projected_whole_outcomes"])
            self.assertEqual(option["net_value_usd"], float(reference["net_value_usd"]))
            self.assertEqual(option["secondary_pct"], reference["secondary_pct"])
        self.assertTrue(self.economics["options"][1]["meets_limit"])
        modified = {**self.fixture, "expected": {"booking": "A"}, "derivation": "ignored"}
        self.assertEqual(fixture_inputs(modified), fixture_inputs(self.fixture))
        self.assertEqual(solve_fixture(**fixture_inputs(modified)), (self.economics, self.economics_trace))
        self.assertNotIn('"expected"', json.dumps(self.economics_trace))

    def test_no_spend_at_zero_or_negative_contribution(self):
        fixture = deepcopy(self.fixture)
        fixture["options"][0]["gross_value_per_outcome_usd"] = "9"
        fixture["options"][1].update(historical_spend_usd=100, historical_outcomes=10,
                                    gross_value_per_outcome_usd="11")
        result, _ = solve_fixture(**fixture_inputs(fixture))
        self.assertIsNone(result["booking"])
        self.assertEqual(result["unallocated_usd"], 100)
        self.assertEqual(check_economics(fixture, result), [])

    def test_full_booking_and_inclusive_floor(self):
        fixture = deepcopy(self.fixture)
        fixture["secondary_operator"] = ">="
        fixture["options"][1]["quote_usd"] = 99
        result, _ = solve_fixture(**fixture_inputs(fixture))
        self.assertIsNone(result["booking"])
        self.assertFalse(result["options"][0]["meets_limit"])
        self.assertTrue(result["options"][1]["meets_limit"])
        self.assertFalse(result["options"][1]["eligible"])
        self.assertEqual(check_economics(fixture, result), [])

    def test_evaluator_detects_shifted_allocation_amounts(self):
        def corrupt(plan, _):
            plan["allocations_json"][0]["allocation_usd"] += 1
            plan["allocations_json"][1]["allocation_usd"] -= 1

        self.assert_mutation("case_06", corrupt, "Allocation amounts differ")

    def test_evaluator_detects_future_evidence(self):
        def corrupt(plan, _):
            plan["evidence_refs_json"].append({"source_id": "secondary-report_106", "detail": "Confirmed zero."})

        self.assert_mutation("case_06", corrupt, "future or missing evidence")

    def test_evaluator_detects_wrong_secondary_denominator(self):
        def corrupt(plan, _):
            first = plan["decision_metrics_json"][0]
            first["secondary"]["denominator"] = first["qualifying_outcomes"]

        self.assert_mutation("case_06", corrupt, "secondary numerator or denominator incorrect")

    def test_evaluator_detects_pending_as_confirmed(self):
        def corrupt(plan, _):
            pending = next(row["secondary"] for row in plan["decision_metrics_json"]
                           if row["secondary"]["status"] == "pending")
            pending.update(status="confirmed", value=0, numerator=0, meets_limit=True)

        self.assert_mutation("case_06", corrupt, "secondary status incorrect")

    def test_evaluator_detects_incorrect_flooring(self):
        result = deepcopy(self.economics)
        result["options"][0].update(projected_whole_outcomes=12, net_value_usd=10.4)
        errors = check_economics(self.fixture, result)
        self.assertIn("A incorrect flooring of projected outcomes", errors)

    def test_evaluator_detects_invalid_comparison_arms(self):
        def corrupt(plan, _):
            complete = plan["comparisons_json"][0]
            complete["arms"][1] = complete["arms"][0]
            complete["arm_results"][1]["delivery_ids"] = complete["arm_results"][0]["delivery_ids"]

        self.assert_mutation("case_32", corrupt, "Invalid comparison arms")

    def test_evaluator_detects_future_rows_in_trace(self):
        def corrupt(_, trace):
            report = self.db.execute("SELECT * FROM secondary_reports WHERE report_id='secondary-report_106'").fetchone()
            query = next(row for row in trace if row.get("table") == "secondary_reports" and row["step"] == "query")
            query["rows"].append(dict(report))

        self.assert_mutation("case_06", corrupt, "Future row in secondary_reports trace")

    def test_replacement_snapshot_does_not_sum_revisions(self):
        rows = self.db.execute("SELECT * FROM outcome_reports WHERE delivery_id='delivery_1000' AND stage='outcome'").fetchall()
        self.assertEqual(latest_snapshot(rows, "2026-08-24")["count"], 140)
        self.assertEqual(latest_snapshot(rows, "2026-08-28")["count"], 70)

    def test_matching_definition_blocks_lookalike_operational_export(self):
        rows = self.db.execute("SELECT * FROM outcome_reports WHERE delivery_id='delivery_923' AND stage='outcome'").fetchall()

        def signed(row):
            return (row["measurement_definition"] or "").startswith("Signed seven-day reconciliation")

        self.assertEqual(latest_snapshot(rows, "2026-01-29", signed)["report_id"], "outcome-report_1879")
        self.assertEqual(latest_snapshot(rows, "2026-01-30", signed)["count"], 13)

    def test_expected_settlement_is_not_confirmation_and_zero_is_measured(self):
        rows = self.db.execute("SELECT * FROM outcome_reports WHERE delivery_id='delivery_1010' AND stage='outcome'").fetchall()
        req = Requirements.from_request(self.requests["case_06"])
        for cutoff, status, count in (
            ("2026-08-15", "unavailable", None), ("2026-08-23", "pending", None), ("2026-08-24", "confirmed", 0),
        ):
            with self.subTest(cutoff=cutoff):
                row = latest_snapshot(rows, cutoff)
                item = Placement({}, {}, {"spend_usd": 63}, row, None, None, req)
                self.assertEqual(report_status(row, "count"), status)
                self.assertEqual(item.count, count)
                self.assertIsNone(item.cost)

    def test_zero_secondary_rate_missing_numerator_and_undefined_denominator(self):
        zero, missing = self.db.execute("""
            SELECT * FROM secondary_reports WHERE report_id IN ('secondary-report_435', 'secondary-report_436')
            ORDER BY report_id
        """).fetchall()
        req = Requirements.from_request(self.requests["case_06"])
        item = Placement({}, {}, {}, None, zero, None, req)
        self.assertEqual(item.rate, Fraction(0))
        item.secondary = missing
        self.assertIsNone(item.rate)
        self.assertIsNone(item.passes)
        item.secondary = {**dict(zero), "denominator": 0}
        self.assertIsNone(item.rate)

    def test_new_limit_must_be_published_and_effective_and_zero_closes(self):
        rows = self.db.execute("SELECT * FROM ad_limits WHERE scope_id='scope_1017' AND ad_id='ad_50'").fetchall()
        self.assertIsNone(latest_snapshot(rows, "2026-12-10", effective=True))
        self.assertEqual(latest_snapshot(rows, "2026-12-15", effective=True)["limit_id"], "ad-limit_428")
        closing = latest_snapshot(rows, "2026-12-17", effective=True)
        self.assertEqual((closing["limit_id"], closing["max_spend_usd"]), ("ad-limit_429", 0))
        self.assertEqual(latest_snapshot(rows, "2026-12-21", effective=True)["limit_id"], "ad-limit_430")
        future = self.db.execute("SELECT * FROM ad_limits WHERE limit_id='ad-limit_139'").fetchall()
        self.assertIsNone(latest_snapshot(future, "2026-10-07", effective=True))

    def test_partially_observed_funnel_is_incompatible_with_full_cohort(self):
        rows = self.db.execute("SELECT * FROM outcome_reports WHERE report_id='outcome-report_1491'").fetchall()
        self.assertEqual(latest_snapshot(rows, "2026-01-23")["count"], 480)
        self.assertIsNone(latest_snapshot(rows, "2026-01-23",
                                         lambda row: "only the first six hours" not in row["measurement_definition"]))

    def test_audited_disjoint_assignment_vs_refill(self):
        disjoint = self.db.execute("SELECT * FROM ab_tests WHERE comparison_id='ab-test_107'").fetchall()
        refill = self.db.execute("SELECT * FROM ab_tests WHERE comparison_id='ab-test_219'").fetchall()
        self.assertEqual(assignment_basis(disjoint), "audited disjoint roster")
        self.assertIsNone(assignment_basis(refill))


if __name__ == "__main__":
    unittest.main()
