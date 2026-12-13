"""Run deterministic scored development diagnostics and build the Phase 4B evidence inventory."""

import argparse
from collections import Counter, defaultdict
import csv
from functools import cache
from hashlib import file_digest, sha256
import io
import json
from pathlib import Path
import re
import sqlite3
import unicodedata

from evaluation.main import attach
from evaluation.semantic import audit_scored_plan
from evidence import DATASET, Evidence
from main import solve, write_plan_rows


EVIDENCE_CHECKS = {
    "current production clearance": (
        r"(?:actual art and button|final pickup availability note|current sign-off against both the artwork|"
        r"inventory-approved product card|live production sign-off and the actual footage|"
        r"account.s production rule before authorizing spend)", {"placement_authorization"}),
    "post-rollout pricing and readout": (
        r"(?:both arms can report by|at least \$[\d,.]+ of media per arm|signed test inventory|"
        r"latest signed timeline|approved slot quotes|price the london video experiment)", {"experiment_feasibility"}),
    "conditional zero": (r"only if the current cohort has a settled count of zero", {"zero_trigger"}),
    "named benchmark": (r"use delivery_\d+ as the reference extract", {"benchmark"}),
    "funnel or delivery breakdown": (
        r"why [^.]+ and the final result disagree|which breakdown matters|latest performance deck",
        {"supplementary_calculation"}),
    "historical interpretation": (
        r"credits a single creative edit|both completed arms|credit to the translation|"
        r"reconstruct the assigned-arm readout|what did the historical test isolate",
        {"completed_comparison", "rejected_comparison", "comparison_limitation"}),
}
REUSE_VERSION = "campaign-media-observations-v1"


def json_key(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


@cache
def file_hash(path):
    with path.open("rb") as file:
        return file_digest(file, "sha256").hexdigest()


def condensed(text):
    return " ".join(text.split())


@cache
def segments(dataset, case_id, did, cutoff):
    with Evidence(dataset, case_id) as source:
        return source.segment_reports(did, cutoff)


def intervals(reports):
    result = []
    for row in reports:
        start, end = row["segment_start_ms"], row["segment_end_ms"]
        if start < 0 or end <= start:
            continue
        if result and start <= result[-1][1]:
            result[-1] = result[-1][0], max(end, result[-1][1])
        else:
            result.append((start, end))
    return tuple(result)


def unresolved_questions(row, trace, open_entries):
    result = {}
    step = {event["step"] for event in trace}
    if any(entry["name"] == "placement authorization or render window" for entry in open_entries):
        for event in trace:
            if event["step"] != "placement_authorization" or event["status"] in ("failed", "verified"):
                continue
            rule = re.split(r"The approved package uses|Apply the limit to|A preview master is available", event["detail"])[0]
            rule = re.sub(r"^Signed trafficking handoff for both trial variants in this placement\. |"
                          r"^Cross-check this unit against the same placement sign-off\. ", "", rule, flags=re.I)
            rule = condensed(rule)
            result.setdefault(rule, set()).add(event["ad_id"])
    if any(entry["impact"] == "creative" for entry in open_entries):
        question = re.split(r"\b(?:Count|Credit|Use paid|A \w+ counts|Only confirmed)\b", row["question"], maxsplit=1)[0]
        question = condensed(question or row["question"])
        result.setdefault(question, set())
    if "rejected_comparison" in step and not result:
        return {}
    return result


def add_inventory(dataset, row, plan, trace, open_entries, inventory, verified_observations):
    questions = unresolved_questions(row, trace, open_entries)
    if not questions:
        return
    design = {did for event in trace if event["step"] == "comparison_query"
              for links in event["groups"].values() for did in (link["delivery_id"] for link in links)}
    delivery_ids = {did for metric in plan["decision_metrics_json"] for did in metric["delivery_ids"]}
    all_ads = {ad["ad_id"]: ad for event in trace if event["step"] == "query" and event["table"] == "ads"
               for ad in event["rows"]}
    reference_ads = {event["reference_ad_id"] for event in trace if event["step"] == "benchmark"
                     and "suggest one idea from the peer creative" in row["question"].casefold()}
    by_ad = defaultdict(set)
    for event in trace:
        if event["step"] == "query" and event["table"] == "delivery_report":
            for delivery in event["rows"]:
                if delivery["delivery_id"] in delivery_ids | design:
                    by_ad[delivery["ad_id"]].add(delivery["delivery_id"])
    renders = {event["ad_id"]: event["required_render"] for event in trace
               if event["step"] == "placement_authorization" and event["required_render"]}
    packets = inventory["packets"]
    named_creatives = {ad for event in trace if event["step"] == "creative_brief_references"
                       for ad in event["peer_ad_ids"]}
    for question, targeted in questions.items():
        ads = (targeted or (reference_ads if "peer creative" in row["question"].casefold() and reference_ads
                            else by_ad.keys() | named_creatives))
        media_queries, copy_queries, references = set(), set(), set()
        unavailable_media = set()
        for ad_id in sorted(ads):
            if ad_id not in all_ads:
                continue
            ad = all_ads[ad_id]
            references.add(ad_id)
            references.update(ref for event in trace if event["step"] == "placement_authorization"
                              and event["ad_id"] == ad_id for ref in event["source_ids"])
            for key in ("ad_copy", "cta"):
                if value := ad[key]:
                    normalized = unicodedata.normalize("NFC", value.replace("\r\n", "\n"))
                    text_key = json_key({"field": key, "text": normalized})
                    inventory["copy"].setdefault(text_key, {"field": key, "text": normalized})
                    copy_queries.add(text_key)
            for relative in (ad["media_path"] or "").splitlines():
                path = (dataset / relative).resolve()
                if not path.is_relative_to((dataset / "media").resolve()) or not path.is_file():
                    unavailable_media.add(ad_id)
                    continue
                digest = file_hash(path)
                modality = "video" if path.suffix.casefold() in (".mp4", ".mov", ".webm") else "image"
                asset = inventory["assets"].setdefault(digest, {"modality": modality, "paths": set()})
                asset["paths"].add(relative)
                if modality == "video":
                    windows = set()
                    for did in sorted(by_ad[ad_id]):
                        reports = segments(dataset, row["case_id"], did, row["as_of"])
                        if reports:
                            references.update(report["segment_report_id"] for report in reports)
                            if interval := intervals(reports):
                                windows.add(interval)
                    if not windows:
                        unavailable_media.add(ad_id)
                    views = sorted(windows) or [None]
                else:
                    views = [renders.get(ad_id)]
                for view in views:
                    if modality == "image" and view and view["visible_top_fraction"] == 1:
                        view = None
                    observation_key = json_key({"asset_sha256": digest, "view": view, "modality": modality,
                                                "version": REUSE_VERSION})
                    inventory["observations"].setdefault(observation_key, {
                        "asset_sha256": digest, "modality": modality, "view": view,
                        "scope": "original-timeline segment evidence" if modality == "video" and view else
                                 "reference asset only, served bounds unavailable" if modality == "video" else
                                 "cropped still" if view and view["visible_top_fraction"] < 1 else "full still",
                        "reusable_full_asset_observation": verified_observations.get(digest)
                        if modality == "image" and (not view or view["visible_top_fraction"] == 1) else None,
                    })
                    media_queries.add(observation_key)
        raw_packet = {"question": question, "media_observation_keys": sorted(media_queries),
                      "copy_keys": sorted(copy_queries), "version": REUSE_VERSION}
        entry = packets.setdefault(json_key(raw_packet), {**raw_packet, "cases": {}})
        entry["cases"][row["case_id"]] = {"source_ids": sorted(references),
                                         "missing_served_bounds_or_asset_for": sorted(unavailable_media)}


def run(dataset, baseline):
    report = Counter()
    objectives = defaultdict(Counter)
    decisions = defaultdict(list)
    categories = defaultdict(list)
    statuses = defaultdict(Counter)
    status_cases = defaultdict(set)
    operations = defaultdict(set)
    gaps = defaultdict(list)
    failures = {}
    hold_reasons = defaultdict(list)
    old_open = set().union(*(value["case_ids"] for value in baseline["unresolved_categories"].values()))
    old_provisional = set(baseline["provisional_and_no_spend_case_ids"]["provisional"])
    discoveries = defaultdict(set)
    inventory = {"assets": {}, "copy": {}, "observations": {}, "packets": {}}
    reviewed = json.loads(Path(__file__).with_name("still_observations.json").read_text(encoding="utf-8"))
    with (dataset / "marketing_requests.csv").open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))
    csv_file = io.StringIO(newline="")
    db = attach(dataset)

    def plans():
        for row in rows:
            cid = row["case_id"]
            report["requests"] += 1
            try:
                plan, trace = solve(row, dataset, reviewed_media=False)
                errors = audit_scored_plan(db, row, plan, trace)
                if errors:
                    failures[cid] = errors
                    report["constraint_or_evidence_violations"] += 1
                opt, = [event for event in trace if event["step"] == "optimization"]
                result, = [event for event in trace if event["step"] == "obligations"]
                totals = {
                    "structurally_parsed": 1, "serialized_constraints_checked": int(opt["constraints_verified"]),
                    "numerically_solved": int(result["numerical_solved"]), result["state"]: 1,
                }
                open_entries = [entry for entry in result["entries"] if not entry["resolved"]]
                totals["no_unresolved_tracked_obligations"] = int(not open_entries)
                report.update(totals)
                objectives[row["objective"]].update(totals)
                decisions[result["state"]].append(cid)
                if result["state"] == "provisional":
                    detail = next(entry["detail"] for entry in result["entries"]
                                  if entry["name"] == "funding constraints and budget")
                    for reason in detail.split(", "):
                        if reason:
                            hold_reasons[reason].append(cid)
                for entry in result["entries"]:
                    key = entry["impact"] + ": " + entry["name"]
                    statuses[key][entry["status"]] += 1
                    status_cases[key, entry["status"]].add(cid)
                for key in {entry["impact"] + ": " + entry["name"] for entry in open_entries}:
                    categories[key].append(cid)
                kinds = {event["step"] for event in trace}
                for name, (pattern, accepted) in EVIDENCE_CHECKS.items():
                    if re.search(pattern, row["question"], re.I):
                        operations[name].add(cid)
                        if not kinds & accepted:
                            gaps[name].append(cid)
                        if cid not in old_open:
                            discoveries[name].add(cid)
                add_inventory(dataset, row, plan, trace, open_entries, inventory, reviewed)
                yield plan
            except (ArithmeticError, LookupError, TypeError, ValueError, sqlite3.Error) as error:
                report["execution_failures"] += 1
                failures[cid] = [f"{type(error).__name__}: {error}"]

    try:
        write_plan_rows(csv_file, plans())
    finally:
        db.close()
    with (dataset / "output.csv").open(encoding="utf-8-sig", newline="") as file:
        expected_header = next(csv.reader(file))
    csv_file.seek(0)
    output = csv.DictReader(csv_file)
    output_rows = list(output)
    coverage = [row["case_id"] for row in output_rows]
    coverage_ok = (output.fieldnames == expected_header and len(coverage) == len(set(coverage))
                   and set(coverage) == {row["case_id"] for row in rows}
                   and all(isinstance(json.loads(row[field]), list)
                           and all(isinstance(value, dict) for value in json.loads(row[field]))
                           for row in output_rows for field in expected_header if field.endswith("_json")))
    full = {cid for cid in coverage if all(cid not in cases for cases in categories.values())}
    remaining = set(decisions["provisional"])
    peers = set(status_cases["calculation: peer comparability", "unavailable"])
    inventory["missing_documentary_evidence"] = {
        category: sorted(cases) for (category, status), cases in status_cases.items() if status == "unavailable"
    }
    for asset in inventory["assets"].values():
        asset["paths"] = sorted(asset["paths"])
    inventory["summary"] = {
        "version": REUSE_VERSION, "unique_assets": len(inventory["assets"]),
        "unique_images": sum(row["modality"] == "image" for row in inventory["assets"].values()),
        "unique_videos": sum(row["modality"] == "video" for row in inventory["assets"].values()),
        "unique_video_views": sum(row["modality"] == "video" for row in inventory["observations"].values()),
        "video_views_with_served_interval_evidence": sum(row["modality"] == "video" and row["view"] is not None
                                                        for row in inventory["observations"].values()),
        "unique_image_views": sum(row["modality"] == "image" for row in inventory["observations"].values()),
        "reuse_available": sum(bool(row["reusable_full_asset_observation"]) for row in inventory["observations"].values()),
        "unique_copy_and_cta_values": len(inventory["copy"]), "packet_count": len(inventory["packets"]),
        "unique_questions": len({p["question"] for p in inventory["packets"].values()}),
        "unique_evidence_combinations": len({(tuple(p["media_observation_keys"]), tuple(p["copy_keys"]))
                                             for p in inventory["packets"].values()}),
        "cases_with_packets": len({cid for packet in inventory["packets"].values() for cid in packet["cases"]}),
    }
    report.setdefault("execution_failures", 0)
    report.setdefault("constraint_or_evidence_violations", 0)
    diagnostic = {
        "totals": dict(report), "by_objective": dict(objectives), "serialized_contract_and_case_coverage": coverage_ok,
        "baseline_delta": {key: report[key] - baseline["totals"][key] for key in (
            "numerically_solved", "supported", "provisional", "legitimate_no_spend",
            "no_unresolved_tracked_obligations")},
        "previously_provisional_now_supported": sorted(old_provisional & set(decisions["supported"])),
        "new_provisional": sorted(remaining - old_provisional),
        "previously_complete_now_open": sorted(set(coverage) - old_open - full),
        "unresolved_categories": {key: {"count": len(cases), "case_ids": sorted(cases)}
                                  for key, cases in categories.items()},
        "binding_requirements_in_provisional_cases": {
            key: {"count": len(remaining & set(cases)), "case_ids": sorted(remaining & set(cases))}
            for key, cases in categories.items() if key != "funding: funding constraints and budget"
            and key.startswith("funding: ") and remaining & set(cases)
        },
        "provisional_hold_reasons": {reason: sorted(cases) for reason, cases in hold_reasons.items()},
        "resolution_counts_by_obligation": dict(statuses),
        "unavailable_named_benchmarks": sorted(peers),
        "independent_prompt_review": {name: {"cases_reviewed": len(cases),
                                            "unflagged_in_phase_3b": sorted(discoveries[name]),
                                            "without_expected_evidence_operation": sorted(gaps[name])}
                                      for name, cases in operations.items()},
        "provisional_case_ids": sorted(remaining), "failures": failures,
        "phase_4b": inventory["summary"],
    }
    return diagnostic, inventory


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("development/phase4a"))
    parser.add_argument("--baseline", type=Path, default=Path("development/phase3b/diagnostic.json"))
    args = parser.parse_args()
    prior = json.loads(args.baseline.read_text(encoding="utf-8"))
    report, inventory = run(DATASET, prior)
    args.out.mkdir(parents=True, exist_ok=True)
    for name, value in (("diagnostic.json", report), ("inference_inventory.json", inventory)):
        (args.out / name).write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
                                     + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({"totals": report["totals"], "phase_4b": report["phase_4b"], "failures": report["failures"]},
                     ensure_ascii=True, indent=2))
    return bool(report["failures"] or not report["serialized_contract_and_case_coverage"])


if __name__ == "__main__":
    raise SystemExit(main())
