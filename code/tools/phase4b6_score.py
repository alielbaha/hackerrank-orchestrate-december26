"""Score a sealed Phase 4B.6 run using only the existing development reference."""

from argparse import ArgumentParser
from collections import Counter, defaultdict
from contextlib import closing
import csv
from fractions import Fraction
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from compare_4b5 import scored_probe
from conditions import contains_text
from decisions_4b4 import decision_snapshot
from evaluate_4b4 import linked_fact
from evaluate_4b5 import DATASET, OUT, load_study, read, summarize
from evaluation.main import attach
from evaluation.run import evaluate as evaluate_contract
from evaluation.semantic import audit_scored_plan
from main import compact_json, read_requests, write_csv
from observation_cache import digest, write_json
from production.usage import usage_report


def score(run):
    seal = read(run / "freeze.json")
    if seal["reference_read_probes"] != "denied" or any(
            digest(run / name) != checksum for name, checksum in seal["cases"].items()):
        raise ValueError("The result must be frozen before scoring")
    plans = {Path(name).stem: read(run / name) for name in seal["cases"]}
    sample, original, reference, _ = load_study()
    oracle = read(OUT / "oracle_experiments.json")["plans"]["D"]
    forensic = read(OUT / "failure_forensics.json")
    truth = {case_id: oracle[case_id] for case_id in plans}
    references = {case_id: {(row["ad_id"], row["scope_id"]): row["reference"]["status"]
                            for row in forensic[case_id]["comparisons"]} for case_id in plans}
    snapshots, residuals, counts = {}, [], Counter()
    by_view = defaultdict(list)
    readings_by_view = defaultdict(list)
    with closing(attach(DATASET)) as db:
        for request in read_requests(DATASET / "marketing_requests.csv", sorted(plans)):
            case_id = request["case_id"]
            candidate = plans[case_id]
            trace = candidate["trace"]
            snapshots[case_id] = decision_snapshot(lambda _: (candidate["plan"], trace), request, audit_scored_plan, db)
            authorizations = {(row["ad_id"], row["scope_id"]): row for row in trace
                              if row["step"] == "placement_authorization"}
            for record in forensic[case_id]["comparisons"]:
                candidate_key = record["ad_id"], record["scope_id"]
                actual = authorizations[candidate_key]
                if actual["status"] != references[case_id][candidate_key]:
                    residuals.append({"case_id": case_id, "ad_id": actual["ad_id"], "scope_id": actual["scope_id"],
                                      "expected": references[case_id][candidate_key], "actual": actual["status"],
                                      "category": actual["category"], "detail": actual["detail"]})
                view_id = record["view_id"]
                for event in trace:
                    if event["step"] != "creative_observations" or (event["ad_id"], event["scope_id"]) != candidate_key:
                        continue
                    evidence = event["evidence"]
                    readings_by_view[view_id].extend(row for row in evidence.values() if row.get("ocr"))
                    for fact in event["observations"]:
                        if fact["verdict"] not in {"present", "contrary"}:
                            continue
                        bound = [evidence[key] for key in fact["witnesses"] if key in evidence and
                                 evidence[key]["role"] in {"video", "image", "frame"}]
                        if bound:
                            by_view[view_id].append({"status": "observed", "kind": "visible_detail",
                                                     "value": fact["detail"], "literal_text": fact["quote"],
                                                     "witnesses": bound, "points_ms": fact["points_ms"]})
    summary, differences = summarize(snapshots, truth, references, original["cases"])
    visible_views = {record["view_id"] for cid in plans for record in forensic[cid]["comparisons"]}
    checkpoints = []
    for view in sample["views"]:
        vid = view["id"]
        if vid not in visible_views:
            continue
        for fact in reference[vid]["facts"]:
            if not scored_probe(fact):
                continue
            known_times = [Fraction(frame["original_ms"]) for frame in fact["frame_provenance"]]
            observations = by_view[vid]
            matched = [row for row in observations if linked_fact(row, fact["anchors"])]
            literal = fact.get("literal_text")
            ocr = [w for w in readings_by_view[vid] if literal and contains_text(w["ocr"], literal)]
            timed = [w["original_ms"] for row in matched for w in row["witnesses"] if w["original_ms"] is not None]
            timed.extend(w["original_ms"] for w in ocr if w["original_ms"] is not None)
            exact = [ms for ms in timed if any(abs(Fraction(str(ms)) - point) <= 50 for point in known_times)]
            counts["facts"] += 1
            counts["recovered"] += bool(matched or ocr)
            counts["timed"] += bool(known_times)
            counts["precise"] += bool(exact)
            checkpoints.append({"view_id": vid, "reference": fact["claim"], "retrieved": bool(matched or ocr),
                                "exact_ms": sorted(set(exact)), "timed": bool(known_times)})
    return {"summary": summary, "differences": differences, "evidence": dict(counts),
            "residual_categories": dict(Counter(row["category"] for row in residuals)),
            "residuals": residuals, "checkpoints": checkpoints, "plans": snapshots}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--contract-audit", action="store_true")
    args = parser.parse_args()
    report = score(args.run)
    write_json(args.run / "scored.json", report)
    print(report["summary"], report["evidence"], report["residual_categories"])
    if args.contract_audit:
        receipts = read(args.run / "freeze.json")["cases"]
        ids = sorted(Path(name).stem for name in receipts)
        rows = read_requests(DATASET / "marketing_requests.csv", ids)
        verified = [read(args.run / f"{case_id}.json") for case_id in ids]
        folder = args.run / "contract-audit"
        folder.mkdir(exist_ok=True)
        requests, output = folder / "sample_requests.csv", folder / "sample_plans.csv"
        with requests.open("w", encoding="utf-8", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=list(rows[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        write_csv(output, [entry["plan"] for entry in verified])
        events = [event for entry in verified for event in entry["trace"]]
        trace, usage = folder / "trace.jsonl", folder / "usage_report.md"
        trace.write_text("".join(compact_json(event) + "\n" for event in events), encoding="utf-8", newline="\n")
        usage.write_text(usage_report(events, len(rows), digest(output)), encoding="utf-8", newline="\n")
        write_json(folder / "run.json", {"case_ids": ids, "output_sha256": digest(output),
                                         "trace_sha256": digest(trace), "usage_sha256": digest(usage)})
        print("Contract audit", evaluate_contract(DATASET, requests, output, folder))


if __name__ == "__main__":
    main()
