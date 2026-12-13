"""Compare Gemini authority compilation on original synthetic prompts."""

from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from conditions import Evaluation, Status
from observation_cache import write_json
from production.gemini import BatchedGemini, Gemini, ModelCalls, ModelError
from production.prompts import COMPILE
from production.rules import PROGRAM, Medium, Test, evaluate, record_test, validate_program


CASES = [
    ("grant", "Release the Greywing slot on condition that the caption explains its four-year extended warranty."),
    ("expiry", "Run the Moss Circuit movie only when its served cut is shorter than 4.5 seconds."),
    ("order", "The VantaLoom footage must show the bead reaching the gate before the gate closes."),
    ("package", "The Iroko shipper must show an empty cart in the film and use the CTA label “View itinerary”."),
]


def check(name, result):
    raw, (leaves, roots, standalone, _) = result
    if name == "grant":
        failed = {lid: Evaluation(Status.CONTRADICTED, "Synthetic contrary observation.") for lid in leaves}
        return (any(entry["mode"] == "permission" for entry in raw["authorities"]) and
                any(leaf.medium == Medium.COPY for leaf in leaves.values()) and
                evaluate(roots, failed, standalone).status == Status.CONTRADICTED)
    if name == "expiry":
        lengths = [leaf for leaf in leaves.values() if leaf.test == Test.DURATION]
        return bool(lengths) and all(record_test(leaf, (), ((600, 5099),), ()).status == Status.SATISFIED and
                                     record_test(leaf, (), ((600, 5100),), ()).status == Status.CONTRADICTED
                                     for leaf in lengths)
    if name == "order":
        return any(leaf.test == Test.BEFORE and leaf.medium == Medium.VIDEO for leaf in leaves.values())
    if name == "package":
        media = {leaf.medium for leaf in leaves.values()}
        return {Medium.VIDEO, Medium.CTA} <= media and any(
            leaf.medium == Medium.CTA and leaf.test == Test.LITERAL for leaf in leaves.values())
    return False


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        key = next(line.split("=", 1)[1].strip().strip("\"'") for line in
                   Path(".env").read_text(encoding="utf-8").splitlines() if line.startswith("GEMINI_API_KEY="))
    models = ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3-flash-preview",
              "gemini-3.8-flash", "gemini-3.1-pro-preview")
    transport = BatchedGemini(Gemini(key, timeout=45), size=4)
    def probe(model, name, authority):
        calls = ModelCalls(transport, {"reasoning": [(model, "LOW")]}, attempts=1)
        sources = {name: authority}
        seed = {"sources": sources, "candidate": "test-ad", "as_of": "2026-01-01", "scope": {},
                "attachment_types": ["video"] if name != "grant" else []}
        trace = []
        def record(step, **event):
            trace.append({"step": step, **event})
        try:
            parsed = calls.run(record, "synthetic_authority_probe", COMPILE, seed, (), PROGRAM,
                               lambda raw: (raw, validate_program(raw, sources)))
            verdict = "PASS" if check(name, parsed) else "MISMATCH"
        except ModelError as exc:
            verdict = f"{exc.category}/{exc.code}"
        return {"model": model, "probe": name, "verdict": verdict, "trace": trace}
    with ThreadPoolExecutor(max_workers=20) as pool:
        future = [pool.submit(probe, model, *case) for model in models for case in CASES]
        rows = [item.result() for item in future]
    summary = {model: dict(Counter(row["verdict"] for row in rows if row["model"] == model)) for model in models}
    write_json(args.report, {"summary": summary, "results": rows})
    print(summary)


if __name__ == "__main__":
    main()
