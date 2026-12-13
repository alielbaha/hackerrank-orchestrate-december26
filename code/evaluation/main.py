"""Run the independent evaluator for a completed campaign run."""

from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evaluation.common import Audit, DATASET, attach, d, read_plans


def main():
    from evaluation.run import cli
    return cli()


if __name__ == "__main__":
    raise SystemExit(main())
