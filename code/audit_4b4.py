"""Replay the original event-window builder and test time-shift invariance."""

from copy import deepcopy
from fractions import Fraction
import json
from pathlib import Path
import sys

from select_4b4 import OUT, ROOT, freeze


def perturb(record, shift=0, end_jitter=0):
    shifted = deepcopy(record)
    for fact in shifted["facts"]:
        if "interval_ms" not in fact:
            continue
        start, end = fact["interval_ms"]
        fact["interval_ms"] = [start + shift, end + shift]
        if "dropdown" in str(fact.get("value", "")).casefold():
            fact["interval_ms"][1] += end_jitter
    return shifted


def replay():
    sys.path.insert(0, str(OUT / "baseline/code"))
    from observation_cache import ObservationCache, position
    from pilot_4b3 import candidate_windows

    root = ROOT / "development/phase4b3"
    matrix = json.loads((root / "matrix.json").read_bytes())
    prefix = "5c9738a29fab"
    view, = (path.name for path in (root / "observations").iterdir() if path.name.startswith(prefix))
    key = matrix[prefix]["4-default"]["record_key"]
    record = ObservationCache(root / "observations").read(view, key)
    receipt = json.loads((root / "targeted_frames.json").read_bytes())[prefix]
    bounds = [[0, 10005]]
    # The target point is used only after the window is generated, as an audit check.
    expected = Fraction(7100)
    variants = []
    for offset, jitter in ((0, 0), (1837, 0), (7000, 0), (0, -150), (0, 32), (0, 150), (0, 250)):
        data = perturb(record, offset, jitter)
        window = candidate_windows(data, [[lo + offset, hi + offset] for lo, hi in bounds])
        variants.append({"origin_shift_ms": offset, "candidate_end_jitter_ms": jitter, "window_ms": window,
                         "contains_reference_point": bool(window and window[0] <= expected + offset < window[1])})
    actual_pts = [position(f["point"]) for f in receipt["frames"]]
    assert variants[0]["window_ms"] == tuple(receipt["bounds_ms"]) and expected in actual_pts
    return {"window_input": "native-only Phase 4B.3 output, without an adjudication record",
            "view_sha256": view, "record_key": key, "source_frame_present": True, "trials": variants}


if __name__ == "__main__":
    findings = replay()
    freeze(OUT / "seattle_replay.json", findings)
    print(json.dumps(findings, indent=2))
