"""Adversarial numerical tests and a separate exhaustive oracle for small models."""

from copy import deepcopy
from dataclasses import replace
from decimal import Decimal
from fractions import Fraction as F
import csv
from random import Random
import unittest

from economics import account_value_terms, current_terms
from evaluation.numerical import enumeration_oracle, money_cents, standard_allocation_score
from evidence import DATASET
from historical import solve
from optimization import BudgetModel, Quote, QuotedLeg, Rate, SpendCap, optimize_divisible, optimize_quotes
from requirements import BookingConstraints, DatedEconomicTerms, EconomicTerms, Objective, Requirements, ValueBasis


class ExactBudgets(unittest.TestCase):
    a = ("north", "first")
    b = ("south", "second")
    c = ("west", "third")

    def test_overlap_defeats_greedy_and_independent_enumeration_agrees(self):
        a, b, c = self.a, self.b, self.c
        model = BudgetModel(12, (SpendCap(frozenset((a, b)), 6, "group one"),
                                 SpendCap(frozenset((a, c)), 6, "group two")), BookingConstraints())
        rates = {a: Rate(F(3), None), b: Rate(F(2), None), c: Rate(F(2), None)}
        amount, method = optimize_divisible(model, rates, Objective.MAX_OUTCOMES)
        best, alternatives = enumeration_oracle((12, 12, 12), (((0, 1, 2), 12), ((0, 1), 6), ((0, 2), 6)), (3, 2, 2))
        actual = tuple(amount.get(key, 0) for key in (a, b, c))
        self.assertEqual(best, 24)
        self.assertIn(actual, alternatives)
        self.assertIn("integer LP", method)

    def test_fractional_relaxation_needs_integer_branching_and_optima_can_tie(self):
        keys = self.a, self.b, self.c
        pairings = ((0, 1), (0, 2), (1, 2))
        model = BudgetModel(2, tuple(SpendCap(frozenset(keys[i] for i in k), 1, "pair") for k in pairings),
                            BookingConstraints())
        rate = {key: Rate(F(1), None) for key in keys}
        result, _ = optimize_divisible(model, rate, Objective.MAX_OUTCOMES)
        best, alternatives = enumeration_oracle((2, 2, 2), tuple((k, 1) for k in pairings), (1, 1, 1))
        self.assertEqual((best, len(alternatives)), (1, 3))
        self.assertIn(tuple(result.get(key, 0) for key in keys), alternatives)

    def test_small_seeded_problems_match_an_independent_integer_oracle(self):
        rng = Random(1312)
        keys = self.a, self.b, self.c, ("north", "fourth")
        for _ in range(32):
            cap = rng.randint(1, 5)
            group_limits = [(tuple(i for i in range(4) if rng.randrange(2)), rng.randint(1, 5)) for _ in range(4)]
            weights = tuple(rng.randint(1, 9) for _ in keys)
            model = BudgetModel(cap, tuple(SpendCap(frozenset(keys[i] for i in group), maximum, "overlap")
                                           for group, maximum in group_limits), BookingConstraints())
            rates = {key: Rate(F(weight), None) for key, weight in zip(keys, weights, strict=True)}
            answer, _ = optimize_divisible(model, rates, Objective.MAX_OUTCOMES)
            _, alternatives = enumeration_oracle((cap,) * len(keys), [(tuple(range(4)), cap), *group_limits], weights)
            self.assertIn(tuple(answer.get(key, 0) for key in keys), alternatives)

    def test_cardinality_counts_ads_scopes_and_placements_separately(self):
        first = ("north", "same")
        second = ("south", "same")
        third = ("north", "other")
        caps = tuple(SpendCap(frozenset((key,)), limit, key[0])
                     for key, limit in ((first, 6), (second, 6), (third, 8)))
        rates = {key: Rate(F(value), None) for key, value in ((first, 2), (second, 2), (third, 2))}
        one_ad, _ = optimize_divisible(BudgetModel(12, caps, BookingConstraints(max_ads=1)), rates, Objective.MAX_OUTCOMES)
        one_place, _ = optimize_divisible(BudgetModel(12, caps, BookingConstraints(max_placements=1)), rates,
                                         Objective.MAX_OUTCOMES)
        one_scope, _ = optimize_divisible(BudgetModel(12, caps, BookingConstraints(max_scopes=1)), rates, Objective.MAX_OUTCOMES)
        self.assertEqual(one_ad, {first: 6, second: 6})
        self.assertEqual(one_place, {third: 8})
        self.assertEqual(set(one_scope), {first, third})

    def test_auditor_accepts_equal_allocations_but_rejects_invalid_cents(self):
        facts = {key: {"cap": Decimal("0.02"), "return_per_dollar": Decimal(2),
                       "delivery": {"scope_cap": None}} for key in (self.a, self.b)}
        _, accepts = standard_allocation_score(facts.keys(), facts, Decimal("0.02"), set(), None,
                                                "max_confirmed_outcomes")
        self.assertTrue(accepts({self.a: money_cents("0.02")}))
        self.assertTrue(accepts({self.a: money_cents("0.01"), self.b: money_cents("0.01")}))
        self.assertFalse(accepts({self.a: money_cents("0.011"), self.b: money_cents("0.009")}))

    def test_infeasible_quote_and_nonpositive_economic_alternatives(self):
        model = BudgetModel(100, (SpendCap(frozenset((self.a,)), 50, "limit"),),
                            BookingConstraints(full_budget=True))
        option = Quote("quoted full booking", (QuotedLeg(self.a, 100, F(16), net=F(8)),), "terms")
        result, examined = optimize_quotes(model, (option,), Objective.NET_VALUE, exclusive=True)
        self.assertEqual((result, examined), ((), 1))
        model = BudgetModel(100, (), BookingConstraints(full_budget=True))
        for net in (F(), F(-1)):
            changed = Quote("other", (QuotedLeg(self.a, 100, F(16), net=net),), "terms")
            self.assertEqual(optimize_quotes(model, (changed,), Objective.NET_VALUE, exclusive=True)[0], ())
        zero = {self.a: Rate(F(2), F(".5")), self.b: Rate(F(1), F(".9"))}
        self.assertEqual(optimize_divisible(model, zero, Objective.NET_VALUE)[0], {})

    def test_serialization_checks_the_exact_cent_ledger(self):
        model = BudgetModel(31, (SpendCap(frozenset((self.a,)), 30, "scope"),), BookingConstraints())
        allocations = [{"scope": {"scope_id": self.a[0]}, "ad_variant_id": self.a[1], "allocation_usd": 0.3}]
        model.check_serialized(allocations, 0.01, {self.a: 30})
        invalid = deepcopy(allocations)
        invalid[0]["allocation_usd"] = 0.301
        with self.assertRaises(ValueError):
            model.check_serialized(invalid, 0.009, {self.a: 30})


class SignedReleaseTerms(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with (DATASET / "marketing_requests.csv").open(encoding="utf-8-sig", newline="") as file:
            cls.rows = {row["case_id"]: row for row in csv.DictReader(file)}

    def numeric(self, case_id):
        plan, trace = solve(self.rows[case_id], numeric_only=True)
        summary, = [event for event in trace if event["step"] == "obligations"]
        return plan, trace, summary

    def test_signed_rate_sources_cover_all_previously_missing_net_cases(self):
        requests = [r for r in self.rows.values() if r["objective"] == "net_value" and not r["outcome_value_usd"]]
        self.assertEqual(len(requests), 16)
        states = []
        for row in requests:
            with self.subTest(case_id=row["case_id"]):
                plan, trace, summary = self.numeric(row["case_id"])
                obligation = next(o for o in summary["entries"] if o["name"] == "current unit economics")
                self.assertTrue(obligation["resolved"])
                terms = [metric["economic_terms"] for metric in plan["decision_metrics_json"]]
                self.assertTrue(all(o["source_id"] in {ref["source_id"] for ref in plan["evidence_refs_json"]} for o in terms))
                states.append(summary["state"])
                if terms[0]["quote_usd"] is None:
                    self.assertEqual({value["value_basis"] for value in terms}, {"net_of_incentive"})
                    result, = [event for event in trace if event["step"] == "booking_sensitivity"]
                    self.assertTrue(result["stable"])
                    allocation, = plan["allocations_json"]
                    self.assertEqual(allocation["allocation_usd"], int(row["budget_usd"]))
                    self.assertEqual(summary["state"], "supported")
                else:
                    # Recompute the integer forecast from the historical source arithmetic.
                    facts = {(m["scope"]["scope_id"], m["ad_variant_id"]): m for m in plan["decision_metrics_json"]}
                    for event in trace:
                        if event["step"] != "booking_candidate" or event["result"] != "quoted":
                            continue
                        metric = facts[(event["scope_id"], event["ad_id"])]
                        price = Decimal(str(event["amount_usd"]))
                        n = int(price * metric["qualifying_outcomes"] // Decimal(str(metric["spend_usd"])))
                        term = Decimal(str(metric["economic_terms"]["unit_value_usd"]))
                        net = Decimal(n) * (term - Decimal(row["incentive_cost_usd"])) - price
                        self.assertEqual(event["projected_qualifying_outcomes"], n)
                        self.assertEqual(Decimal(str(event["projected_net_value_usd"])), net)
        self.assertEqual(states.count("supported"), 15)
        self.assertEqual(states.count("legitimate_no_spend"), 1)

    def test_current_scoped_terms_and_media_deductions(self):
        row = self.rows["case_36"]
        req = Requirements.from_request(row)
        first, = [term for term in account_value_terms(req) if term.ad_id == "ad_09"]
        scoped = DatedEconomicTerms(first.ad_id, EconomicTerms(F(5), F(2), ValueBasis.NET_OF_INCENTIVE, True),
                                    req.cutoff, req.cutoff, "signed-scope", "approved")
        configured = replace(req, economic_overrides=(scoped,))
        self.assertEqual(current_terms(configured, "approved", first.ad_id, None).unit.net_contribution(2, 3), 10)
        self.assertEqual(current_terms(configured, "other", first.ad_id, None).unit.net_contribution(2, 3),
                         2 * first.terms.unit_value_usd - 3)
        future = replace(scoped, reported_on="2026-12-20")
        self.assertEqual(current_terms(replace(req, economic_overrides=(future,)), "approved", first.ad_id, None).source,
                         req.case_id)
        conflict = replace(scoped, terms=EconomicTerms(F(9)))
        self.assertIsNone(current_terms(replace(req, economic_overrides=(scoped, conflict)), "approved", first.ad_id, None))

    def test_fixed_portfolio_switches_when_the_market_ceiling_is_added(self):
        open_plan, _, _ = self.numeric("case_293")
        restricted, _, _ = self.numeric("case_442")
        for plan, expected in ((open_plan, 20), (restricted, 17)):
            amounts = plan["allocations_json"]
            self.assertEqual(sum(a["projected_qualifying_outcomes"] for a in amounts), expected)
            numerator = sum(a["projected_secondary_numerator"] for a in amounts)
            denominator = sum(a["projected_secondary_denominator"] for a in amounts)
            self.assertLessEqual(F(numerator, denominator), F(".1"))
        self.assertTrue(all(F(a["projected_secondary_numerator"], a["projected_secondary_denominator"]) <= F(".12")
                            for a in restricted["allocations_json"]))

    def test_multi_market_request_and_priced_test_are_separate_obligations(self):
        broad = [Requirements.from_request(row) for row in self.rows.values()
                 if "use the available room in each approved market" in row["question"].lower()]
        self.assertEqual(len(broad), 34)
        self.assertTrue(all(req.booking.use_available_room and req.booking.placement_limit is None for req in broad))
        plan, _, _ = self.numeric("case_37")
        self.assertEqual(len({item["scope"]["scope_id"] for item in plan["allocations_json"]}), 2)
        self.assertEqual(len({item["ad_variant_id"] for item in plan["allocations_json"]}), 1)
        plan, _, experiment = self.numeric("case_50")
        priced = next(o for o in experiment["entries"] if o["name"] == "experiment costs, timing or enrollment")
        self.assertEqual((priced["impact"], priced["resolved"]), ("calculation", True))
        test, = plan["comparisons_json"]
        self.assertEqual((test["estimated_cost_usd"], test["available_for_test_usd"], test["estimated_result_date"]),
                         (50, 51, "2026-01-31"))
