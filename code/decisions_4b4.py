"""Freeze and audit the documentary decisions without prior visual answers."""

from contextlib import closing
import json
import sys
from unittest.mock import patch

from select_4b4 import OUT, freeze


def decision_snapshot(solve, request, audit, db):
    plan, trace = solve(request)
    gate = next(event for event in trace if event["step"] == "obligations")
    return {"allocations": sorted((a["ad_variant_id"], a["scope"]["scope_id"], a["allocation_usd"])
                                 for a in plan["allocations_json"]),
            "unallocated": plan["unallocated_budget_usd"], "state": gate["state"],
            "authorizations": [{k: e[k] for k in ("ad_id", "scope_id", "status", "source_ids")}
                               for e in trace if e["step"] == "placement_authorization"],
            "violations": audit(db, request, plan, trace)}


def main():
    sys.path.insert(0, str(OUT / "baseline/code"))
    from evidence import Evidence
    from evaluation.main import attach
    from evaluation.semantic import audit_scored_plan
    from main import read_requests, solve
    from select_4b4 import ROOT

    dataset = ROOT / "dataset"
    sample = json.loads((OUT / "adjudication_inputs.json").read_bytes())
    ids = sorted(k for k, value in sample["cases"].items() if value["score_case"])
    requests = read_requests(dataset / "marketing_requests.csv", ids)

    def documentary_solve(request):
        return solve(request, dataset)

    # The frozen solver recognizes that raw inference is not independent clearance.
    # Disable both pre-existing manual paths before it reads any selected cases.
    with (closing(attach(dataset)) as db, patch.object(Evidence, "inspect_still", return_value=None),
          patch("semantic.media_gate", return_value=None)):
        results = {r["case_id"]: decision_snapshot(documentary_solve, r, audit_scored_plan, db) for r in requests}
    path = OUT / "initial_decisions.json"
    digest = freeze(path, results)
    freeze(OUT / "initial_decisions_freeze.json", {"sha256": digest, "cases": len(results),
           "policy": "Frozen documentary solver with both pre-existing visual-review readers disabled"})
    print(json.dumps({"cases": len(results), "violations": sum(bool(r["violations"]) for r in results.values())}))


if __name__ == "__main__":
    raise SystemExit(main())
