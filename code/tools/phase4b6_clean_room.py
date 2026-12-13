"""Exercise the production entry points from a copied runtime and synthetic fixture."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

from stage_runtime import CODE, stage


HARNESS = """from pathlib import Path
from unittest.mock import patch
import os
import runpy
from test_phase4b6 import GOOD, synthetic_dataset, fixture_provider

root = Path.cwd()
synthetic_dataset(root / "dataset", GOOD)
os.environ["GEMINI_API_KEY"] = "synthetic-transport"
os.environ["OPENAI_API_KEY"] = "synthetic-transport"
with patch("production.run.live_provider", return_value=fixture_provider()):
    runpy.run_path(str(root / "code" / "main.py"), run_name="__main__")
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--python", type=Path, default=Path(sys.executable))
    parser.add_argument("--hybrid-tests", action="store_true")
    args = parser.parse_args()
    root = args.directory.resolve()
    stage(root / "code")
    shutil.copyfile(CODE / "tests" / "test_phase4b6.py", root / "test_phase4b6.py")
    fixtures = ["test_phase4b6"]
    if args.hybrid_tests:
        shutil.copyfile(CODE / "tests" / "test_phase4b7.py", root / "test_phase4b7.py")
        fixtures.append("test_phase4b7")
    (root / "exercise.py").write_text(HARNESS, encoding="utf-8", newline="\n")
    environment = {name: value for name, value in os.environ.items()
                   if not name.startswith(("ORCHESTRATE_", "GEMINI_", "PYTHON"))}
    environment["PYTHONPATH"] = str(root / "code")
    subprocess.run([str(args.python.resolve()), "-B", "exercise.py"], cwd=root, env=environment, check=True)
    subprocess.run([str(args.python.resolve()), "-B", "code/evaluation/main.py"], cwd=root,
                   env=environment, check=True)
    subprocess.run([str(args.python.resolve()), "-B", "-m", "unittest", *fixtures], cwd=root,
                   env=environment, check=True)


if __name__ == "__main__":
    main()
