"""Isolated Phase 4B.5 oracle experiments and case forensics."""

from collections import Counter
from contextlib import closing
from fractions import Fraction
import json
import sys
from unittest.mock import patch

from select_4b4 import OUT as STUDY, ROOT

OUT = ROOT / "development/phase4b5"
DATASET = ROOT / "dataset"


def read(path):
    return json.loads(path.read_bytes())


def load_study():
    from observation_cache import digest

    files = {
        "selection.json": read(STUDY / "selection_freeze.json")["sha256"],
        "initial_decisions.json": read(STUDY / "initial_decisions_freeze.json")["sha256"],
        "adjudicated_reference.json": read(STUDY / "adjudication_freeze.json")["reference_sha256"],
    }
    for phase in ("initial", "refined"):
        files.update({f"{phase}/{name}": sha for name, sha in
                      read(STUDY / phase / "freeze.json")["files_sha256"].items()})
    files.update({f"baseline/{name}": sha for name, sha in
                  read(STUDY / "baseline_configuration.json")["files_sha256"].items()})
    for name, sha in files.items():
        if digest(STUDY / name.replace("\\", "/")) != sha:
            raise ValueError(f"Changes to sealed study input {name}")
    sample = read(STUDY / "selection.json")
    assert sample["reserve_views"] == 35 and len(sample["views"]) == 22
    return sample, read(STUDY / "adjudication_inputs.json"), read(STUDY / "adjudicated_reference.json"), files


def raw_oracle(sample, reference):
    """Transcode source claims, without condition IDs, rubrics, or verdicts."""
    from observation_cache import SCHEMA, validate_record

    rows = []
    for view in sample["views"]:
        identity = view["view"]["identity"]
        facts, artifacts = [], {}
        for claim in reference[view["id"]]["facts"]:
            if claim["kind"] in {"structured_record", "unverified_audio"}:
                continue  # Already available from catalog, or has no verified words.
            basis = {"kind": claim["kind"], "status": "observed", "value": claim["claim"]}
            if literal := claim.get("literal_text"):
                basis["literal_text"] = literal
            if identity["modality"] == "image":
                sha = claim["render_sha256"]
                artifacts[sha] = {"input_kind": "prepared_still"}
                facts.append(dict(basis, scope="still_crop" if identity["crop_pixels"] else "full_still",
                                  source={"artifact_sha256": sha, "input_kind": "prepared_still"}))
            else:
                for frame in claim["frame_provenance"]:
                    sha = frame["sha256"]
                    artifacts[sha] = {"input_kind": "frame", "point": frame["point"]}
                    facts.append(dict(basis, scope="sampled_frames", point=frame["point"],
                                      source={"artifact_sha256": sha, "input_kind": "frame"}))
        if facts:
            record = validate_record({
                "schema": SCHEMA, "subject": {"kind": "media_view", "key": view["view_sha256"]},
                "observer": {"method": "manual", "name": "isolated source adjudication", "version": "1"},
                "facts": facts,
            }, view=identity, prepared_artifacts=artifacts)
            # The legacy reader adds its own condition-specific cue IDs out of band.
            # Unlabelled oracle observations enter through the same row reader.
            rows.append({"view": identity, "observation": record, "artifacts": artifacts,
                         "cues": [f"raw-observation-{i}" for i in range(len(facts))]})
    return rows


def summarize(plans, truth, references, cases):
    statuses = {"verified", "failed"}
    counters = Counter()
    disagreements = []
    for case_id, expected in truth.items():
        plan = plans[case_id]
        refs = references[case_id]
        auths = {(a["ad_id"], a["scope_id"]): a["status"] for a in plan["authorizations"]}
        for placement, verdict in refs.items():
            prediction = auths.get(placement, "missing")
            counters["exact_candidate_eligibility"] += prediction == verdict
            counters["scored_candidate_eligibility"] += 1
            counters["authorization_abstentions_on_known"] += prediction not in statuses
            counters["authorization_false_passes"] += prediction == "verified" and verdict == "failed"
            counters["authorization_false_rejections"] += prediction == "failed" and verdict == "verified"
        expected_amounts = {(ad, scope): amount for ad, scope, amount in expected["allocations"]}
        amounts = {(ad, scope): amount for ad, scope, amount in plan["allocations"]}
        complete = cases[case_id]["sample_complete"] and expected["state"] != "provisional"
        held = plan["state"] == "provisional"
        counters["cases"] += 1
        counters["known_cases"] += complete
        counters["abstentions"] += held
        counters["appropriate_abstentions"] += held and not complete
        counters["unnecessary_abstentions"] += held and complete
        counters["funded_cases"] += bool(amounts)
        funded_known = complete and bool(expected_amounts)
        counters["funded_case_denominator"] += funded_known
        counters["funded_cases_recovered"] += funded_known and bool(amounts.keys() & expected_amounts.keys())
        counters["constraint_violations"] += len(plan["violations"])
        counters["known_ineligible_funded_placements"] += sum(refs.get(p) == "failed" for p in amounts)
        if complete:
            missing = expected_amounts.keys() - amounts.keys()
            extra = amounts.keys() - expected_amounts.keys()
            exact = amounts == expected_amounts and not held
            delta = sum(abs(Fraction(str(expected_amounts.get(p, 0))) - Fraction(str(amounts.get(p, 0))))
                        for p in amounts.keys() | expected_amounts.keys())
            counters["exact_allocations"] += exact
            counters["false_positive_funding_cases"] += bool(extra)
            counters["false_negative_funding_cases"] += bool(missing)
            counters["false_positive_placements"] += len(extra)
            counters["false_negative_placements"] += len(missing)
            counters["absolute_placement_deviation_cents"] += int(delta * 100)
            counters["known_no_spend_cases"] += not expected_amounts
            counters["supported_no_spend"] += not expected_amounts and not amounts and not held
            if not exact:
                disagreements.append({"case_id": case_id, "prediction": plan["allocations"],
                                      "reference": expected["allocations"], "deviation_usd": float(delta)})
    return dict(counters), disagreements


def numerical_only(request, verified):
    from decision import placements, spend_model
    from evidence import Evidence
    from optimization import Rate, dollars, optimize_divisible
    from requirements import Requirements, Resolution

    req = Requirements.from_request(request)
    assert not req.booking.requires_discrete_terms
    with Evidence(DATASET, req.case_id) as source:
        items, _, _ = placements(source, req, reviewed_media=False)
    rates = {}
    authorizations = []
    unknown = False
    for item in items:
        scope, ad = item.key
        status = verified.get((ad, scope), "unresolved")
        item.authorization = Resolution(status)
        blockers = item.eligibility.blockers
        authorizations.append({"ad_id": ad, "scope_id": scope, "status": status, "blockers": blockers})
        if status == "verified" and not blockers and item.count and item.spend > 0:
            terms = item.economic_terms
            rates[item.key] = Rate(item.count / item.spend, terms.unit.contribution_per_outcome if terms else None,
                                   terms.unit.media_included if terms else False)
        unknown |= status == "unresolved" and set(blockers) <= {
            "placement authorization unverified", "signed creative clearance unverified",
        }
    model = spend_model(items, req.budget, req.booking)
    amounts, method = optimize_divisible(model, rates, req.objective)
    allocations = sorted([ad, scope, dollars(cents)] for (scope, ad), cents in amounts.items())
    remaining = dollars(model.budget - sum(amounts.values()))
    model.check_serialized([{"ad_variant_id": ad, "scope": {"scope_id": scope}, "allocation_usd": amount}
                            for ad, scope, amount in allocations], remaining, amounts)
    return {"allocations": allocations, "unallocated": remaining, "method": method,
            "state": "supported" if amounts else "provisional" if unknown else "legitimate_no_spend",
            "authorizations": authorizations, "violations": []}


def run():
    sys.path.insert(0, str(STUDY / "baseline/code"))

    from decisions_4b4 import decision_snapshot
    from evaluate_4b4 import (audited_claims, cited_proofs, evidence_metrics, fragments, linked_fact)
    from evidence import Evidence
    from evaluation.main import attach
    from evaluation.semantic import audit_scored_plan
    from main import read_requests, solve
    from observation_cache import ObservationCache, write_json
    from proof_media_4b4 import ScopedReviewGate

    sample, assessment, ref, hashes = load_study()
    cases = assessment["cases"]
    prior = read(STUDY / "initial_decisions.json")
    requests = read_requests(DATASET / "marketing_requests.csv", sorted(prior))
    references = {cid: {} for cid in prior}
    for vid, data in ref.items():
        for verdict in data["conditions"]:
            binding = assessment["bindings"][vid][verdict["index"]]
            references[binding["case_id"]][binding["ad_id"], binding["scope_id"]] = verdict["status"]
    assert sum(len(v) for v in references.values()) == 43
    assert all(value in {"verified", "failed"} for row in references.values() for value in row.values())
    before, after = ({r["id"]: r for r in read(STUDY / phase / "predictions.json")["views"]}
                     for phase in ("initial", "refined"))
    spatial = read(STUDY / "refined/verification_policy.json")
    evidence, misses = evidence_metrics(sample, ref, before, after, spatial)
    claim_audit = read(STUDY / "claim_audit.json")
    claim_metrics = audited_claims(sample, before, after, claim_audit)
    proofs = cited_proofs(sample, assessment, ref)
    raw = raw_oracle(sample, ref)

    def execute(db, request, traces, **kwargs):
        from main import compact_json

        def solve_once(row):
            plan, trace = solve(row, DATASET, **kwargs)
            traces[row["case_id"]] = {"trace": trace, "plan": plan}
            return plan, trace

        return json.loads(compact_json(decision_snapshot(solve_once, request, audit_scored_plan, db)))

    plans, traces = {"A": prior, "B": {}, "C": {}, "D": {}, "E": {}}, {"B": {}, "C": {}, "D": {}}
    with closing(attach(DATASET)) as db, patch.object(Evidence, "inspect_still", return_value=None):
        for config, mock in (
            ("B", patch("semantic.media_gate", return_value=None)),
            ("C", patch("reviewed_media.reviewed_rows", return_value=raw)),
            ("D", patch("semantic.media_gate", side_effect=ScopedReviewGate(proofs))),
        ):
            with mock:
                for row in requests:
                    cid = row["case_id"]
                    plans[config][cid] = execute(db, row, traces[config])
        independent = read(STUDY / "evaluation_detailed.json")["reference_plans"]
        for row in requests:
            cid = row["case_id"]
            result = numerical_only(row, references[cid])
            # Audit E against the published ledger rules using the canonical plan fields.
            verified_plan = traces["D"][cid]["plan"]
            emitted = [{"ad_variant_id": ad, "scope": {"scope_id": scope}, "allocation_usd": amount}
                       for ad, scope, amount in result["allocations"]]
            if emitted != verified_plan["allocations_json"]:
                # Retain any existing attribution fields for matching unchanged legs.
                fields = {(leg["ad_variant_id"], leg["scope"]["scope_id"], leg["allocation_usd"]): leg
                          for leg in verified_plan["allocations_json"]}
                emitted = [fields.get(tuple(leg), default) for leg, default in zip(result["allocations"], emitted)]
            numbers = dict(verified_plan, allocations_json=emitted, unallocated_budget_usd=result["unallocated"])
            result["violations"] = audit_scored_plan(db, row, numbers, traces["D"][cid]["trace"])
            plans["E"][cid] = result
    assert plans["A"] == plans["B"], [
        (cid, prior[cid], plans["B"][cid]) for cid in prior if prior[cid] != plans["B"][cid]
    ][:1]
    assert plans["D"] == independent, "The verified-condition arm failed to reproduce the published reference"

    metrics = {}
    for name, predictions in plans.items():
        metrics[name], differences = summarize(predictions, independent, references, cases)
        metrics[name]["deviations"] = differences
    write_json(OUT / "oracle_experiments.json", {
        "configurations": metrics, "plans": plans, "input_hashes": hashes,
        "perception": evidence, "claim_metrics": claim_metrics, "missed_facts": misses,
        "raw_oracle_records": len(raw), "raw_oracle_observations": sum(len(r["observation"]["facts"]) for r in raw),
        "normalized_condition_proofs": len(proofs), "sample_label": "previously evaluated development replay",
    })
    forensic = {cid: {"sample_complete": cases[cid]["sample_complete"],
                      "documentary_trace": traces["B"][cid], "oracle_trace": traces["D"][cid],
                      "comparisons": []} for cid in prior}
    initial_cache = ObservationCache(STUDY / "initial/observations")
    replay_cache = ObservationCache(STUDY / "refined/observations")
    for view in sample["views"]:
        vid = view["id"]
        first, later, first_ocr, later_ocr = fragments(view, before[vid], after[vid], initial_cache, replay_cache)
        later_ocr.extend(crop["ocr"] for crop in spatial.get(vid, {}).get("spatial_ocr", ()))
        for verdict in ref[vid]["conditions"]:
            binding = assessment["bindings"][vid][verdict["index"]]
            cid, ad, scope = (binding[k] for k in ("case_id", "ad_id", "scope_id"))
            required = [ref[vid]["facts"][i] for i in verdict["fact_indices"]]
            match = [[i for i, observed in enumerate(first) if linked_fact(observed, fact["anchors"])]
                     for fact in required]
            if all(fact["kind"] == "structured_record" for fact in required):
                divergence = "structured record interpretation"
            elif any(p["status"] != "unresolved" for p in plans["C"][cid]["authorizations"]
                     if (p["ad_id"], p["scope_id"]) == (ad, scope)):
                divergence = "check raw-oracle status in configured plan"
            elif not before[vid].get("record_key"):
                divergence = "primary extraction or validation missing"
            elif any(not indices for indices in match):
                divergence = "perception omission or incomplete observation"
            else:
                divergence = "condition interpretation and binding absent after extraction"
            event = next(e for e in traces["B"][cid]["trace"] if e["step"] == "placement_authorization"
                         and (e["ad_id"], e["scope_id"]) == (ad, scope))
            forensic[cid]["comparisons"].append({
                **binding, "view_id": vid, "reference": verdict, "required_evidence": required,
                "blind_matching_observation_indices": match, "blind_bound_observations": [],
                "blind_unmatched_evidence_indices": [i for i, indices in enumerate(match) if not indices
                                                       and required[i]["kind"] != "structured_record"],
                "blind_authorization": event, "first_divergence": divergence,
                "blind_observations": first, "replay_observations": later, "blind_ocr": first_ocr,
                "replay_ocr": later_ocr, "primary_claim_review": claim_audit["initial"].get(vid),
            })
    write_json(OUT / "failure_forensics.json", forensic)
    print(json.dumps({key: {k: v for k, v in row.items() if k != "deviations"} for key, row in metrics.items()}))


if __name__ == "__main__":
    run()
