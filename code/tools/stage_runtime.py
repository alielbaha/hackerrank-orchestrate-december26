"""Copy the documented runtime allowlist into a fresh directory, without creating archives."""

import argparse
from pathlib import Path
from shutil import copyfile


CODE = Path(__file__).resolve().parents[1]


def stage(destination):
    listed = (CODE / "runtime-files.txt").read_text(encoding="utf-8").splitlines()
    files = [(relative, (CODE / relative).resolve()) for relative in listed if relative]
    if len(set(listed)) != len(listed) or any(not path.is_file() or not path.is_relative_to(CODE)
                                             for _, path in files):
        raise ValueError("Invalid runtime file allowlist")
    destination.mkdir(parents=True, exist_ok=False)
    for relative, source in files:
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        copyfile(source, target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    stage(parser.parse_args().destination)
