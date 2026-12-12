"""Read-only data and request inventory. Run from any working directory."""

import argparse
from collections import Counter
import csv
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
import sys

from request_families import classify


DATASET = Path(__file__).resolve().parents[2] / "dataset"
TABLES = (
    "ads", "case_scopes", "delivery_report", "outcome_reports",
    "secondary_reports", "ad_limits", "ab_tests", "video_segment_metrics",
)


def read_requests(filename):
    with (DATASET / filename).open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        rows = list(reader)
    for row in rows:
        assert row.keys() == dict.fromkeys(reader.fieldnames).keys() and None not in row.values()
        assert date.fromisoformat(row["as_of"]) <= date.fromisoformat(row["decision_deadline"])
    assert len({row["case_id"] for row in rows}) == len(rows)
    return rows


def inspect_requests(db, releases, *, report):
    db.execute("""
        CREATE TABLE input_cases (
            release TEXT, case_id TEXT PRIMARY KEY, campaign_id TEXT, as_of TEXT,
            success_event TEXT, secondary_metric TEXT
        )
    """)
    brief_ids = {}
    for path in sorted((DATASET / "campaign_briefs").glob("*.md")):
        brief = path.read_text(encoding="utf-8")
        campaign_id, = re.findall(r"`(campaign_\d+)`", brief)
        assert campaign_id not in brief_ids, campaign_id
        brief_ids[campaign_id] = path.name

    if report:
        print("Campaign briefs (campaign_id -> file):", brief_ids)
    for name, cases in releases.items():
        db.executemany("INSERT INTO input_cases VALUES (?, ?, ?, ?, ?, ?)", [
            (name, r["case_id"], r["campaign_id"], r["as_of"], r["success_event"], r["secondary_metric"])
            for r in cases
        ])
        assert {r["campaign_id"] for r in cases} <= brief_ids.keys()
        if not report:
            continue
        print(name, len(cases), "cases;", len({r["question"] for r in cases}), "exact questions;",
              len({r["campaign_id"] for r in cases}), "campaigns")
        for column in ("as_of", "decision_deadline", "budget_usd"):
            convert = float if column == "budget_usd" else str
            values = [convert(r[column]) for r in cases]
            print(" ", column, min(values), max(values))
        print("  Objectives:", dict(Counter(r["objective"] for r in cases)))
        print("  Secondary operators:", dict(Counter(r["secondary_operator"] for r in cases)))


def inspect_tables(db):
    for table in TABLES:
        columns = db.execute(f'PRAGMA table_info("{table}")').fetchall()
        indexes = db.execute(f'PRAGMA index_list("{table}")').fetchall()
        print(f"\n{table} ({db.execute(f'SELECT count(*) FROM {table}').fetchone()[0]} rows)")
        print("  Columns:", ", ".join(f"{col[1]} {col[2]}" for col in columns))
        unique = [tuple(col[2] for col in db.execute(f'PRAGMA index_info("{index[1]}")'))
                  for index in indexes if index[2]]
        print("  Unique keys:", unique)
        for _, column, *_ in columns:
            if column.endswith(("_on", "_date")):
                start, end, invalid = db.execute(f"""
                    SELECT min({column}), max({column}),
                           sum({column} IS NOT NULL AND date({column}) IS NOT {column})
                    FROM {table}
                """).fetchone()
                assert invalid == 0, (table, column, invalid)
                print(" ", column, start, end)

    paths = []
    multi_path = []
    for ad_id, media in db.execute("SELECT ad_id, media_path FROM ads ORDER BY ad_id"):
        components = media.splitlines()
        if len(components) > 1:
            multi_path.append(ad_id)
        paths.extend(components)
    files = {(DATASET / path).resolve() for path in paths}
    media_root = DATASET / "media"
    assert all(path.is_relative_to(media_root) and path.is_file() for path in files)
    assert files == {file.resolve() for file in media_root.rglob("*") if file.is_file()}
    print("\nMedia:", len(paths), "references,", len(files), "distinct existing files,",
          dict(Counter(path.suffix for path in sorted(files))), "multi-path ads:", multi_path)
    print("Blank media:", db.execute("SELECT count(*) FROM ads WHERE media_path=''").fetchone()[0])


def inspect_joins(db):
    relations = (
        ("case_scopes", "input_cases", "case_id", "child.case_id IS NOT NULL"),
        ("delivery_report", "case_scopes", "scope_id", "1"),
        ("delivery_report", "ads", "ad_id", "1"),
        ("outcome_reports", "delivery_report", "delivery_id", "1"),
        ("secondary_reports", "delivery_report", "delivery_id", "1"),
        ("ad_limits", "delivery_report", "scope_id, ad_id", "1"),
        ("ab_tests", "delivery_report", "delivery_id", "1"),
        ("video_segment_metrics", "delivery_report", "delivery_id", "1"),
    )
    for child, parent, key, where in relations:
        keys, members, maximum = db.execute(f"""
            SELECT count(*), sum(n), max(n) FROM
                (SELECT count(*) n FROM {child} child WHERE {where} GROUP BY {key})
        """).fetchone()
        orphans = db.execute(f"""
            SELECT count(*) FROM {child} child
            WHERE {where} AND NOT EXISTS (
                SELECT 1 FROM {parent} parent WHERE {" AND ".join(
                    f"parent.{column} = child.{column}" for column in key.split(", ")
                )}
            )
        """).fetchone()[0]
        assert orphans == 0, (child, parent, key, orphans)
        print(f"{parent} <- {child} on {key}: {members} rows, {keys} keys, max fan-out {maximum}, no orphans")

    stats = {
        "Client vs peer delivery and campaign match": """
            SELECT ad_source, case_id IS NULL, r.campaign_id = a.campaign_id, count(*)
            FROM delivery_report JOIN case_scopes USING (scope_id) JOIN ads a USING (ad_id)
            LEFT JOIN input_cases r USING (case_id) GROUP BY 1, 2, 3""",
        "Case scopes per request": """
            SELECT scopes, count(*) FROM (SELECT count(s.scope_id) scopes FROM input_cases r
            LEFT JOIN case_scopes s USING (case_id) GROUP BY r.case_id) GROUP BY scopes""",
        "Scope eligibility (flag, rows, zero cap, no cap)": """
            SELECT eligible, count(*), count(CASE WHEN max_spend_usd=0 THEN 1 END),
                   count(CASE WHEN max_spend_usd IS NULL THEN 1 END)
            FROM case_scopes GROUP BY eligible""",
        "Deliveries per scope/ad (deliveries, pairs)": """
            SELECT n, count(*) FROM (SELECT count(*) n FROM delivery_report GROUP BY scope_id, ad_id) GROUP BY n""",
        "Limit versions per scope/ad (versions, pairs)": """
            SELECT n, count(*) FROM (SELECT count(*) n FROM ad_limits GROUP BY scope_id, ad_id) GROUP BY n""",
        "Limits (rows, distinct effective/report days, positive capacity, zero capacity)": """
            SELECT count(*), sum(effective_on<>reported_on), sum(remaining_capacity>0), sum(remaining_capacity=0)
            FROM ad_limits""",
        "Outcome snapshots (versions, delivery/events)": """
            SELECT n, count(*) FROM (SELECT count(*) n FROM outcome_reports GROUP BY delivery_id, event) GROUP BY n""",
        "Secondary snapshots (versions, delivery/metrics)": """
            SELECT n, count(*) FROM (SELECT count(*) n FROM secondary_reports GROUP BY delivery_id, metric) GROUP BY n""",
        "Outcome states (stage, rows, NULL counts, zeros)": """
            SELECT stage, count(*), sum(count IS NULL), sum(count=0) FROM outcome_reports GROUP BY stage""",
        "Secondary states (rows, NULL numerator, NULL denominator, zero denominator, measured zeros)": """
            SELECT count(*), sum(numerator IS NULL), sum(denominator IS NULL),
                   sum(denominator=0), sum(numerator=0 AND denominator>0) FROM secondary_reports""",
        "Comparison arms (arms per comparison, comparisons)": """
            SELECT n, count(*) FROM (SELECT count(DISTINCT arm_id) n FROM ab_tests GROUP BY comparison_id) GROUP BY n""",
        "Comparison arm coverage (deliveries per arm, arms)": """
            SELECT n, count(*) FROM (SELECT count(*) n FROM ab_tests GROUP BY comparison_id, arm_id) GROUP BY n""",
        "Comparison designs spanning cases or multiple publication dates": """
            SELECT count(*) FROM (SELECT comparison_id FROM ab_tests JOIN delivery_report USING (delivery_id)
            JOIN case_scopes USING (scope_id) GROUP BY comparison_id
            HAVING count(DISTINCT case_id)<>1 OR count(case_id)<>count(*) OR count(DISTINCT reported_on)<>1)""",
        "Arm cells without published design, final outcome, or final secondary by cutoff (all client arms)": """
            SELECT count(*), sum(b.reported_on>r.as_of),
                sum(NOT EXISTS (SELECT 1 FROM outcome_reports o WHERE o.delivery_id=d.delivery_id
                    AND o.event=r.success_event AND o.stage='outcome' AND o.reported_on<=r.as_of AND o.count IS NOT NULL)),
                sum(NOT EXISTS (SELECT 1 FROM secondary_reports s WHERE s.delivery_id=d.delivery_id
                    AND s.metric=r.secondary_metric AND s.reported_on<=r.as_of AND s.numerator IS NOT NULL))
            FROM ab_tests b JOIN delivery_report d USING (delivery_id)
            JOIN case_scopes USING (scope_id) JOIN input_cases r USING (case_id)""",
        "Date gate (release, eligible deliveries, future deliveries, no visible event, no visible guardrail, later event, later guardrail)": """
            SELECT release, count(*), sum(d.delivery_date>r.as_of),
                sum(NOT EXISTS (SELECT 1 FROM outcome_reports o WHERE o.delivery_id=d.delivery_id
                    AND o.event=r.success_event AND o.stage='outcome' AND o.reported_on<=r.as_of)),
                sum(NOT EXISTS (SELECT 1 FROM secondary_reports s WHERE s.delivery_id=d.delivery_id
                    AND s.metric=r.secondary_metric AND s.reported_on<=r.as_of)),
                sum(EXISTS (SELECT 1 FROM outcome_reports o WHERE o.delivery_id=d.delivery_id
                    AND o.event=r.success_event AND o.stage='outcome' AND o.reported_on>r.as_of)),
                sum(EXISTS (SELECT 1 FROM secondary_reports s WHERE s.delivery_id=d.delivery_id
                    AND s.metric=r.secondary_metric AND s.reported_on>r.as_of))
            FROM input_cases r JOIN case_scopes USING (case_id)
            JOIN delivery_report d USING (scope_id) WHERE eligible=1 GROUP BY release""",
    }
    for label, sql in stats.items():
        print(label, db.execute(sql).fetchall())


def case_classifications(db, requests):
    availability = {}
    for case_id, scopes, eligible_scopes, zero_scope_caps, limits, comparisons, multi_delivery_arms, segments, assets in db.execute("""
        WITH arms AS (
            SELECT case_id, comparison_id, arm_id, count(*) n
            FROM ab_tests JOIN delivery_report USING (delivery_id)
            JOIN case_scopes USING (scope_id) GROUP BY 1, 2, 3
        )
        SELECT case_id,
               (SELECT count(*) FROM case_scopes s WHERE s.case_id=r.case_id),
               (SELECT count(*) FROM case_scopes s WHERE s.case_id=r.case_id AND eligible=1),
               (SELECT count(*) FROM case_scopes s WHERE s.case_id=r.case_id AND eligible=1 AND max_spend_usd=0),
               (SELECT count(*) FROM ad_limits JOIN case_scopes s USING (scope_id) WHERE s.case_id=r.case_id),
               (SELECT count(DISTINCT comparison_id) FROM arms WHERE arms.case_id=r.case_id),
               (SELECT count(*) FROM arms WHERE arms.case_id=r.case_id AND n>1),
               (SELECT count(*) FROM video_segment_metrics JOIN delivery_report USING (delivery_id)
                JOIN case_scopes s USING (scope_id) WHERE s.case_id=r.case_id AND reported_on<=r.as_of),
               (SELECT count(DISTINCT ad_id) FROM ads JOIN delivery_report USING (ad_id)
                JOIN case_scopes s USING (scope_id) WHERE s.case_id=r.case_id AND media_path<>'')
        FROM input_cases r
    """):
        availability[case_id] = dict(scopes=scopes, eligible_scopes=eligible_scopes,
                                     zero_scope_caps=zero_scope_caps, limits=limits, comparisons=comparisons,
                                     multi_delivery_arms=multi_delivery_arms, segments=segments, ads_with_media=assets)
    for request in requests:
        case_id = request["case_id"]
        available = availability[case_id]
        yield {
            "case_id": case_id,
            "exact_question_sha256": sha256(request["question"].encode()).hexdigest(),
            "objective": request["objective"],
            "success_event": request["success_event"],
            "as_of": request["as_of"],
            "decision_deadline": request["decision_deadline"],
            "secondary_gate": f"{request['secondary_metric']} {request['secondary_operator']} {request['secondary_limit_pct']}%",
            **classify(request, available),
            "evidence_availability": available,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", action="store_true", help="Print one classification per scored case as JSON Lines")
    args = parser.parse_args()
    releases = {
        "scored": read_requests("marketing_requests.csv"),
        "public": read_requests("sample_marketing_requests.csv"),
    }
    with sqlite3.connect(":memory:", uri=True) as db:
        for table in TABLES:
            uri = (DATASET / f"{table}.sqlite").as_uri() + "?mode=ro"
            db.execute(f'ATTACH DATABASE ? AS "{table}"', (uri,))
        inspect_requests(db, releases, report=not args.cases)
        if not args.cases:
            inspect_tables(db)
            inspect_joins(db)
        classifications = list(case_classifications(db, releases["scored"]))
    if args.cases:
        for row in classifications:
            print(json.dumps(row, ensure_ascii=True, separators=(",", ":")))
    else:
        for field in ("family", "booking", "economics", "rounding", "eligibility", "calculations", "creative", "comparisons"):
            counts = Counter(re.sub(r"minimum \d+ confirmed outcomes", "minimum confirmed outcomes", label)
                             for row in classifications for label in (
                row[field] if isinstance(row[field], list) else [row[field]]
            ))
            print(f"Scored {field} counts:", dict(counts.most_common()))


if __name__ == "__main__":
    main()
