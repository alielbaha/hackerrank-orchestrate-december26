"""Score a sealed autonomous replay in a separate, reference-aware process."""

from argparse import ArgumentParser
from collections import Counter, defaultdict
from contextlib import closing
from fractions import Fraction
import json
import re
from unittest.mock import patch

from condition_gate import BoundConditionGate
from conditions import Status, contains_text, text_tokens
from decisions_4b4 import decision_snapshot
from evaluate_4b4 import linked_fact
from evaluate_4b5 import DATASET, OUT, STUDY, load_study, read, summarize
from evidence import Evidence
from evaluation.main import attach
from evaluation.semantic import audit_scored_plan
from main import read_requests, solve
from observation_cache import ObservationCache, digest, key, position, write_json
from replay_4b5 import OUT as REPLAY


def family(text):
    patterns = (
        ("Catalog guide message", r"guide message"),
        ("Visual SKU attributes and exclusion", r"all-black|light upper"),
        ("App message and visual", r"app order browsing|early-access drop"),
        ("Product identification or composition", r"close-up|airpods"),
        ("Positioning and first-session context", r"battle royale|first-app-session|views-without-conversions"),
        ("Artwork text, pose or caption", r"dresser|anchoring"),
        ("Spoken or visual presenter framing", r"laptop"),
        ("Timed sequence or opening", r"before introducing|cast-led"),
        ("UI state, checkout or screen label", r"checkout|schedule|quick share|title card"),
        ("Offer text, qualifiers or exclusions", r"unpriced|price-led"),
    )
    return next((label for label, pattern in patterns if re.search(pattern, text, re.I)), "Other instruction")


def scored_probe(fact):
    return fact["funding_critical"] and fact["kind"] not in {"structured_record", "unverified_audio"} and (
        fact["confidence"] in {"high", "medium"} and bool(fact["anchors"])
    )


def evidence_diagnostic(sample, ref, forensics, packets):
    first_by_view = {}
    for case in forensics.values():
        for row in case["comparisons"]:
            first_by_view[row["view_id"]] = row["replay_observations"]
    counters, detail, confirmed_claims = Counter(), [], []
    for view in sample["views"]:
        vid = view["id"]
        folder = REPLAY / vid
        ocr_path = folder / "ocr.json"
        ocr = read(ocr_path) if ocr_path.exists() else {}
        local_path = OUT / "local_timing" / vid / "ocr.json"
        if local_path.exists():
            local = read(local_path)
            if local["asset_sha256"] != view["asset_sha256"]:
                raise ValueError("Local OCR scoped to the wrong asset")
            ocr.update({f"local_{name}": {**record["ocr"], "point": record["point"], "sha256": record["sha256"]}
                        for name, record in local["frames"].items()})
        observed = []
        for packet in packets:
            if packet["candidate"]["view_id"] != vid:
                continue
            modalities = {leaf["id"]: leaf["modality"] for leaf in packet["program"]["leaves"]}
            for attempt in (packet["first"], packet["second"]):
                for lid, raw in attempt["result"].items():
                    if (modalities.get(lid) not in {"image", "video"} or raw.get("finding") != "present"
                            or not isinstance(raw.get("detail"), str)):
                        continue
                    body, quote = raw["detail"], raw.get("quote") or ""
                    witnesses = [attempt["evidence"][tag] for tag in raw.get("witnesses", ())
                                 if tag in attempt["evidence"] and attempt["evidence"][tag]["medium"]
                                 in {"image", "frame", "video"}]
                    if witnesses:
                        observed.append({"status": "observed", "kind": "visible_detail", "value": body,
                                         "literal_text": quote, "witnesses": witnesses})
        baseline = first_by_view[vid]
        for fact in ref[vid]["facts"]:
            if not scored_probe(fact):
                continue
            timings = [Fraction(frame["original_ms"]) for frame in fact["frame_provenance"]]
            matched = [claim for claim in observed if linked_fact(claim, fact["anchors"])]
            literal = fact.get("literal_text")
            exact_ocr = [reading for reading in ocr.values() if literal and contains_text(reading["text"], literal)]
            replay_match = [claim for claim in baseline if linked_fact(claim, fact["anchors"])]
            retrieved = bool(matched or replay_match or exact_ocr)
            counters["decisive_reference_facts"] += 1
            counters["decisive_retrieved"] += retrieved
            counters["new_extractor_matched_without_replay"] += bool(matched or exact_ocr)
            if timings:
                counters["temporal_checkpoints"] += 1
                frame_hits = [str(position(frame["point"])) for claim in matched for frame in claim["witnesses"]
                              if "point" in frame and any(abs(position(frame["point"]) - t) <= 50 for t in timings)]
                ocr_hits = [str(position(reading["point"])) for reading in exact_ocr if "point" in reading
                            and any(abs(position(reading["point"]) - t) <= 50 for t in timings)]
                replay_precise = any(claim.get("interval_ms") and claim["interval_ms"][1] - claim["interval_ms"][0] <= 500
                                     and any(claim["interval_ms"][0] - 50 <= p <= claim["interval_ms"][1] + 50
                                             for p in timings) for claim in replay_match)
                counters["precise_temporal_matches"] += bool(frame_hits or ocr_hits or replay_precise)
                detail.append({"view": vid, "fact": fact["claim"], "independent_ms": list(map(str, timings)),
                               "exact_frame_matches": frame_hits, "exact_ocr_matches": ocr_hits,
                               "replay_precise": replay_precise})
        for claim in observed:
            if claim.get("literal_text") or claim["value"]:
                confirmed_claims.append({"view": vid, "observation": claim,
                                         "anchor_match": any(linked_fact(claim, f["anchors"])
                                                             for f in ref[vid]["facts"] if scored_probe(f))})
    counters["new_positive_media_statements"] = len(confirmed_claims)
    counters["independently_anchor_matched_statements"] = sum(a["anchor_match"] for a in confirmed_claims)
    return {"counts": dict(counters), "temporal": detail, "claim_anchor_review": confirmed_claims}


def edit_distance(reference, actual):
    row = list(range(len(actual) + 1))
    for n, expected in enumerate(reference, 1):
        next_row = [n]
        for i, word in enumerate(actual, 1):
            next_row.append(min(row[i] + 1, next_row[i-1] + 1, row[i-1] + (expected != word)))
        row = next_row
    return row[-1]


def audio_diagnostic(sample):
    trials = []
    for view in sample["views"]:
        vid = view["id"]
        path = OUT / "speech" / vid / "transcription.json"
        if not path.exists():
            continue
        local = read(path)
        if local["asset_sha256"] != view["asset_sha256"]:
            raise ValueError("Local transcript scoped to the wrong asset")
        expected = " ".join(r.get("transcript", "") for r in local["reports"]).strip()
        expected_words = text_tokens(expected).split()
        readings = {}
        for phase, field in (("initial", "record_key"), ("refined", "audio_record_key")):
            receipts = read(STUDY / phase / "predictions.json")["views"]
            receipt = next(item for item in receipts if item["id"] == vid)
            if not receipt.get(field):
                continue
            cache = ObservationCache(STUDY / phase / "observations")
            observation = cache.read(view["view_sha256"], receipt[field], view=view["view"]["identity"])
            readings[phase] = " ".join(f["literal_text"] for f in observation["facts"]
                                      if f["kind"] == "speech" and f.get("literal_text"))
        extra = REPLAY / vid / "audio.json"
        if extra.exists():
            for entry in read(extra)["reads"]:
                if isinstance(entry["output"].get("transcript"), str):
                    readings[entry["model"]] = entry["output"]["transcript"]
        trials.append({"view": vid, "local_transcript": expected, "human_gold_words": 0,
                       "local_word_denominator": len(expected_words), "readings": {
                           name: {"transcript": text, "edits": edit_distance(expected_words, text_tokens(text).split())}
                           for name, text in readings.items()}})
    return trials


def compare(packets):
    sample, original, ref, _ = load_study()
    oracle = read(OUT / "oracle_experiments.json")
    forensic = read(OUT / "failure_forensics.json")
    truth = oracle["plans"]["D"]
    cases = original["cases"]
    references = {cid: {(row["ad_id"], row["scope_id"]): row["reference"]["status"]
                       for row in case["comparisons"]} for cid, case in forensic.items()}
    gate = BoundConditionGate(packets)
    plans, traces = {}, {}
    with closing(attach(DATASET)) as db, patch.object(Evidence, "inspect_still", return_value=None):
        for row in read_requests(DATASET / "marketing_requests.csv", sorted(truth)):
            def run(request):
                plan, trace = solve(request, DATASET, reviewed_media=False, condition_gate=gate)
                traces[request["case_id"]] = trace
                return plan, trace
            plans[row["case_id"]] = decision_snapshot(run, row, audit_scored_plan, db)
    summary, differences = summarize(plans, truth, references, cases)
    matrix, abstentions = [], {}
    coverage = defaultdict(Counter)
    for cid, case in forensic.items():
        trace = traces[cid]
        auth = {(a["ad_id"], a["scope_id"]): a["status"] for a in plans[cid]["authorizations"]}
        conditions = {(e["ad_id"], e["scope_id"]): e for e in trace if e["step"] == "creative_conditions"}
        for comparison in case["comparisons"]:
            ad, scope = comparison["ad_id"], comparison["scope_id"]
            result = conditions.get((ad, scope))
            candidate_status = auth.get((ad, scope), "missing")
            output = result["result"]["status"] if result else "NO_VERIFIED_PACKET"
            expected = comparison["reference"]["status"]
            if result is None:
                directory = REPLAY / comparison["view_id"]
                token = key([cid, scope, ad, comparison["as_of"]])
                failure = directory / f"unsupported-{token}.json"
                if failure.exists() and read(failure)["type"] == "ValueError":
                    reason = "source interpretation did not validate"
                elif failure.exists() and read(failure)["type"] == "ProviderError":
                    reason = "condition interpretation service unavailable"
                else:
                    reason = "independent verification missing or outside admissible scope"
            elif candidate_status == expected:
                reason = "matched known authorization"
            elif output == Status.UNSUPPORTED_CONDITION:
                reason = "unsupported observable or incomplete source interpretation"
            elif output == Status.CONFLICTING:
                reason = "conflicting instructions or verified readings"
            elif output == Status.UNKNOWN:
                reason = "material source evidence or a valid witness binding is unresolved"
            else:
                reason = "incorrect condition or source interpretation"
            row = {"case_id": cid, "ad_id": ad, "scope_id": scope, "view_id": comparison["view_id"],
                   "family": family(comparison["condition"]), "instruction": comparison["condition"],
                   "reference": expected, "legacy_status": comparison["blind_authorization"]["status"],
                   "blind_first_divergence": comparison["first_divergence"],
                   "revised_authorization": candidate_status, "revised_condition_status": output,
                   "revised_failure_attribution": reason,
                   "revised_condition_trace": result}
            bucket = coverage[row["family"]]
            bucket["occurrences"] += 1
            bucket["legacy_decisive"] += row["legacy_status"] in ("verified", "failed")
            bucket["revised_packets_bound"] += result is not None
            bucket["revised_correct"] += candidate_status == expected
            bucket["revised_incorrect_or_open"] += candidate_status != expected
            if result:
                for leaf in result["conditions"].values():
                    bucket["atomic_conditions"] += 1
                    bucket["atomic_conditions_bound"] += bool(leaf["refs"]) and leaf["status"] in {
                        Status.SATISFIED, Status.CONTRADICTED}
            matrix.append(row)
        if plans[cid]["state"] == "provisional":
            obligation = next(e for e in trace if e["step"] == "obligations")
            reasons = Counter(row["revised_condition_status"] for row in matrix if row["case_id"] == cid)
            label = ("unselected competing source or remaining condition" if not case["sample_complete"]
                     else "condition interpretation, independent verification or evidence binding incomplete")
            abstentions[cid] = {"reason": label, "condition_states": dict(reasons), "obligations": obligation}
    evidence = evidence_diagnostic(sample, ref, forensic, packets)
    report = {"configuration": "F, development replay on the previously adjudicated sample",
              "metrics": summary, "deviations": differences, "plans": plans, "traces": traces,
              "evidence_binding": dict(coverage), "condition_coverage": matrix,
              "remaining_abstentions": abstentions, "evidence_diagnostic": evidence,
              "audio_diagnostic": audio_diagnostic(sample)}
    write_json(OUT / "autonomous_comparison.json", report)
    print(json.dumps(summary, indent=2))
    print(json.dumps(dict(coverage), indent=2))
    print(json.dumps(evidence["counts"], indent=2))


def audit_numerical(packets):
    from diagnose_4a import run

    gate = BoundConditionGate(packets)
    baseline = read(OUT.parent / "phase3b/diagnostic.json")

    def solve_replay(request, dataset, **options):
        return solve(request, dataset, condition_gate=gate, **options)

    # The audit needs the 500 documentary requests and only the already sealed packets.
    with patch("diagnose_4a.add_inventory"), patch("diagnose_4a.solve", side_effect=solve_replay):
        report, _ = run(DATASET, baseline)
    if report["failures"] or not report["serialized_contract_and_case_coverage"]:
        raise ValueError("The independent numerical audit found a failure")
    write_json(OUT / "numerical_audit_with_replay.json", report)
    print(json.dumps(report["totals"]))


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--numerical-audit", action="store_true", help="Also audit serialized decisions for all requests.")
    args = parser.parse_args()
    path = REPLAY / "packets.json"
    manifest = read(REPLAY / "freeze.json")
    if (manifest["packets_sha256"] != digest(path) or manifest["reference_read_probe"] != "denied"
            or manifest["source_sha256"] != digest(REPLAY / "input.json")):
        raise ValueError("The autonomous replay is unsealed or failed isolation")
    packets = read(path)
    compare(packets)
    if args.numerical_audit:
        audit_numerical(packets)
