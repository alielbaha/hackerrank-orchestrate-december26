"""Measure deterministic proof-binding changes on sealed, autonomous Phase 4B.6 readings."""

from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from conditions import Evaluation, Status, contains_text
from main import compact_json, read_requests, solve
from observation_cache import digest, write_json
from production.provider import EvidenceProvider, live_provider
from production.rules import Medium, Test, evaluate, record_test, validate_program
from semantic import observed_video
from tools.phase4b6_sample import DATASET, REPLAY, ROOT, STUDY, install_read_boundary
from production.media import media_path, playback_windows
import json


def read(path):
    return json.loads(path.read_bytes())


class Rebind(EvidenceProvider):
    def __init__(self, trace, selected_paths, calls=None):
        super().__init__(calls, None)
        self.trace = trace
        self.selected_paths = selected_paths

    def inspect(self, source, req, item):
        scope_id, ad_id = item.key
        events = [row for row in self.trace if (row.get("scope_id"), row.get("ad_id")) == item.key]
        prior = next(row for row in events if row["step"] == "placement_authorization")
        proof = next((row for row in events if row["step"] == "creative_conditions"), None)
        for event in events:
            if event["step"] in {"model_call", "authority_audit"}:
                source.trace.append(event)
        if not proof or not proof["authority_confirmed"]:
            if proof:
                source.trace.append(proof)
            return Evaluation(Status.UNKNOWN if not proof else Status.CONFLICTING,
                              prior["detail"]), prior["category"], {}
        authorities = {req.case_id: req.question}
        if item.limit and item.limit["reason"]:
            authorities[item.limit["limit_id"]] = item.limit["reason"]
        if (proof["cutoff"] != req.cutoff or set(proof["delivery_ids"]) != set(item.delivery_ids)
                or set(authorities) != set(proof["source_ids"])):
            raise ValueError("Sealed proof no longer matches the candidate")
        raw = proof["interpretation"]
        leaves, roots, standalone, crop = validate_program(raw, authorities)
        bounds, segments = observed_video(source, item) if proof["segment_ids"] else ([], ())
        if bounds:
            source.record("served_video_evidence", ad_id=ad_id, scope_id=scope_id, intervals=bounds,
                          source_ids=segments, status="verified")
        windows = playback_windows(item, bounds)
        if tuple(map(tuple, proof["windows"])) != windows or set(segments) != set(proof["segment_ids"]):
            raise ValueError("Playback proof changed")
        reads = [row for row in events if row["step"] == "creative_observations"]
        for row in reads:
            for asset in row["evidence"].values():
                ref = asset["source"]
                if ref not in self.selected_paths or digest(media_path(source.dataset, ref)) != asset["source_sha256"]:
                    raise ValueError("Observation is linked to unexpected original media")
            source.trace.append(row)
        catalog = {Medium.COPY: (item.ad["ad_copy"] or "", ad_id), Medium.CTA: (item.ad["cta"] or "", ad_id)}
        paths = tuple(dict.fromkeys(path.strip() for path in (item.ad["media_path"] or "").splitlines() if path.strip()))
        deterministic, auditable = {}, []
        for lid, leaf in leaves.items():
            if leaf.test == Test.UNSUPPORTED:
                deterministic[lid] = Evaluation(Status.UNSUPPORTED_CONDITION, leaf.expected, (leaf.source,))
            elif leaf.medium == Medium.RECORD:
                refs = (leaf.source, *(segments if leaf.test == Test.DURATION else (ad_id,)))
                deterministic[lid] = record_test(leaf, paths, windows, refs)
            elif leaf.test == Test.LITERAL and leaf.medium in catalog:
                actual, ref = catalog[leaf.medium]
                status = Status.SATISFIED if contains_text(actual, leaf.expected) else Status.CONTRADICTED
                deterministic[lid] = Evaluation(status, f"Catalog {leaf.medium}: {actual!r}.", (leaf.source, ref))
            else:
                auditable.append(leaf)
        values = {**deterministic, **self.resolve(auditable, reads, catalog, windows, paths)}
        issues = list(proof["issues"])
        if self.calls:
            def record(step, **details):
                source.record(step, scope_id=scope_id, ad_id=ad_id, **details)
            self.certify(record, roots, auditable, values, reads, issues)
        result = evaluate(roots, values, standalone)
        unknown = ("technical_failure" if prior["category"] == "technical_failure" or
                   any(task == "certify_semantics" for task, _ in issues) else "missing_evidence")
        category = {Status.SATISFIED: "verified", Status.CONTRADICTED: "genuinely_ineligible",
                    Status.NOT_APPLICABLE: "no_applicable_condition", Status.CONFLICTING: "contradiction",
                    Status.UNSUPPORTED_CONDITION: "unsupported_condition"}.get(result.status, unknown)
        source.trace.append({**proof, "conditions": {lid: asdict(value) for lid, value in values.items()},
                             "result": asdict(result), "category": category, "issues": issues})
        return result, category, {"media": any(ref in paths for ref in result.refs),
                                  "catalog": ad_id in result.refs,
                                  "render": {"visible_top_fraction": float(crop)} if crop is not None else None}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--certify-live", action="store_true",
                        help="Recheck only produced, source-bound semantic readings with Gemini")
    args = parser.parse_args()
    original, output = args.original.resolve(), args.output.resolve()
    if any(not path.is_relative_to(ROOT / "development/phase4b6") for path in (original, output)):
        raise ValueError("Rebinding is scoped to Phase 4B.6 receipts")
    seal = read(original / "freeze.json")
    if seal["reference_read_probes"] != "denied" or any(digest(original / filename) != checksum
                                                        for filename, checksum in seal["cases"].items()):
        raise ValueError("Rebind requires sealed producer outputs")
    selection = read(STUDY / "selection.json")
    assets = {entry["view"]["reference"]["path"] for entry in selection["views"]}
    rows = read_requests(DATASET / "marketing_requests.csv", sorted(Path(name).stem for name in seal["cases"]))
    calls = None
    if args.certify_live:
        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            api_key = next(line.split("=", 1)[1].strip().strip("\"'") for line in
                           (ROOT / ".env").read_text(encoding="utf-8").splitlines() if line.startswith("GEMINI_API_KEY="))
        calls = live_provider(api_key=api_key, batch=True, profile="gemini").calls
    output.mkdir(exist_ok=False)
    allowed = [DATASET / name for name in assets]
    allowed.extend(DATASET.glob("*.sqlite"))
    allowed.extend(original / name for name in seal["cases"])
    install_read_boundary({output, DATASET / "campaign_briefs", Path(sys.base_prefix),
                           Path(os.getenv("SystemRoot", "/usr"))}, allowed)
    for forbidden in (STUDY / "adjudicated_reference.json", REPLAY / "packets.json", original / "scored.json",
                      ROOT / "code/docs/holdout.json", DATASET / "sample_output.csv"):
        try:
            forbidden.open("rb").close()
        except PermissionError:
            continue
        raise RuntimeError("Reference isolation failed")
    def rebind(row):
        filename = f"{row['case_id']}.json"
        reference_free = read(original / filename)
        provider = Rebind(reference_free["trace"], assets, calls)
        plan, trace = solve(row, DATASET, evidence_provider=provider)
        write_json(output / filename, json.loads(compact_json({"plan": plan, "trace": trace})))
        return filename, digest(output / filename)
    with ThreadPoolExecutor(max_workers=12 if calls else 1) as pool:
        finished = dict(pool.map(rebind, rows))
    write_json(output / "freeze.json", {"cases": finished, "reference_read_probes": "denied",
                                        "candidate_count": seal["candidate_count"], "source": str(original),
                                        "certification": args.certify_live})


if __name__ == "__main__":
    main()
