"""Verify difficult, frozen semantic evidence with high-effort Luna."""

from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from observation_cache import digest, write_json
from production.gemini import ModelCalls, ModelError
from production.luna import Luna, credential
from production.prompts import HYBRID_CERTIFY
from production.rules import CERTIFICATES
from tools.phase4b7_sample import ROOT, read


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    source = ROOT / "development/phase4b6/certified"
    seal = read(source / "freeze.json")
    probes = []
    for case in ("case_228", "case_276", "case_536", "case_61"):
        name = f"{case}.json"
        path = source / name
        if digest(path) != seal["cases"][name]:
            raise ValueError("The machine-generated semantic evidence changed")
        events = read(path)["trace"]
        for event in events:
            if event["step"] != "semantic_certificate":
                continue
            proof = next(row for row in events if row["step"] == "creative_conditions"
                         and row["ad_id"] == event["ad_id"] and row["scope_id"] == event["scope_id"])
            anchors = {row["id"]: row["anchor"] for row in proof["interpretation"]["conditions"]}
            payload = [{**row, "authority_clause": anchors[row["id"]]} for row in event["conditions"]]
            probes.append((case, event["ad_id"], payload))
    luna = Luna(credential("OPENAI_API_KEY", ROOT))
    luna.client = luna.connect()

    def probe(effort, case, ad, payload):
        receipts = []
        def record(step, **event):
            receipts.append({"step": step, **event})
        calls = ModelCalls(luna, {"reasoning": [("gpt-6-luna", effort)]}, attempts=1)
        row = {"effort": effort, "case_id": case, "ad_id": ad}
        try:
            result = calls.run(record, "same_evidence_effort_probe", HYBRID_CERTIFY,
                               {"conditions": payload}, (), CERTIFICATES, lambda data: data)
            row["checks"] = result["checks"]
        except ModelError as exc:
            row["failure"] = str(exc)
        row["usage"] = receipts
        return row
    with ThreadPoolExecutor(max_workers=10) as workers:
        jobs = [workers.submit(probe, "high", *entry) for entry in probes]
        report = [job.result() for job in jobs]
    write_json(args.output, report)
    print(f"Reviewed {len(probes)} fixed evidence packets with high-effort Luna.")


if __name__ == "__main__":
    main()
