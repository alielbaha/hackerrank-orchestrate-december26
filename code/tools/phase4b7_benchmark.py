"""Run the three model-backed development arms in separate producers."""

from argparse import ArgumentParser
from pathlib import Path
import subprocess
import sys


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--ffmpeg", type=Path, required=True)
    parser.add_argument("--arms", nargs="+", choices=("B", "C", "D"), default=["B", "C", "D"])
    parser.add_argument("--repeat-cold", action="store_true")
    args = parser.parse_args()
    worker = Path(__file__).with_name("phase4b7_sample.py")
    processes = {arm: subprocess.Popen([sys.executable, "-B", str(worker), arm, str(args.output / arm),
                                        "--ffmpeg", str(args.ffmpeg)])
                 for arm in dict.fromkeys(args.arms)}
    outcomes = {arm: process.wait() for arm, process in processes.items()}
    if args.repeat_cold:
        repeat = subprocess.run([sys.executable, "-B", str(worker), "D", str(args.output / "D-repeat"),
                                 "--ffmpeg", str(args.ffmpeg)])
        outcomes["D-repeat"] = repeat.returncode
    print(outcomes)
    return int(any(outcomes.values()))


if __name__ == "__main__":
    raise SystemExit(main())
