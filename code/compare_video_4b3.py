"""Recompute independent allocations from an offline adjudication of the fixed pilot."""

from contextlib import closing
import json
from pathlib import Path
from unittest.mock import patch

from evaluation.main import attach
from evaluation.semantic import audit_scored_plan
from evidence import DATASET
from main import read_requests
from historical import solve
from pilot_4b2 import CASES
from reviewed_media import reviewed_rows


def allocation(plan):
    return tuple((arm["ad_variant_id"], arm["scope"]["scope_id"], arm["allocation_usd"])
                 for arm in plan["allocations_json"])


def comparison(adjudication):
    requests = read_requests(DATASET / "marketing_requests.csv", CASES)
    rows = reviewed_rows()
    reference = {r["case_id"]: allocation(solve(r)[0]) for r in requests}
    checks = set(adjudication["positive_video_checks"])
    results = {}
    with closing(attach(DATASET)) as db:
        for method, qualified in adjudication["approaches"].items():
            accepted = set(qualified)
            if not accepted <= checks or len(accepted) != len(qualified):
                raise ValueError("An adjudication contains a duplicate or unknown claim")
            selected = []
            for row in rows:
                if row["view"]["modality"] != "video":
                    selected.append(row)
                    continue
                observation = row["observation"]
                facts = [(cue, fact) for cue, fact in zip(row["cues"], observation["facts"], strict=True)
                         if cue in accepted]
                if facts:
                    selected.append({**row, "cues": [cue for cue, _ in facts],
                                     "observation": {**observation, "facts": [fact for _, fact in facts]}})
            plans, issues = {}, {}
            with patch("reviewed_media.reviewed_rows", return_value=selected):
                for request in requests:
                    plan, trace = solve(request)
                    cid = request["case_id"]
                    plans[cid] = allocation(plan)
                    violations = audit_scored_plan(db, request, plan, trace)
                    if violations:
                        issues[cid] = violations
            results[method] = {"decisive_checks_confirmed": len(accepted), "decisive_checks_total": len(checks),
                               "allocation_agreement": sum(plans[cid] == reference[cid] for cid in plans),
                               "allocation_disagreements": [cid for cid in plans if plans[cid] != reference[cid]],
                               "funded_usd": sum(row[2] for plan in plans.values() for row in plan),
                               "numerical_violations": issues}
    return results


if __name__ == "__main__":
    path = Path(__file__).with_name("docs") / "phase4b3_adjudication.json"
    print(json.dumps(comparison(json.loads(path.read_bytes())), indent=2))
