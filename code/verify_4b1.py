"""Independently check prepared artifacts and every inventory link against the kickoff release."""

import argparse
from collections import defaultdict
from contextlib import closing
import csv
from functools import cache
import json
from pathlib import Path
import sqlite3

from PIL import Image

from evidence import DATASET
from observation_cache import ObservationCache, digest, key, position


def enforce(condition, message):
    if not condition:
        raise ValueError(message)


def release_db(dataset):
    database = sqlite3.connect(":memory:", uri=True)
    database.row_factory = sqlite3.Row
    for table in ("ads", "delivery_report", "case_scopes", "ad_limits", "ab_tests", "video_segment_metrics"):
        database.execute(f"ATTACH ? AS {table}", ((dataset / f"{table}.sqlite").resolve().as_uri() + "?mode=ro",))
    return database


@cache
def verified_file(root, relative, expected):
    path = (root / relative).resolve()
    enforce(path.is_relative_to(root.resolve()) and path.is_file(), f"Invalid or missing file {relative}")
    enforce(digest(path) == expected, f"File hash mismatch {relative}")
    return path


@cache
def png_dimensions(root, relative, expected):
    path = verified_file(root, relative, expected)
    with Image.open(path) as image:
        enforce(image.format == "PNG", f"Unexpected image format in {relative}")
        image.verify()
    with Image.open(path) as image:
        image.load()
        return image.size


def verify_use(db, inventory, case_id, use, required_views, row):
    sources = set(use["source_ids"])
    used_views = set()
    for link in use["links"]:
        aid, did = link["ad_id"], link["delivery_id"]
        ad = db.execute("SELECT * FROM ads WHERE ad_id=?", (aid,)).fetchone()
        enforce(ad and ad["campaign_id"] == row["campaign_id"] and aid in sources, f"Foreign catalog ad {aid}")
        paths = tuple(path for path in (ad["media_path"] or "").splitlines() if path.strip())
        enforce(list(paths) == link["attached_files"], f"Attachment mismatch {case_id}/{aid}")
        if link["role"] == "named_peer":
            enforce(ad["ad_source"] == "peer", f"Campaign creative supplied as a named peer {case_id}/{aid}")
        if did:
            delivery = db.execute("""SELECT d.*, s.case_id, s.eligible FROM delivery_report d JOIN case_scopes s
                                    USING(scope_id) WHERE delivery_id=?""", (did,)).fetchone()
            enforce(delivery and delivery["scope_id"] == link["scope_id"] and delivery["ad_id"] == aid
                    and delivery["delivery_date"] <= use["as_of"] and did in sources, f"Invalid delivery link {did}")
            if link["role"] in {"current_candidate", "historical_arm"}:
                enforce(delivery["case_id"] == case_id, f"Wrong case for campaign delivery {did}")
            if link["role"] == "current_candidate":
                enforce(delivery["eligible"] == 1, f"Ineligible placement in current candidates {did}")
        if link["comparison_id"]:
            found = db.execute("""SELECT 1 FROM ab_tests WHERE comparison_id=? AND arm_id=?
                                     AND delivery_id=? AND reported_on<=?""",
                               (link["comparison_id"], link["arm_id"], did, use["as_of"])).fetchone()
            enforce(found is not None and link["role"] == "historical_arm", "Invalid comparison arm provenance")
        if link["limit_id"]:
            term = db.execute("""SELECT * FROM ad_limits WHERE scope_id=? AND ad_id=? AND reported_on<=?
                                  AND effective_on<=? ORDER BY effective_on DESC, reported_on DESC LIMIT 1""",
                              (link["scope_id"], aid, use["as_of"], use["as_of"])).fetchone()
            enforce(term and term["limit_id"] == link["limit_id"] and term["reason"] == link["effective_rule"]
                    and term["reported_on"] == link["limit_reported_on"]
                    and term["effective_on"] == link["limit_effective_on"]
                    and link["role"] == "current_candidate", f"Wrong effective authorization note {case_id}/{aid}")
        for segment in link["segment_reports"]:
            actual = db.execute("""SELECT * FROM video_segment_metrics WHERE segment_report_id=?""",
                                (segment["segment_report_id"],)).fetchone()
            enforce(actual and dict(actual) == segment and segment["delivery_id"] == did
                    and segment["reported_on"] <= use["as_of"] and segment["segment_report_id"] in sources,
                    f"Wrong or future segment evidence {segment['segment_report_id']}")
            later = db.execute("""
                SELECT 1 FROM video_segment_metrics WHERE delivery_id=? AND segment_start_ms=? AND segment_end_ms=?
                AND reported_on>? AND reported_on<=?
            """, (did, segment["segment_start_ms"], segment["segment_end_ms"],
                  segment["reported_on"], use["as_of"])).fetchone()
            enforce(later is None, f"Superseded segment report {segment['segment_report_id']}")
        for view_id in link["views"]:
            used_views.add(view_id)
            view = inventory["views"][view_id]
            asset = inventory["assets"][view["identity"]["asset_sha256"]]
            enforce(bool(set(asset["paths"]) & set(paths)), f"View bound to an unrelated creative {case_id}/{aid}")
            observed = view["identity"]["observed_intervals_ms"]
            if observed is not None:
                boundaries = []
                for report in sorted(link["segment_reports"],
                                     key=lambda seg: (seg["segment_start_ms"], seg["segment_end_ms"])):
                    start, end = report["segment_start_ms"], report["segment_end_ms"]
                    if not 0 <= start < end:
                        continue
                    if boundaries and start <= boundaries[-1][1]:
                        boundaries[-1][1] = max(end, boundaries[-1][1])
                    else:
                        boundaries.append([start, end])
                enforce(observed == boundaries, f"Unverifiable original timeline in {case_id}/{aid}")
            else:
                enforce(not link["segment_reports"] or view["identity"]["modality"] == "image",
                        f"Visible segment reports dropped for {case_id}/{aid}")
    enforce(used_views == set(required_views), f"Missing or extra case media in {case_id}")


def verify(dataset, directory, prior_dir):
    manifest = json.loads((directory / "inventory.json").read_text(encoding="utf-8"))
    report = json.loads((directory / "audit.json").read_text(encoding="utf-8"))
    prior_path = prior_dir / "diagnostic.json"
    enforce(report["inputs"]["phase4a_diagnostic_sha256"] == digest(prior_path), "Phase 4A diagnostic changed")
    enforce(report["inputs"]["phase4a_inventory_sha256"] == digest(prior_dir / "inference_inventory.json"),
            "Phase 4A inventory changed")
    previous = json.loads(prior_path.read_text(encoding="utf-8"))
    open_cases = defaultdict(set)
    for label, group in previous["unresolved_categories"].items():
        for cid in group["case_ids"]:
            open_cases[cid].add(label)
    for cid, obligations in open_cases.items():
        case = manifest["cases"][cid]
        enforce(obligations == set(case["phase4a_open_obligations"]) and
                (bool(case["packet_keys"]) or bool(case["documentary_requirements"])), f"Unreconciled case {cid}")
    with (dataset / "marketing_requests.csv").open(encoding="utf-8-sig", newline="") as file:
        requests = {row["case_id"]: row for row in csv.DictReader(file)}
    enforce(report["scored_requests_scanned"] == len(requests), "The cue scan skipped scored requests")
    enforce(report["workload"] == manifest["summary"], "Report and evidence manifest disagree")
    enforce(report["workload"]["distinct_questions"] ==
            len({packet["question"] for packet in manifest["packets"].values()}), "Question count is not distinct")
    for asset_hash, details in manifest["assets"].items():
        for path in details["paths"]:
            verified_file(dataset, path, asset_hash)
    for view_hash, view in manifest["views"].items():
        identity = view["identity"]
        enforce(key(identity) == view_hash, f"Incorrect media key {view_hash}")
        origin = view["reference"]
        enforce(origin["sha256"] == identity["asset_sha256"] and
                origin["path"] in manifest["assets"][origin["sha256"]]["paths"], f"Invalid original reference {view_hash}")
        if identity["modality"] == "image":
            img = view["image"]
            enforce(png_dimensions(directory, img["path"], img["sha256"]) == (img["width"], img["height"]),
                    f"Prepared still dimensions are wrong {view_hash}")
            if crop := identity["crop_pixels"]:
                enforce((crop[2] - crop[0], crop[3] - crop[1]) == (img["width"], img["height"]),
                        f"Actual crop differs from its declared image {view_hash}")
        else:
            times = []
            for frame in view["frames"]:
                png_dimensions(directory, frame["path"], frame["sha256"])
                point = frame["point"]
                enforce(point["origin_pts"] == origin["first_video_pts"] and point["time_base"] == origin["time_base"],
                        f"Invented frame time origin {view_hash}")
                times.append(position(point))
            bounds = identity["observed_intervals_ms"]
            enforce(times == sorted(set(times)) and all(0 <= time < origin["duration_ms"] and
                    (not bounds or any(lo <= time < hi for lo, hi in bounds)) for time in times),
                    f"Wrong frame timestamps for {view_hash}")
            expected_tail = [hi for _, hi in (bounds or []) if hi > origin["duration_ms"]]
            enforce(view["reported_tail_beyond_video_ms"] == expected_tail, "A reported duration discrepancy was hidden")
    for view_id, entry in manifest["reusable_observations"].items():
        identity = entry["identity"]
        enforce(key(identity) == view_id, "Reusable observation subject mismatch")
        source_hash = identity["asset_sha256"]
        ObservationCache(directory / "observations").read(
            view_id, entry["record_key"], view=identity,
            prepared_artifacts={source_hash: {"input_kind": "original_image"}},
        )
    with closing(release_db(dataset)) as db:
        for packet_id, packet in manifest["packets"].items():
            spec = {field: packet[field] for field in ("question", "kind", "evidence_group")}
            enforce(key(spec) == packet_id, f"Incorrect packet key {packet_id}")
            group = manifest["evidence_groups"][packet["evidence_group"]]
            enforce(packet_id in group["packet_keys"] and key({field: group[field]
                    for field in ("media_view_keys", "copy_keys")}) == packet["evidence_group"], "Invalid shared bundle")
            for cid, use in packet["cases"].items():
                enforce(packet_id in manifest["cases"][cid]["packet_keys"] and cid in group["case_ids"]
                        and requests[cid]["as_of"] == use["as_of"], f"Lost obligation provenance for {cid}")
                verify_use(db, manifest, cid, use, group["media_view_keys"], requests[cid])
    return len(open_cases), len(manifest["views"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory", type=Path, default=Path("development/phase4b1/evidence"))
    parser.add_argument("--prior", type=Path, default=Path("development/phase4a"))
    args = parser.parse_args()
    cases, views = verify(DATASET, args.inventory, args.prior)
    print(f"Verified {cases} Phase 4A cases and {views} prepared media views against the release.")


if __name__ == "__main__":
    main()
