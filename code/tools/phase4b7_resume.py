"""Seal a development-only targeted arm using a matching rerun for missing cases."""

from argparse import ArgumentParser
from pathlib import Path
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from observation_cache import digest, write_json
from tools.phase4b7_sample import ROOT, read


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("benchmark", type=Path)
    args = parser.parse_args()
    root = args.benchmark.resolve()
    if not root.is_relative_to(ROOT / "development/phase4b7"):
        raise ValueError("The resume can only combine Phase 4B.7 development receipts")
    original, rerun, destination = (root / name for name in ("C", "C-batched", "C-resumed"))
    if (original / "freeze.json").is_file():
        raise ValueError("The original targeted arm is already sealed")
    ref = read(rerun / "freeze.json")
    if ref["reference_read_probes"] != "denied" or ref["arm"] != "C" or ref["effort"] != "high":
        raise ValueError("Recovery receipts belong to a different arm")
    destination.mkdir(exist_ok=False)
    files, recovered = {}, []
    for filename, sha in ref["cases"].items():
        backup = rerun / filename
        if digest(backup) != sha:
            raise ValueError("A recovery receipt changed")
        selected = original / filename
        if not selected.is_file():
            selected = backup
            recovered.append(filename)
        receipt = read(selected)
        if any(row.get("provider") == "OpenAI" and row.get("effort") != "high" for row in receipt["trace"]):
            raise ValueError("A receipt used an unexpected Luna effort")
        shutil.copyfile(selected, destination / filename)
        files[filename] = digest(destination / filename)
    write_json(destination / "freeze.json", {**ref, "cases": files, "recovered": recovered,
                                             "sources": [str(original), str(rerun)]})
    print(f"Preserved complete targeted receipts and used the matching rerun for: {', '.join(recovered)}")


if __name__ == "__main__":
    main()
