"""Exercise the typed solver against a small independent release."""

from contextlib import closing
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
import sqlite3
from shutil import copytree
from tempfile import TemporaryDirectory
import unittest

from evaluation.historical import attach, check_case
from evidence import DATASET, Evidence
from historical import solve
from metrics import primary_metric
from requirements import (
    BookingConstraints, BookingMode, CapacityConversion, CohortCertificate, CreativeFactor, EconomicTerms,
    EligibilityGate, MatchedComparison, NumericKind, NumericOperation, Objective, ProvenPlacement, ReportDefinition,
    ReportStage, Requirements, ScopeDimension, ScopeMatch, ScopeRequirements, ValueBasis,
)


def write_table(dataset, name, columns, rows):
    with closing(sqlite3.connect(dataset / f"{name}.sqlite")) as db, db:
        db.execute(f"CREATE TABLE {name} ({columns})")
        db.executemany(f"INSERT INTO {name} VALUES ({','.join('?' for _ in rows[0])})", rows)


class GeneralRequirements(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.dataset = Path(directory.name)
        briefs = cls.dataset / "campaign_briefs"
        briefs.mkdir()
        (briefs / "client.md").write_text(
            "Campaign `client`\n- **Qualifying outcome** Count the first qualifying event per person across the campaign.",
            encoding="utf-8",
        )
        cls.row = {
            "case_id": "request", "campaign_id": "client", "question": "Recommend a spend split within available limits.",
            "as_of": "2026-01-10", "decision_deadline": "2026-01-11", "budget_usd": "100",
            "objective": "cost_per_outcome", "success_event": "confirmed_event", "outcome_value_usd": "",
            "incentive_cost_usd": "", "secondary_metric": "failure_rate", "secondary_operator": "<=",
            "secondary_limit_pct": "5",
        }
        write_table(cls.dataset, "case_scopes",
                    "scope_id, case_id, region, country, audience, channel, language, eligible, max_spend_usd", (
                        ("east", "request", "East", "CA", "Qualified", "feed", "en", 1, 60),
                        ("west", "request", "West", "US", "Qualified", "feed", "fr", 1, 100),
                        ("other", "request", "Other", "GB", "Other", "feed", "en", 0, 100),
                    ))
        write_table(cls.dataset, "ads", "ad_id, campaign_id, ad_source, ad_copy, cta, media_path", (
            ("standard", "client", "campaign", "Standard copy", "Read", ""),
            ("short", "client", "campaign", "Short copy", "Read", ""),
        ))
        write_table(cls.dataset, "delivery_report", "delivery_id, scope_id, ad_id, delivery_date, spend_usd", (
            ("first", "east", "standard", "2026-01-02", 20),
            ("second", "east", "short", "2026-01-02", 20),
            ("third", "west", "standard", "2026-01-02", 30),
        ))
        write_table(cls.dataset, "outcome_reports",
                    "report_id, delivery_id, event, stage, count, reported_on, settles_on, measurement_definition", [
                        (f"outcome_{did}", did, "confirmed_event", "outcome", count, "2026-01-06", None, "Joined and verified")
                        for did, count in (("first", 10), ("second", 16), ("third", 10))
                    ])
        write_table(cls.dataset, "secondary_reports",
                    "report_id, delivery_id, metric, numerator, denominator, window_days, reported_on, settles_on", [
                        (f"rate_{did}", did, "failure_rate", 1, 20, 3, "2026-01-07", None)
                        for did in ("first", "second", "third")
                    ])
        write_table(cls.dataset, "ad_limits",
                    "limit_id, scope_id, ad_id, max_spend_usd, remaining_capacity, effective_on, reported_on, reason", (
                        ("limit", "east", "short", 25, None, "2026-01-06", "2026-01-06", "Approved cap"),
                        ("future_limit", "east", "short", 0, 0, "2026-01-11", "2026-01-09", "Future closure"),
                    ))
        write_table(cls.dataset, "ab_tests",
                    "comparison_id, arm_id, delivery_id, assignment_method, changed_element, held_fixed, reported_on", (
                        ("trial", "control", "first", "Random assignment", "Caption", "Audience and delivery", "2026-01-09"),
                        ("trial", "edit", "second", "Random assignment", "Caption", "Audience and delivery", "2026-01-09"),
                    ))

    def solved_and_audited(self, **overrides):
        row = self.row | overrides
        plan, trace = solve(row, self.dataset)
        db = attach(self.dataset)
        try:
            self.assertEqual(check_case(db, row, plan, trace, self.dataset), [])
        finally:
            db.close()
        return plan

    def test_plain_request_and_max_outcome_objective_share_cap_aware_allocation(self):
        cost = self.solved_and_audited()
        maximum = self.solved_and_audited(objective="max_confirmed_outcomes")
        for plan in (cost, maximum):
            self.assertEqual([row["allocation_usd"] for row in plan["allocations_json"]], [25, 35, 40])
            self.assertEqual(plan["unallocated_budget_usd"], 0)
        first = maximum["allocations_json"][0]
        self.assertEqual(first["projected_qualifying_outcomes"], first["allocation_usd"] * 16 / 20)
        count = next(row["primary"] for row in maximum["decision_metrics_json"] if row["ad_variant_id"] == "short")
        self.assertEqual((count["unit"], count["value"], count["status"]), ("count", 16, "confirmed"))

    def test_net_value_incentive_and_no_spend(self):
        positive = self.solved_and_audited(objective="net_value", outcome_value_usd="2.5", incentive_cost_usd="0.5")
        allocation, = positive["allocations_json"]
        self.assertEqual(allocation["projected_net_value_usd"],
                         25 * (Fraction(16, 20) * (Fraction("2.5") - Fraction("0.5")) - 1))
        self.assertEqual(positive["unallocated_budget_usd"], 75)
        for value in ("1.25", ""):
            with self.subTest(value=value):
                plan = self.solved_and_audited(objective="net_value", outcome_value_usd=value)
                self.assertEqual((plan["allocations_json"], plan["unallocated_budget_usd"]), ([], 100))

    def test_typed_already_net_terms_apply_without_a_second_incentive(self):
        req = Requirements.from_request(self.row | {"objective": "net_value"})
        req = replace(req, economics=EconomicTerms(Fraction("2.5"), Fraction("0.5"), ValueBasis.NET_OF_INCENTIVE))
        plan, _ = solve(req, self.dataset)
        self.assertEqual([row["allocation_usd"] for row in plan["allocations_json"]], [25, 35])
        self.assertEqual(plan["unallocated_budget_usd"], 40)

    def test_zero_counts_keep_objective_specific_status(self):
        zero = {"settles_on": None, "count": 0}
        missing = {"settles_on": "2026-01-12", "count": None}
        terms = EconomicTerms(Fraction(2))
        by_objective = {
            Objective.COST_PER_OUTCOME: (None, "unavailable"),
            Objective.MAX_OUTCOMES: (0, "confirmed"),
            Objective.NET_VALUE: (-20, "confirmed"),
        }
        for objective, expected in by_objective.items():
            with self.subTest(objective=objective):
                reading = primary_metric(objective, Fraction(20), zero, terms)
                self.assertEqual((reading.value, reading.status), expected)
                pending = primary_metric(objective, Fraction(20), missing, terms)
                self.assertEqual((pending.value, pending.status), (None, "pending"))

    def test_typed_scope_and_measurement_window_change_eligibility(self):
        req = Requirements.from_request(self.row)
        req = replace(req, scopes=ScopeRequirements((ScopeMatch(ScopeDimension.LANGUAGE, ("fr",)),)))
        plan, _ = solve(req, self.dataset)
        allocation, = plan["allocations_json"]
        self.assertEqual(allocation["scope"]["scope_id"], "west")
        stricter = replace(req, guardrail=replace(req.guardrail, window_days=7))
        plan, _ = solve(stricter, self.dataset)
        self.assertEqual(plan["allocations_json"], [])
        metric, = plan["decision_metrics_json"]
        self.assertEqual(metric["secondary"]["status"], "unavailable")

    def test_report_definition_selector_disambiguates_reconciliation(self):
        definition = ReportDefinition("confirmed_eligible_kit_request",
                                      definition_includes=("signed seven-day reconciliation",))
        with Evidence(DATASET, "definition-test") as evidence:
            ambiguous = evidence.outcome("delivery_923", ReportDefinition(definition.event), "2026-01-29")
            selected = evidence.outcome("delivery_923", definition, "2026-01-29")
            revised = evidence.outcome("delivery_923", definition, "2026-01-30")
        self.assertIsNone(ambiguous)
        self.assertEqual((selected["count"], revised["count"]), (23, 13))

    def test_typed_catalog_factor_drives_comparison_and_proposal(self):
        raw = self.solved_and_audited(
            question="Analyze the recorded comparison, select one variant, and vary only the caption in a follow-up.",
        )
        self.assertEqual(raw["comparisons_json"][1]["varied"], ["caption"])
        req = replace(Requirements.from_request(self.row), booking=BookingConstraints(BookingMode.SINGLE_PLACEMENT),
                      analyses=(MatchedComparison(CreativeFactor.CAPTION, restrict_rollout=True),))
        plan, _ = solve(req, self.dataset)
        allocation, = plan["allocations_json"]
        self.assertEqual(allocation["ad_variant_id"], "short")
        history, proposal = plan["comparisons_json"]
        self.assertEqual(history["varied"], ["caption"])
        self.assertEqual(proposal["varied"], ["caption"])
        self.assertIn("CTA label", proposal["held_fixed"])

    def test_pooled_request_paraphrase_and_fixed_terms_boundary(self):
        plan = self.solved_and_audited(question="Combine the unit cost across East and West for the same ad.")
        self.assertEqual({row["ad_variant_id"] for row in plan["allocations_json"]}, {"standard"})
        req = Requirements.from_request(self.row | {"question": "The fixed booking options cannot be prorated."})
        self.assertEqual(req.booking.mode, BookingMode.FIXED_OPTIONS)
        plan, _ = solve(req, self.dataset)
        self.assertEqual((plan["allocations_json"], plan["unallocated_budget_usd"]), ([], 100))

    def test_duplicate_join_and_distinct_deliveries_have_separate_provenance(self):
        with TemporaryDirectory() as directory:
            dataset = Path(directory)
            copytree(self.dataset, dataset, dirs_exist_ok=True)
            with closing(sqlite3.connect(dataset / "delivery_report.sqlite")) as db, db:
                db.execute("INSERT INTO delivery_report SELECT * FROM delivery_report WHERE delivery_id='second'")
                db.execute("INSERT INTO delivery_report VALUES ('repeat','east','short','2026-01-03',12)")
            with closing(sqlite3.connect(dataset / "outcome_reports.sqlite")) as db, db:
                db.execute("INSERT INTO outcome_reports VALUES (?,?,?,?,?,?,?,?)",
                           ("extra_outcome", "repeat", "confirmed_event", "outcome", 6, "2026-01-06", None, "Joined and verified"))
            with closing(sqlite3.connect(dataset / "secondary_reports.sqlite")) as db, db:
                db.execute("INSERT INTO secondary_reports VALUES (?,?,?,?,?,?,?,?)",
                           ("extra_rate", "repeat", "failure_rate", 2, 50, 3, "2026-01-07", None))
            plan, trace = solve(self.row, dataset)
            repeated = [m for m in plan["decision_metrics_json"] if m["ad_variant_id"] == "short"]
            self.assertEqual({tuple(metric["delivery_ids"]) for metric in repeated}, {("second",), ("repeat",)})
            self.assertFalse(any(a["ad_variant_id"] == "short" for a in plan["allocations_json"]))
            with closing(attach(dataset)) as db:
                self.assertEqual(check_case(db, self.row, plan, trace, dataset), [])
                lost = dict(plan, decision_metrics_json=[m for m in plan["decision_metrics_json"] if m["delivery_ids"] != ["repeat"]])
                self.assertIn("Incorrect decision-metric coverage", check_case(db, self.row, lost, trace, dataset))

            req = Requirements.from_request(self.row)
            proof = CohortCertificate(("second", "repeat"), "audited-roster", "2026-01-09", True, True)
            audited, _ = solve(replace(req, cohort_certificates=(proof,)), dataset)
            pooled, = [m for m in audited["decision_metrics_json"] if m["ad_variant_id"] == "short"]
            self.assertEqual((pooled["spend_usd"], pooled["qualifying_outcomes"]), (32, 22))
            quote, = [a for a in audited["allocations_json"] if a["ad_variant_id"] == "short"]
            self.assertEqual(quote["allocation_usd"], 25)
            denial = replace(proof, source_id="disputed-roster", reported_on="2026-01-10", deduplicated=False)
            disputed, _ = solve(replace(req, cohort_certificates=(proof, denial)), dataset)
            self.assertFalse(any(a["ad_variant_id"] == "short" for a in disputed["allocations_json"]))

    def test_positive_and_zero_capacity_with_explicit_conversion_and_gates(self):
        with TemporaryDirectory() as directory:
            dataset = Path(directory)
            copytree(self.dataset, dataset, dirs_exist_ok=True)
            write = dataset / "ad_limits.sqlite"
            with closing(sqlite3.connect(write)) as db, db:
                db.execute("UPDATE ad_limits SET remaining_capacity=12 WHERE limit_id='limit'")
            req = Requirements.from_request(self.row)
            approval = CapacityConversion("east", "short", Fraction(2), "2026-01-09", "capacity-approval")
            original, trace = solve(req, dataset)
            self.assertFalse(any(a["ad_variant_id"] == "short" for a in original["allocations_json"]))
            self.assertTrue(any("capacity conversion unresolved" in e.get("blockers", []) for e in trace))
            converted, _ = solve(replace(req, capacity_conversions=(approval,)), dataset)
            first = converted["allocations_json"][0]
            self.assertEqual((first["ad_variant_id"], first["allocation_usd"]), ("short", 6))
            future = replace(approval, reported_on="2026-01-11")
            unapproved, _ = solve(replace(req, capacity_conversions=(future,)), dataset)
            self.assertFalse(any(a["ad_variant_id"] == "short" for a in unapproved["allocations_json"]))
            gate = EligibilityGate("creative cleared", False, "review", "2026-01-09", ad_id="short")
            blocked, _ = solve(replace(req, capacity_conversions=(approval,), eligibility_gates=(gate,)), dataset)
            self.assertFalse(any(a["ad_variant_id"] == "short" for a in blocked["allocations_json"]))
            with closing(sqlite3.connect(write)) as db, db:
                db.execute("UPDATE ad_limits SET remaining_capacity=0 WHERE limit_id='limit'")
            closed, trace = solve(replace(req, capacity_conversions=(approval,)), dataset)
            self.assertFalse(any(a["ad_variant_id"] == "short" for a in closed["allocations_json"]))
            evidence = next(event for event in trace if event["step"] == "placement" and "closed capacity" in event["blockers"])
            self.assertEqual(evidence["effective_cap_usd"], 0)

    def test_minimum_count_gate_applies_on_exact_observed_count(self):
        question = "Require at least 16 confirmed outcomes before funding an unproven option."
        meets = self.solved_and_audited(question=question)
        self.assertEqual({a["ad_variant_id"] for a in meets["allocations_json"]}, {"short"})
        misses = self.solved_and_audited(question=question.replace("16", "17"))
        self.assertEqual(misses["allocations_json"], [])

    def test_conditional_minimum_gate_requires_proven_option_evidence(self):
        req = Requirements.from_request(self.row | {
            "question": "Require at least 17 confirmed outcomes before funding an unproven option.",
        })
        # The active cap for this ad is an ordinary spend approval.
        self.assertEqual(solve(req, self.dataset)[0]["allocations_json"], [])
        proof = ProvenPlacement("east", "short", "2026-01-09", "proven-incumbent")
        supported = replace(req, proven_placements=(proof,))
        allocation, = solve(supported, self.dataset)[0]["allocations_json"]
        self.assertEqual(allocation["ad_variant_id"], "short")
        future = replace(supported, proven_placements=(replace(proof, reported_on="2026-01-11"),))
        self.assertEqual(solve(future, self.dataset)[0]["allocations_json"], [])
        unconditional = replace(supported, minimum_unproven_only=False)
        self.assertEqual(solve(unconditional, self.dataset)[0]["allocations_json"], [])

    def test_typed_quantitative_operations_return_exact_counterfactual_and_headroom(self):
        with TemporaryDirectory() as directory:
            dataset = Path(directory)
            copytree(self.dataset, dataset, dirs_exist_ok=True)
            with closing(sqlite3.connect(dataset / "outcome_reports.sqlite")) as db, db:
                db.execute("INSERT INTO outcome_reports VALUES (?,?,?,?,?,?,?,?)",
                           ("form", "third", "submission", "funnel", 16, "2026-01-06", None, "Full cohort"))
            req = Requirements.from_request(self.row)
            req = replace(req, scopes=ScopeRequirements((ScopeMatch(ScopeDimension.REGION, ("West",)),)),
                          numeric_operations=(NumericOperation(NumericKind.HEADROOM),
                                              NumericOperation(NumericKind.SENSITIVITY),
                                              NumericOperation(NumericKind.COUNTERFACTUAL, Fraction(20)),
                                              NumericOperation(NumericKind.FORECAST),
                                              NumericOperation(NumericKind.CAPACITY),
                                              NumericOperation(NumericKind.FUNNEL, funnel=ReportDefinition(
                                                  "submission", ReportStage.FUNNEL))))
            _, trace = solve(req, dataset)
            analysis = {event["operation"]: event for event in trace if event["step"] == "quantitative_analysis"}
            self.assertTrue(all(event["status"] == "resolved" for event in analysis.values()))
            self.assertEqual(analysis[NumericKind.HEADROOM]["results"][0]["adjudicated_event_headroom"], 0)
            self.assertEqual(analysis[NumericKind.SENSITIVITY]["results"][0]["alternatives"][0]["qualifying_outcomes"], 9)
            self.assertAlmostEqual(analysis[NumericKind.COUNTERFACTUAL]["results"][0]["projected_outcomes"], 20 / 3)
            self.assertEqual(analysis[NumericKind.FUNNEL]["results"][0]["funnel_count"], 16)

    def test_signed_render_condition_requires_applicable_clearance(self):
        with TemporaryDirectory() as directory:
            dataset = Path(directory)
            copytree(self.dataset, dataset, dirs_exist_ok=True)
            with closing(sqlite3.connect(dataset / "ad_limits.sqlite")) as db, db:
                db.execute("UPDATE ad_limits SET reason=? WHERE limit_id='limit'",
                           ("The only cleared render must show the offer legibly.",))
            req = Requirements.from_request(self.row)
            held, trace = solve(req, dataset)
            self.assertFalse(any(r["ad_variant_id"] == "short" for r in held["allocations_json"]))
            self.assertTrue(any("signed creative clearance unverified" in event.get("blockers", []) for event in trace))
            clearance = EligibilityGate("creative clearance", True, "render-audit", "2026-01-09", ad_id="short")
            authorized, _ = solve(replace(req, eligibility_gates=(clearance,)), dataset)
            self.assertTrue(any(r["ad_variant_id"] == "short" for r in authorized["allocations_json"]))


if __name__ == "__main__":
    unittest.main()
