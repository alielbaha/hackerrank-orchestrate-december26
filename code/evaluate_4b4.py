"""Reconcile sealed predictions with independent source evidence and numerical decisions."""

from collections import Counter, defaultdict
from contextlib import closing
from fractions import Fraction
import json
import re
import unicodedata
from unittest.mock import patch

from decisions_4b4 import decision_snapshot
from evidence import DATASET, Evidence
from evaluation.main import attach
from evaluation.semantic import audit_scored_plan
from main import read_requests
from historical import solve
from observation_cache import ObservationCache, digest
from proof_media_4b4 import Proof, ScopedReviewGate
from requirements import Resolution
from select_4b4 import OUT, freeze


def normalized(text):
    text = unicodedata.normalize("NFKC", str(text or "")).casefold()
    return " ".join(re.findall(r"\w+", text, re.UNICODE))


def contains(text, phrase):
    target = normalized(phrase)
    return bool(target and f" {target} " in f" {normalized(text)} ")


def linked_fact(f, refs):
    blob = f"{f.get('literal_text') or ''} {f.get('value') or ''}"
    if f.get("status") != "observed" or f.get("kind") in {"speech", "audio"}:
        return False
    return any(group and all(contains(blob, term) for term in group) for group in refs)


def percent(num, den):
    return {"count": num, "denominator": den, "percent": round(100*num/den, 1) if den else None}


def seal_references(sample, assessment):
    paths = sorted(OUT.glob("reference_?.json"))
    raw = {}
    for path in paths:
        items = json.loads(path.read_bytes())
        if set(items) & set(raw):
            raise ValueError("A reference view appears in two adjudication files")
        raw.update(items)
    ids = {r["id"] for r in sample["views"]}
    if set(raw) != ids:
        raise ValueError("Independent reference coverage is incomplete")
    for item in sample["views"]:
        view_id = item["id"]
        row = raw[view_id]
        path = OUT / "reference_sources" / view_id / "source.json"
        witness = json.loads(path.read_bytes())
        if witness["asset_sha256"] != item["asset_sha256"]:
            raise ValueError("A reference points to a different media asset")
        frames = {f["ordinal"]: f for f in witness.get("frames", [])}
        for fact in row["facts"]:
            if fact["confidence"] not in {"high", "medium", "low"}:
                raise ValueError("A reference is missing a recognized confidence label")
            fact["source_sha256"] = item["asset_sha256"]
            fact["frame_provenance"] = [frames[int(i)] for i in fact.get("frame_ordinals", ())]
            if item["image"]:
                fact["render_sha256"] = witness["image_sha256"]
        seen = {c["index"] for c in row["conditions"]}
        if seen != set(range(len(assessment["bindings"][view_id]))) or len(seen) != len(row["conditions"]):
            raise ValueError("Independent reference condition coverage differs from the frozen sample")
        for c in row["conditions"]:
            if c["status"] not in {"unresolved", "verified", "failed"} or not c["reason"].strip():
                raise ValueError("A reference verdict lacks provenance detail")
            for index in c["fact_indices"]:
                if type(index) is not int or not 0 <= index < len(row["facts"]):
                    raise ValueError("A condition cites an invalid reference fact")
    freeze(OUT / "adjudicated_reference.json", raw)
    freeze(OUT / "adjudication_freeze.json", {"sources_sha256": {p.name: digest(p) for p in paths},
           "reference_sha256": digest(OUT / "adjudicated_reference.json"), "views": len(raw)})
    return raw


def cited_proofs(sample, assessment, references, *, remove=None):
    grouped = defaultdict(list)
    for item in sample["views"]:
        view_id = item["id"]
        row = references[view_id]
        for verdict in row["conditions"]:
            binding = assessment["bindings"][view_id][verdict["index"]]
            facts = [row["facts"][i] for i in verdict["fact_indices"] if (view_id, i) != remove]
            model = item["view"]["identity"]
            key = (binding["case_id"], binding["scope_id"], binding["ad_id"])
            scoped = all(f["source_sha256"] == item["asset_sha256"] and (
                f.get("render_sha256") or f.get("frame_provenance") or f["kind"] == "structured_record") for f in facts)
            if len(facts) != len(verdict["fact_indices"]) or not facts or not scoped or verdict["status"] == "unresolved":
                grouped[key].append(None)
            else:
                grouped[key].append(Proof(binding["case_id"], binding["scope_id"], binding["ad_id"], binding["as_of"],
                                          binding["limit_id"], binding["signed_rule"], item["view"]["reference"]["path"],
                                          item["view_sha256"], model, Resolution(verdict["status"]), verdict["reason"],
                                          tuple(binding["segment_ids"])))
    return [proof for options in grouped.values() if None not in options for proof in options]


def decisions(requests, proofs):
    review = ScopedReviewGate(proofs)
    with (closing(attach(DATASET)) as db, patch.object(Evidence, "inspect_still", return_value=None),
          patch("semantic.media_gate", side_effect=review)):
        return {r["case_id"]: decision_snapshot(solve, r, audit_scored_plan, db) for r in requests}


def exact_decisions(predictions, truth, case_map, case_media):
    counters = defaultdict(Counter)
    deviations = []
    for cid, expected in truth.items():
        guess = predictions[cid]
        counters_for_case = [counters["all"], counters[case_media[cid]]]
        exact = expected["allocations"] == guess["allocations"]
        known = case_map[cid]["sample_complete"] and expected["state"] != "provisional"
        actual_auth = {(a["ad_id"], a["scope_id"]): a["status"] for a in guess["authorizations"]}
        eligible = [a for a in expected["authorizations"] if a["status"] in {"verified", "failed"}]
        denied = sum(actual_auth.get((a["ad_id"], a["scope_id"])) != a["status"] for a in eligible)
        expected_funds = {(ad, scope): amount for ad, scope, amount in expected["allocations"]}
        emitted_funds = {(ad, scope): amount for ad, scope, amount in guess["allocations"]}
        extra = emitted_funds.keys() - expected_funds.keys()
        missing = expected_funds.keys() - emitted_funds.keys()
        delta = sum(abs(expected_funds.get(arm, 0) - emitted_funds.get(arm, 0))
                    for arm in expected_funds.keys() | emitted_funds.keys())
        for c in counters_for_case:
            c["cases"] += 1
            c["decidable_cases"] += int(known)
            c["unresolved_cases"] += not known
            c["known_candidate_eligibility"] += len(eligible)
            c["exact_candidate_eligibility"] += len(eligible) - denied
            c["funded_cases"] += bool(guess["allocations"])
            c["actionable_cases"] += guess["state"] != "provisional"
            c["exact_allocation"] += known and exact
            c["false_positive_funding"] += known and bool(extra)
            c["false_negative_funding"] += known and bool(missing)
            c["false_positive_placements"] += len(extra) if known else 0
            c["false_negative_placements"] += len(missing) if known else 0
            c["incorrectly_confirmed_no_spend"] += (known and bool(expected["allocations"]) and
                                                     guess["state"] == "legitimate_no_spend")
            c["appropriate_abstentions"] += not known and guess["state"] == "provisional"
            c["unnecessary_abstentions"] += known and guess["state"] == "provisional"
            c["absolute_budget_deviation_usd"] += delta if known else 0
        if known and not exact:
            deviations.append({"case_id": cid, "actual_allocations": guess["allocations"],
                               "reference_allocations": expected["allocations"], "amount_deviation_usd": delta})
    results = {key: {**count,
                     "exact_eligibility_rate": percent(count["exact_candidate_eligibility"], count["known_candidate_eligibility"]),
                     "exact_allocation_rate": percent(count["exact_allocation"], count["decidable_cases"]),
                     "actionable_coverage": percent(count["actionable_cases"], count["cases"])}
               for key, count in counters.items()}
    return results, deviations


def fragments(record, before, after, pre_cache, post_cache):
    view = record["view_sha256"]
    first = []
    for label in ("record_key", "targeted_record_key"):
        if before.get(label):
            first.extend(pre_cache.read(view, before[label], view=record["view"]["identity"])["facts"])
    later = first.copy()
    if after.get("record_key"):
        later.extend(post_cache.read(view, after["record_key"], view=record["view"]["identity"])["facts"])
    for branch in after.get("branches", ()):
        if branch.get("record_key"):
            later.extend(post_cache.read(view, branch["record_key"], view=record["view"]["identity"])["facts"])
    first_ocr = [before.get("ocr", {})] + [f.get("ocr", {}) for f in before.get("frames", ())]
    later_ocr = first_ocr + [after.get("ocr", {})] + [f.get("ocr", {}) for b in after.get("branches", ()) for f in b["frames"]]
    return first, later, first_ocr, later_ocr


def evidence_metrics(sample, refs, before, after, spatial):
    pre_cache = ObservationCache(OUT / "initial/observations")
    post_cache = ObservationCache(OUT / "refined/observations")
    counters = defaultdict(Counter)
    misses = defaultdict(list)
    for record in sample["views"]:
        view_id = record["id"]
        ref = refs[view_id]
        first, later, first_ocr, later_ocr = fragments(record, before[view_id], after[view_id], pre_cache, post_cache)
        later_ocr.extend(crop["ocr"] for crop in spatial.get(view_id, {}).get("spatial_ocr", ()))
        facts = [f for f in ref["facts"] if f["funding_critical"] and f["kind"] not in {"structured_record", "unverified_audio"}
                 and f["confidence"] in {"high", "medium"} and f["anchors"]]
        for phase, observed, ocr in (("before", first, first_ocr), ("after", later, later_ocr)):
            for grouping in ("all", record["view"]["identity"]["modality"]):
                totals = counters[phase, grouping]
                totals["views"] += 1
                totals["views_with_observations"] += bool(observed)
                for fact in facts:
                    matches = [o for o in observed if linked_fact(o, fact["anchors"])]
                    totals["decisive_references"] += 1
                    totals["decisive_retrieved"] += bool(matches)
                    if not matches and grouping == "all":
                        misses[phase].append({"view_id": view_id, "claim": fact["claim"]})
                    if literal := fact.get("literal_text"):
                        totals["ocr_checkpoints"] += 1
                        totals["ocr_exact_text"] += any(contains(o.get("text"), literal) for o in ocr)
                    points = [float(Fraction(f["original_ms"])) for f in fact["frame_provenance"]]
                    if points:
                        totals["temporal_checkpoints"] += 1
                        totals["temporal_verified"] += any(
                            o.get("interval_ms") and o["interval_ms"][1] - o["interval_ms"][0] <= 500
                            and any(o["interval_ms"][0] - 50 <= p <= o["interval_ms"][1] + 50 for p in points)
                            for o in matches)
    return {phase: {medium: {**v, "decisive_recall": percent(v["decisive_retrieved"], v["decisive_references"]),
                              "view_coverage": percent(v["views_with_observations"], v["views"]),
                              "ocr_exact_rate": percent(v["ocr_exact_text"], v["ocr_checkpoints"]),
                              "temporal_rate": percent(v["temporal_verified"], v["temporal_checkpoints"])}
                    for (name, medium), v in counters.items() if name == phase}
            for phase in ("before", "after")}, dict(misses)


def audited_claims(sample, before, after, audit):
    counters = defaultdict(Counter)
    for entry in sample["views"]:
        label = entry["id"]
        kind = entry["view"]["identity"]["modality"]
        for phase, items, receipts in (("initial", audit["initial"], before), ("recovered", audit["recovered"], after)):
            if label not in items:
                continue
            row = items[label]
            record_key = receipts[label].get("record_key")
            facts = []
            if record_key:
                name = "initial" if phase == "initial" else "refined"
                record = ObservationCache(OUT / name / "observations").read(entry["view_sha256"], record_key,
                                                                            view=entry["view"]["identity"])
                facts = record["facts"]
            labels = row["labels"]
            if len(labels) != len(facts) or set(labels) - {"S", "U", "C"}:
                raise ValueError("The claim audit count does not match the frozen primary facts")
            critical = [labels[i] for i in row["decisive_claim_indices"]]
            for run in ("before", "after") if phase == "initial" else ("after",):
                for medium in ("all", kind):
                    values = counters[run, medium]
                    values["primary_claims"] += len(labels)
                    values["supported"] += labels.count("S")
                    values["unverified"] += labels.count("U")
                    values["contradicted"] += labels.count("C")
                    values["decisive_claims"] += len(critical)
                    values["supported_decisive_claims"] += critical.count("S")
    return {run: {medium: {**c, "decisive_precision": percent(c["supported_decisive_claims"], c["decisive_claims"]),
                            "unsupported_rate": percent(c["unverified"] + c["contradicted"], c["primary_claims"]),
                            "contradiction_rate": percent(c["contradicted"], c["primary_claims"])}
                  for (name, medium), c in counters.items() if name == run}
            for run in ("before", "after")}


def sensitivity(sample, assessment, references, requests, reference):
    cases_by_fact = defaultdict(set)
    for label, row in references.items():
        for verdict in row["conditions"]:
            if verdict["status"] == "verified":
                binding = assessment["bindings"][label][verdict["index"]]
                for i in verdict["fact_indices"]:
                    cases_by_fact[label, i].add(binding["case_id"])
    trials = []
    for dropped, cases in sorted(cases_by_fact.items()):
        affected = [request for request in requests if request["case_id"] in cases]
        if not affected:
            continue
        fresh = decisions(affected, cited_proofs(sample, assessment, references, remove=dropped))
        trials.append({"dropped": dropped, "cases": sorted(fresh),
                       "changed_allocations": [key for key, plan in fresh.items()
                                               if plan["allocations"] != reference[key]["allocations"]],
                       "violations": [key for key, plan in fresh.items() if plan["violations"]]})
    return trials


def evaluate():
    sample = json.loads((OUT / "selection.json").read_bytes())
    assessment = json.loads((OUT / "adjudication_inputs.json").read_bytes())
    reference_file = OUT / "adjudicated_reference.json"
    refs = (json.loads(reference_file.read_bytes()) if reference_file.exists() else seal_references(sample, assessment))
    prior = json.loads((OUT / "initial_decisions.json").read_bytes())
    requests = read_requests(DATASET / "marketing_requests.csv", sorted(prior))
    proofs = cited_proofs(sample, assessment, refs)
    reference = decisions(requests, proofs)
    modalities = {v["view_sha256"]: v["view"]["identity"]["modality"] for v in sample["views"]}
    case_media = {}
    for cid in prior:
        media = {modalities[key] for key in assessment["cases"][cid]["views"] if key in modalities}
        case_media[cid] = next(iter(media)) if len(media) == 1 else "mixed"
    result, misses = exact_decisions(prior, reference, assessment["cases"], case_media)
    before = {r["id"]: r for r in json.loads((OUT / "initial/predictions.json").read_bytes())["views"]}
    after = {r["id"]: r for r in json.loads((OUT / "refined/predictions.json").read_bytes())["views"]}
    policy = OUT / "refined/verification_policy.json"
    spatial = json.loads(policy.read_bytes()) if policy.exists() else {}
    evidence, missed_facts = evidence_metrics(sample, refs, before, after, spatial)
    claim_audit = json.loads((OUT / "claim_audit.json").read_bytes())
    post = decisions(requests, [])
    post_metrics, _ = exact_decisions(post, reference, assessment["cases"], case_media)
    return {"decision_metrics": result, "decision_deviations": misses, "evidence_metrics": evidence,
            "post_decision_metrics": post_metrics, "claim_metrics": audited_claims(sample, before, after, claim_audit),
            "missed_reference_facts": missed_facts, "reference_plans": reference, "proofs": len(proofs),
            "sensitivity": sensitivity(sample, assessment, refs, requests, reference),
            "adjudicated_conditions": dict(Counter(c["status"] for row in refs.values() for c in row["conditions"]))}


if __name__ == "__main__":
    data = evaluate()
    freeze(OUT / "evaluation_detailed.json", data)
    print(json.dumps({k: data[k] for k in ("proofs", "adjudicated_conditions")}, indent=2))
