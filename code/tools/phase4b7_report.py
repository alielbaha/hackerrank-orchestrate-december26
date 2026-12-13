"""Compare frozen benchmark arms and attribute every remaining authorization miss."""

from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evaluate_4b5 import OUT, read
from observation_cache import digest, write_json
from tools.phase4b6_score import score


def review_arm(folder, baseline):
    seal = read(folder / "freeze.json")
    traces = {}
    calls = Counter()
    unknown_spend = 0
    for name, sha in seal["cases"].items():
        if digest(folder / name) != sha:
            raise ValueError("Benchmark case changed after sealing")
        case = Path(name).stem
        recorded = read(folder / name)
        traces[case] = recorded["trace"]
        for event in recorded["trace"]:
            if event["step"] == "model_call":
                if event["provider"] == "OpenAI" and event["effort"] != "high":
                    raise ValueError("An unexpected Luna effort entered the benchmark")
                calls[event["provider"], event["task"], event["status"]] += 1
        known = baseline[case]
        unknown_spend += sum(known.get((line["ad_variant_id"], line["scope"]["scope_id"])) != "verified"
                             for line in recorded["plan"]["allocations_json"])
    summary = score(folder)
    summary["unknown_or_ineligible_funded_placements"] = unknown_spend
    summary["call_attempts"] = [{"provider": provider, "stage": task, "status": status, "count": total}
                                for (provider, task, status), total in sorted(calls.items())]
    for miss in summary["residuals"]:
        rows = [row for row in traces[miss["case_id"]]
                if (row.get("ad_id"), row.get("scope_id")) == (miss["ad_id"], miss["scope_id"])]
        compiled = next((row for row in rows if row["step"] == "creative_conditions"), {})
        program = compiled.get("interpretation", {})
        results = compiled.get("conditions", {})
        miss["unresolved_conditions"] = [
            {"id": element["id"], "medium": element["medium"], "test": element["test"],
             "authority": element["anchor"], "finding": results.get(element["id"], {})}
            for element in program.get("conditions", [])
            if results.get(element["id"], {}).get("status") not in {"SATISFIED", "CONTRADICTED"}
        ]
        miss["technical_attempts"] = [
            {name: row.get(name) for name in ("task", "model", "status", "code")}
            for row in rows if row["step"] == "model_call" and row["status"] != "ok"
        ]
    return summary


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("benchmark", type=Path)
    parser.add_argument("--targeted", choices=("C", "C-batched", "C-resumed"), default="C")
    args = parser.parse_args()
    forensic = read(OUT / "failure_forensics.json")
    baseline = {case: {(row["ad_id"], row["scope_id"]): row["reference"]["status"]
                      for row in entry["comparisons"]} for case, entry in forensic.items()}
    paths = {"B": "B", "C": args.targeted, "D": "D", "D-repeat": "D-repeat"}
    results = {name: review_arm(args.benchmark / path, baseline) for name, path in paths.items()}
    prefix = "final-" if args.targeted != "C" else ""
    write_json(args.benchmark / f"{prefix}comparison.json", results)
    lines = ["# High-only failure attribution", "", "Each row traces a known authorization mismatch.", ""]
    for arm, result in results.items():
        lines.extend((f"## {arm}", "", "| Case | Placement | Expected | Observed | First residue | Evidence |",
                      "| --- | --- | --- | --- | --- | --- |"))
        for row in result["residuals"]:
            detail = " ".join(row["detail"].replace("|", "/").split())
            conditions = ", ".join(f"{leaf['medium']}/{leaf['test']}" for leaf in row["unresolved_conditions"])
            errors = ", ".join(str(event["code"]) for event in row["technical_attempts"])
            extra = " · ".join(detail for detail in (detail, conditions, errors) if detail)
            lines.append(f"| {row['case_id']} | {row['ad_id']} / {row['scope_id']} | {row['expected']} | "
                         f"{row['actual']} | {row['category']} | {extra} |")
        lines.append("")
    previous = read(OUT.parent / "phase4b6/certified/scored.json")
    lines.extend(("## Phase 4B.6 residuals followed into both cold passes", "",
                  "| Case | Ad | Prior failure | Expected | Cold pass 1 | Cold pass 2 |",
                  "| --- | --- | --- | --- | --- | --- |"))
    for old in previous["residuals"]:
        choices = []
        for arm in ("D", "D-repeat"):
            rows = results[arm]["plans"][old["case_id"]]["authorizations"]
            choices.append(next((row["status"] for row in rows if row["ad_id"] == old["ad_id"]
                                 and row["scope_id"] == old["scope_id"]), "missing"))
        lines.append(f"| {old['case_id']} | {old['ad_id']} | {old['category']} | {old['expected']} | "
                     f"{choices[0]} | {choices[1]} |")
    (args.benchmark / f"{prefix}failure-attribution.md").write_text("\n".join(lines),
                                                                  encoding="utf-8", newline="\n")
    for name, result in results.items():
        s, e = result["summary"], result["evidence"]
        print(name, s["exact_candidate_eligibility"], s["exact_allocations"], e["recovered"], e["precise"],
              s["authorization_false_passes"], result["unknown_or_ineligible_funded_placements"])


if __name__ == "__main__":
    main()
