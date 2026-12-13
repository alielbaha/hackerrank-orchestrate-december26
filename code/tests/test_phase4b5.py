"""Counterfactuals for the general condition and evidence handoff."""

from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from condition_gate import BoundConditionGate, check_packet, compile_explicit_package, instruction, observed_claim
from conditions import (Evaluation, Status, combine, conflicting_requirements, contains_text, numeric_value,
                        enforce_permission_guards, reconcile, validate_program)
from decision import allocate
from eligibility import Eligibility
from observation_cache import digest, key
from optimization import BudgetModel, Rate, SpendCap, optimize_divisible
from requirements import BookingConstraints, Objective, Resolution


def leaf(lid="cue", **changes):
    return {"id": lid, "sentence": 0, "anchor": "watch face", "modality": "image",
            "predicate": "description", "subject": "watch", "expected": "watch face visible",
            "temporal": "", "spatial": "", **changes}


def observed(witnesses=("still",), **changes):
    return {"finding": "present", "witnesses": list(witnesses), "detail": "Watch face visible.",
            "quote": "", "amount": None, "unit": "", **changes}


def metadata(**changes):
    return {"model": "first-revision", "response_id": "first-response", "role": "native",
            "dense": False, **changes}


class ConditionTests(unittest.TestCase):
    def test_distinct_brands_and_paraphrases_share_semantics(self):
        for source, anchor in (("Show Argo's watch face", "watch face"), ("Include an Alba dial close-up", "dial")):
            raw = {"leaves": [leaf(anchor=anchor)], "expression": "cue"}
            program = validate_program(raw, [source], source_id="id", scope=["new-ad", "new-region"])
            self.assertEqual(program["leaves"]["cue"]["predicate"], "description")
        self.assertTrue(contains_text("NUEVO — edición", "nuevo edición"))
        self.assertFalse(contains_text("Between $5 and $9", "$59"))
        self.assertEqual(numeric_value("4.5", "seconds"), numeric_value(4500, "ms"))
        self.assertTrue(contains_text("आमचे नवे मॉडेल", "नवे मॉडेल"))
        self.assertEqual(numeric_value("1,250.50", "usd"), numeric_value("1250.50", "usd"))
        with self.assertRaises(ValueError):
            numeric_value("1,25", "usd")

    def test_stale_or_omitted_source_and_unsupported_expression_rejected(self):
        raw = {"leaves": [leaf()], "expression": "cue"}
        for source in (["Something else"], ["Show a watch face.", "Exclude screenshots."]):
            with self.assertRaises(ValueError):
                validate_program(raw, source, source_id="placement", scope=["c", "new-ad"])
        raw["expression"] = {"not": ["cue", "cue"]}
        with self.assertRaises(ValueError):
            validate_program(raw, ["Show a watch face"], source_id="placement", scope=["c", "new-ad"])

    def test_wording_and_visual_use_different_media_in_any_package(self):
        source = ["Placement approval requires the shipped creative to use wrap assembly wording and visual"]
        program = validate_program(compile_explicit_package(source, "video"), source, source_id="request", scope=[])
        self.assertEqual(program["expression"], {"all": ["copy", "video"]})
        self.assertEqual(program["leaves"]["copy"]["expected"], "wrap assembly")

    def test_semantic_package_is_not_disproved_by_different_literal_artwork_words(self):
        source = ["Placement approval requires the shipped creative to use quiet delivery creative and copy"]
        program = compile_explicit_package(source, "image")
        evidence = {"copy": {"medium": "copy", "text": "Quiet delivery before the city wakes.",
                             "source_ref": "catalog"},
                    "still": {"medium": "image", "source_ref": "image"}}
        records = {"copy": observed(["copy"], quote="Quiet delivery"), "image": observed(finding="absent")}
        first = {**metadata(), "faithful": True, "result": records, "evidence": evidence}
        packet = {"candidate": {"case_id": "case", "scope_id": "scope", "ad_id": "variant",
                                "as_of": "2026-12-05", "sentences": source, "source_id": "request"},
                  "program": program, "first": first, "second": {**first, "model": "another-revision"}}
        self.assertEqual(check_packet(packet)[2].status, Status.UNKNOWN)

    def test_reordering_does_not_change_conjunction_and_one_failure_is_enough(self):
        scores = {"a": Evaluation(Status.SATISFIED, "present"),
                  "b": Evaluation(Status.CONTRADICTED, "excluded"),
                  "c": Evaluation(Status.UNKNOWN, "missing")}
        self.assertEqual(combine({"all": ["a", "b", "c"]}, scores).status, Status.CONTRADICTED)
        self.assertEqual(combine({"all": ["c", "b", "a"]}, scores).status, Status.CONTRADICTED)
        self.assertEqual(combine({"any": ["a", "b", "c"]}, scores).status, Status.SATISFIED)

    def test_negation_does_not_turn_missing_evidence_into_absence(self):
        for status in (Status.UNKNOWN, Status.CONFLICTING, Status.UNSUPPORTED_CONDITION):
            self.assertEqual(combine({"not": ["x"]}, {"x": Evaluation(status, "")}).status, status)
        self.assertEqual(combine({"not": ["x"]}, {"x": Evaluation(Status.CONTRADICTED, "")}).status,
                         Status.SATISFIED)

    def test_contradictory_authoritative_instructions_unlike_an_option(self):
        sentences = ["Show the watch face.", "Do not show the watch face."]
        leaves = [leaf("one"), leaf("two", sentence=1)]
        for op, conflict in (("all", True), ("any", False)):
            raw = {"leaves": leaves, "expression": {op: ["one", {"not": "two"}]}}
            self.assertEqual(conflicting_requirements(validate_program(raw, sentences, source_id="current", scope=[])),
                             conflict)

    def test_conditional_and_exception_skip_irrelevant_unsupported_requirements(self):
        leaves = {"guard": Evaluation(Status.CONTRADICTED, "condition false"),
                  "required": Evaluation(Status.UNSUPPORTED_CONDITION, "unsupported"),
                  "independent": Evaluation(Status.SATISFIED, "independently supported")}
        self.assertEqual(combine({"if": ["guard", "required"]}, leaves).status, Status.NOT_APPLICABLE)
        self.assertEqual(combine({"unless": ["guard", "required"]}, leaves).status, Status.UNSUPPORTED_CONDITION)
        self.assertEqual(combine({"all": ["independent", {"if": ["guard", "required"]}]}, leaves).status,
                         Status.SATISFIED)

    def test_permission_requires_evidence_even_when_an_unrelated_clause_passes(self):
        text = ["Inventory is available if the artwork shows folded fabric.", "Exclude digital material."]
        raw = {"leaves": [leaf("guard", anchor="the artwork shows folded fabric"),
                          leaf("effect", anchor="Inventory is available"),
                          leaf("excluded", sentence=1, anchor="digital material")],
               "expression": {"all": [{"if": ["guard", "effect"]}, {"not": "excluded"}]}}
        compiled = validate_program(raw, text, source_id="limit", scope=["placement"])
        result = enforce_permission_guards(compiled)
        self.assertEqual(result["expression"], {"all": ["guard", {"not": ["excluded"]}]})
        state = combine(result["expression"], {"guard": Evaluation(Status.CONTRADICTED, "different pose"),
                                               "excluded": Evaluation(Status.CONTRADICTED, "real fabric")})
        self.assertEqual(state.status, Status.CONTRADICTED)

    def test_conflicting_observers_and_one_sided_claim(self):
        a = Evaluation(Status.SATISFIED, "first sees it", ("first-file",))
        b = Evaluation(Status.CONTRADICTED, "second sees a competing element", ("second-file",))
        self.assertEqual(reconcile(a, b).status, Status.CONFLICTING)
        self.assertEqual(reconcile(a, Evaluation(Status.UNKNOWN, "no second review")).status, Status.UNKNOWN)
        self.assertEqual(reconcile(a, Evaluation(Status.SATISFIED, "unbound")).status, Status.UNKNOWN)

    def test_catalog_quote_and_artifact_modality_must_match(self):
        evidence = {"copy": {"medium": "copy", "text": "Available in bright blue.", "source_ref": "catalog"}}
        check = leaf(modality="copy", predicate="literal_text")
        self.assertEqual(observed_claim(check, observed(["copy"], quote="Bright blue"), evidence,
                                        metadata()).status, Status.SATISFIED)
        self.assertEqual(observed_claim(check, observed(["copy"], quote="Navy blue"), evidence,
                                        metadata()).status, Status.UNKNOWN)
        self.assertEqual(observed_claim(leaf(), observed(["copy"], quote="Bright blue"), evidence,
                                        metadata()).status, Status.UNKNOWN)
        self.assertEqual(observed_claim(check, observed(["other"], quote="Bright blue"), evidence,
                                        metadata()).status, Status.SATISFIED)

    def test_unseen_times_are_read_from_exact_source_pts(self):
        for offset in (1000, 12000):
            evidence = {str(i): {"medium": "frame", "source_ref": str(i),
                                 "point": {"pts": offset+i*100, "origin_pts": 0, "time_base": "1/1000"}}
                        for i in (0, 1)}
            check = leaf(modality="video", predicate="before")
            config = metadata(role="independent_frames", first_pts=str(offset))
            self.assertEqual(observed_claim(check, observed(["0", "1"]), evidence, config).status, Status.SATISFIED)
            self.assertEqual(observed_claim(check, observed(["1", "0"]), evidence, config).status, Status.UNKNOWN)
            self.assertEqual(observed_claim(leaf(modality="video", predicate="opening"), observed(["1"]),
                                            evidence, config).status, Status.UNKNOWN)
            negative = observed(["0"], finding="absent")
            self.assertEqual(observed_claim(check, negative, evidence, config).status, Status.UNKNOWN)

    def test_quantity_requires_measured_comparable_values(self):
        check = leaf(predicate="quantity", expected=">= 4 count")
        refs = {"still": {"medium": "image", "source_ref": "full-render"}}
        for amount, unit, expected in (("4", "count", Status.SATISFIED), ("3", "count", Status.CONTRADICTED),
                                      ("4", "usd", Status.UNKNOWN), (None, "count", Status.UNKNOWN)):
            self.assertEqual(observed_claim(check, observed(amount=amount, unit=unit), refs, metadata()).status,
                             expected)

    def test_changes_in_limits_reoptimize_multiple_eligible_placements(self):
        a = ("West", "new-ad")
        b = ("East", "other-ad")
        rates = {a: Rate(2, None), b: Rate(1, None)}
        for cap, expected in ((3000, {a: 3000, b: 7000}), (10000, {a: 10000})):
            model = BudgetModel(10000, (SpendCap(frozenset({a}), cap, "effective-cap"),), BookingConstraints())
            self.assertEqual(optimize_divisible(model, rates, Objective.MAX_OUTCOMES)[0], expected)

    def test_uncertain_high_rate_candidate_does_not_block_independent_funding(self):
        guardrails = SimpleNamespace(shared_limits=(), cutoff="2026-12-05")
        allowed = SimpleNamespace(key=("East", "render"), scope={"max_spend_usd": 50}, req=guardrails,
                                  count=4, spend=Fraction(10), economic_terms=None, eligibility=Eligibility(50, ()))
        unknown = SimpleNamespace(key=("West", "unreviewed"), scope={"max_spend_usd": 100}, req=guardrails,
                                  count=20, spend=Fraction(10), economic_terms=None,
                                  eligibility=Eligibility(100, ("placement authorization unverified",)))
        rows, remaining = allocate([unknown, allowed], 100, BookingConstraints(), objective=Objective.MAX_OUTCOMES)
        self.assertEqual([(r["ad_variant_id"], r["allocation_usd"]) for r in rows], [("render", 50)])
        self.assertEqual(remaining, 50)

    def test_condition_gate_rebinds_current_authority_and_candidate(self):
        prompt = "Placement approval requires the shipped creative to use a watch face."
        with TemporaryDirectory() as tmp:
            dataset = Path(tmp)
            path = dataset / "media/still.png"
            path.parent.mkdir()
            path.write_bytes(b"original-still")
            candidate = {"case_id": "new-case", "scope_id": "new-scope", "ad_id": "new-ad", "as_of": "2026-12-05",
                         "source_id": "new-case", "limit_id": None, "signed": None, "path": "media/still.png",
                         "sentences": instruction(prompt, None), "copy_sha256": key(["New caption", "Shop"]),
                         "delivery_ids": ["new-delivery"], "segment_ids": [],
                         "identity": {"modality": "image", "asset_sha256": digest(path), "crop_pixels": None}}
            attempt = {**metadata(), "faithful": True, "result": {"cue": observed()},
                       "evidence": {"still": {"medium": "image", "source_ref": "render-sha"}}}
            packet = {"candidate": candidate, "program": {"leaves": [leaf()], "expression": "cue"}, "first": attempt,
                      "second": {**attempt, "model": "second-revision", "response_id": "second-response"}}
            source = SimpleNamespace(case_id="new-case", dataset=dataset, record=lambda *args, **kw: None)
            placed = SimpleNamespace(key=("new-scope", "new-ad"), req=SimpleNamespace(cutoff="2026-12-05",
                question=prompt), ad={"media_path": "media/still.png", "ad_copy": "New caption", "cta": "Shop"},
                limit=None, delivery_ids=("new-delivery",))
            gate = BoundConditionGate([packet])
            self.assertEqual(gate(source, placed, "", [], (), None).status, Resolution.VERIFIED)
            placed.req.cutoff = "2026-12-04"
            self.assertIsNone(gate(source, placed, "", [], (), None))
            placed.req.cutoff = candidate["as_of"]
            placed.key = ("new-scope", "other-ad")
            self.assertIsNone(gate(source, placed, "", [], (), None))
            with self.assertRaises(ValueError):
                check_packet({**packet, "second": attempt})
            placed.key = ("new-scope", "new-ad")
            path.write_bytes(b"swapped bytes")
            self.assertIsNone(gate(source, placed, "", [], (), None))


if __name__ == "__main__":
    unittest.main()
