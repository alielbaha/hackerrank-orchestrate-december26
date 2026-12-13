"""Shared CSV and data access for the independent evaluator."""

import csv
from decimal import Decimal
import json
from pathlib import Path
import sqlite3

DATASET = Path(__file__).resolve().parents[2] / "dataset"


def d(value):
    return Decimal(str(value))


def money_equal(actual, expected):
    return actual is not None and not isinstance(actual, bool) and d(actual) == expected


def ratio_equal(actual, expected):
    if expected is None:
        return actual is None
    return actual is not None and type(actual) in (int, float) and d(actual) == round(expected, 10)


class Audit:
    def __init__(self):
        self.errors = []

    def check(self, valid, message):
        if not valid:
            self.errors.append(message)

    def ratio(self, actual, expected, label):
        self.check(ratio_equal(actual, expected), f"{label}: expected {expected}, got {actual}")


def attach(dataset):
    db = sqlite3.connect(":memory:", uri=True)
    db.row_factory = sqlite3.Row
    for table in ("ads", "case_scopes", "delivery_report", "outcome_reports",
                  "secondary_reports", "ad_limits", "ab_tests"):
        uri = (dataset / f"{table}.sqlite").resolve().as_uri() + "?mode=ro"
        db.execute(f"ATTACH ? AS {table}", (uri,))
    return db


def read_plans(path, dataset=DATASET):
    with (dataset / "output.csv").open(encoding="utf-8-sig", newline="") as template:
        header = next(csv.reader(template))
    with path.open(encoding="utf-8", newline="") as file:
        reader = csv.DictReader(file)
        if reader.fieldnames != header:
            raise ValueError(f"Incorrect CSV header: {reader.fieldnames}")
        result = {}
        for row in reader:
            case_id = row["case_id"]
            if None in row or None in row.values() or case_id in result:
                raise ValueError(f"Malformed or duplicate case row: {case_id}")
            for field in header:
                if field.endswith("_json"):
                    row[field] = json.loads(row[field], parse_constant=reject_constant)
                    if not isinstance(row[field], list) or any(not isinstance(item, dict) for item in row[field]):
                        raise ValueError(f"{case_id}/{field} must be an array of objects")
            result[case_id] = row
    return result


def reject_constant(constant):
    raise ValueError(f"Invalid JSON numeric constant: {constant}")


