"""Cutoff-aware access to the release and traceable visual observations."""

from hashlib import sha256
from pathlib import Path
import json
import re
import sqlite3

from requirements import Guardrail, ReportDefinition, ReportSource, ReportStage, explicitly_partial, report_source


DATASET = Path(__file__).resolve().parents[1] / "dataset"
TABLES = (
    "ads", "case_scopes", "delivery_report", "outcome_reports",
    "secondary_reports", "ad_limits", "ab_tests",
)


class AmbiguousSnapshot(ValueError):
    pass


def latest_snapshot(rows, as_of, matches=lambda row: True, *, effective=False):
    """Pick a replacement snapshot within the caller's measurement definition."""
    visible = [
        row for row in rows if row["reported_on"] <= as_of and matches(row)
        and (not effective or row["effective_on"] <= as_of)
    ]
    if not visible:
        return None

    def version(row):
        return (row["effective_on"], row["reported_on"]) if effective else (row["reported_on"],)

    newest = max(map(version, visible))
    selected = []
    for row in visible:
        if version(row) == newest and not any(dict(row) == dict(prior) for prior in selected):
            selected.append(row)
    if len(selected) != 1:
        raise AmbiguousSnapshot(f"Conflicting snapshots at {newest}")
    return selected[0]


def assignment_notes(links):
    return [re.sub(r"n['’]t\b", " not", (row["assignment_method"] or "").casefold()) for row in links]


def contaminated_assignment(links):
    return any(re.search(
        r"\b(?:audience expansion|refill (?:delivery|block)|cannot clear \w+ overlap|"
        r"repeat shoppers|unlinked roster|overlapping subjects|never used the [^.]+ roster)\b", note
    ) for note in assignment_notes(links))


def assignment_basis(links):
    """Require affirmative assignment evidence and screen for contamination."""
    notes = assignment_notes(links)
    if contaminated_assignment(links):
        return None
    negated = (r"\b(?:non[- ]?random\w*|(?:not|never|no|without|unverified)\b(?:[- ]\w+){0,4}[- ]random\w*|"
               r"random\w*\b(?:[- ]\w+){0,4}[- ](?:not|never|unverified)\b)")
    if any(re.search(negated, note) for note in notes):
        return None
    if any(re.search(r"\b(?:not|never|without|no)\b[^.;,]{0,32}\b(?:preassigned|disjoint|deduplicat\w*)\b",
                     note) for note in notes):
        return None
    if notes and all(all(phrase in note for phrase in ("disjoint subjects", "distinct eligible keys",
                                                       "one eligible assignment per subject", "preassigned"))
                     for note in notes):
        return "audited disjoint roster"
    if len(notes) > 2 and all("assignment roster passed deduplication and no replacements joined it" in note
                              for note in notes) and all("mutually exclusive assignment roster" in
                              (link.get("held_fixed") or "").casefold() for link in links):
        return "audited disjoint roster"
    affirmative = (r"\b(?:at random|random assignment|randomized (?:share|assignment|split|group)|"
                   r"randomly assigned|assigned randomly)\b")
    if len(notes) == 2 and all(re.search(affirmative, note) for note in notes):
        return "recorded random assignment"
    if len(notes) == 2 and all(all(phrase in note for phrase in (
        "eligibility was established before randomization", "subjects were assigned to mutually exclusive arms",
        "settlement counted each eligible event once",
    )) for note in notes):
        return "recorded random assignment"
    return None


def measurement_signature(report):
    definition = (report["measurement_definition"] or "").casefold()
    semantic = definition.partition("signed review replacing the cumulative snapshot")[0].strip()
    if re.fullmatch(r"signed [\w -]+ reconciliation\. [^.]+ originally credited [^.]+removed from the "
                    r"[\w -]+ total\.", semantic):
        semantic = ""
    return report["event"], report["stage"], semantic


class Evidence:
    def __init__(self, dataset, case_id, *, historical_stills=True):
        self.dataset = dataset
        self.case_id = case_id
        self.trace = []
        self.refs = {}
        self.ambiguous_limits = set()
        self._comparisons = {}
        self._segments_attached = False
        self.historical_stills = historical_stills
        self.db = sqlite3.connect(":memory:", uri=True)
        self.db.row_factory = sqlite3.Row
        for table in TABLES:
            path = (dataset / f"{table}.sqlite").resolve().as_uri() + "?mode=ro"
            self.db.execute(f"ATTACH ? AS {table}", (path,))

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.db.close()

    def record(self, step, **details):
        self.trace.append({"case_id": self.case_id, "step": step, **details})

    def cite(self, source, detail):
        self.refs[source] = detail

    def query(self, table, filters, *, cutoff=None, date_field=None):
        clauses = [f"{key} = ?" for key in filters]
        params = list(filters.values())
        if date_field:
            clauses.append(f"{date_field} <= ?")
            params.append(cutoff)
        sql = f"SELECT * FROM {table}.{table} WHERE " + " AND ".join(clauses)
        rows = [dict(row) for row in self.db.execute(sql + " ORDER BY 1, 2", params)]
        self.record("query", table=table, filters=filters, date_field=date_field,
                    cutoff=cutoff, rows=rows)
        return rows

    def brief(self, campaign_id):
        for file in sorted((self.dataset / "campaign_briefs").glob("*.md")):
            content = file.read_text(encoding="utf-8")
            if f"`{campaign_id}`" in content:
                source = file.relative_to(self.dataset).as_posix()
                self.record("brief", source_id=source, campaign_id=campaign_id, content=content)
                self.cite(source, "Campaign audience, qualifying outcome and measurement definition.")
                return content
        raise ValueError(f"No brief for {campaign_id}")

    def snapshot(self, table, filters, cutoff, *, matches=lambda row: True, effective=False,
                 definition_keys=None):
        rows = self.query(table, filters, cutoff=cutoff, date_field="reported_on")
        return self.select_snapshot(table, filters, cutoff, [row for row in rows if matches(row)],
                                    effective=effective, definition_keys=definition_keys)

    def select_snapshot(self, table, filters, cutoff, compatible, *, effective=False, definition_keys=None):
        conflicting = definition_keys(compatible) if definition_keys else set()
        if len(conflicting) > 1:
            self.record("ambiguous_report_definition", table=table, filters=filters, definitions=sorted(conflicting))
            selected = None
        else:
            try:
                selected = latest_snapshot(compatible, cutoff, effective=effective)
            except AmbiguousSnapshot:
                self.record("ambiguous_revision", table=table, filters=filters)
                if effective:
                    self.ambiguous_limits.add((filters["scope_id"], filters["ad_id"]))
                selected = None
        id_field = "limit_id" if effective else "report_id"
        self.record("snapshot", table=table, filters=filters,
                    selected=selected[id_field] if selected else None)
        return selected

    def scopes(self):
        return self.query("case_scopes", {"case_id": self.case_id})

    def client_deliveries(self, scope_id, campaign_id, cutoff):
        seen = {}
        for delivery in self.query("delivery_report", {"scope_id": scope_id},
                                   cutoff=cutoff, date_field="delivery_date"):
            delivery_id = delivery["delivery_id"]
            if delivery_id in seen:
                if seen[delivery_id] != delivery:
                    raise ValueError(f"Conflicting facts for delivery {delivery_id}")
                continue
            seen[delivery_id] = delivery
            ad, = self.query("ads", {"ad_id": delivery["ad_id"]})
            if ad["campaign_id"] == campaign_id and ad["ad_source"] == "campaign":
                yield delivery, ad
            else:
                self.record("excluded_delivery", delivery_id=delivery["delivery_id"],
                            reason="outside client campaign", ad_id=ad["ad_id"])

    def outcome(self, delivery_id, definition: ReportDefinition, cutoff):
        filters = {"delivery_id": delivery_id, "stage": definition.stage}
        if definition.event is not None:
            filters["event"] = definition.event
        table = "outcome_reports"
        visible = self.query(table, filters, cutoff=cutoff, date_field="reported_on")
        applicable = [row for row in visible if definition.matches(row)]

        def definitions(rows):
            events = {row["event"] for row in rows}
            if len(events) > 1:
                return events
            # A signed replacement can append a revision note to the same definition.
            return {
                measurement_signature(row)[2]
                for row in rows if row["measurement_definition"] and row["settles_on"] is None and row["count"] is not None
            } - {""}

        full = [row for row in applicable if not explicitly_partial(row["measurement_definition"] or "")]
        if full and not any(explicitly_partial(term) for term in definition.definition_includes):
            applicable = full
        if definition.stage == ReportStage.OUTCOME and definition.source is None:
            operational = [
                row for row in applicable if report_source(row["measurement_definition"] or "") == ReportSource.OPERATIONAL
            ]
            qualified = [row for row in applicable if row not in operational]
            if operational:
                signed_alternative = any(report_source(row["measurement_definition"] or "") == ReportSource.SIGNED
                                         for row in qualified)
                # Competing signed and operational definitions need an explicit source choice.
                if not signed_alternative:
                    self.record("unqualified_report_source", table=table, filters=filters, source_type="operational")
                    applicable = qualified
        selected = self.select_snapshot(table, filters, cutoff, applicable, definition_keys=definitions)
        if selected:
            text = selected["measurement_definition"] or ""
            return {
                **selected, "source_type": report_source(text),
                "partial_window": explicitly_partial(text) or (
                    definition.stage == ReportStage.OUTCOME and report_source(text) == ReportSource.OPERATIONAL
                ),
            }
        return None

    def secondary(self, delivery_id, guardrail: Guardrail, cutoff):
        return self.snapshot("secondary_reports", {"delivery_id": delivery_id, "metric": guardrail.metric}, cutoff,
                             matches=lambda row: guardrail.window_days in (None, row["window_days"]),
                             definition_keys=lambda rows: {row["window_days"] for row in rows
                                                           if row["window_days"] is not None})

    def segment_reports(self, delivery_id, cutoff):
        if not (self.dataset / "video_segment_metrics.sqlite").is_file():
            return []
        if not self._segments_attached:
            path = (self.dataset / "video_segment_metrics.sqlite").resolve().as_uri() + "?mode=ro"
            self.db.execute("ATTACH ? AS video_segment_metrics", (path,))
            self._segments_attached = True
        rows = self.query("video_segment_metrics", {"delivery_id": delivery_id},
                          cutoff=cutoff, date_field="reported_on")
        grouped = {}
        for row in rows:
            key = row["segment_start_ms"], row["segment_end_ms"]
            grouped.setdefault(key, []).append(row)
        selected = []
        for bounds, versions in sorted(grouped.items()):
            try:
                selected.append(latest_snapshot(versions, cutoff))
            except AmbiguousSnapshot:
                self.record("ambiguous_segment_revision", delivery_id=delivery_id, bounds=bounds)
                return None
        return selected

    def ad_limit(self, scope_id, ad_id, cutoff):
        return self.snapshot("ad_limits", {"scope_id": scope_id, "ad_id": ad_id}, cutoff, effective=True)

    def comparisons(self, cutoff):
        if cutoff in self._comparisons:
            return self._comparisons[cutoff]
        # A design with an invisible link must never be reported as a complete subset.
        rows = self.db.execute("""
            SELECT DISTINCT b.*, d.delivery_date, s.case_id AS linked_case
            FROM ab_tests.ab_tests b
            JOIN delivery_report.delivery_report d USING (delivery_id)
            JOIN case_scopes.case_scopes s USING (scope_id)
            WHERE b.comparison_id IN (
                SELECT b2.comparison_id FROM ab_tests.ab_tests b2
                JOIN delivery_report.delivery_report d2 USING (delivery_id)
                JOIN case_scopes.case_scopes s2 USING (scope_id) WHERE s2.case_id = ?
            ) ORDER BY b.comparison_id, b.arm_id, b.delivery_id
        """, (self.case_id,))
        groups = {}
        excluded = set()
        for row in rows:
            key = row["comparison_id"]
            if row["linked_case"] != self.case_id or max(row["reported_on"], row["delivery_date"]) > cutoff:
                excluded.add(key)
            else:
                groups.setdefault(key, []).append(dict(row))
        visible = {key: links for key, links in groups.items() if key not in excluded}
        self._comparisons[cutoff] = visible
        self.record("comparison_query", cutoff=cutoff, groups=visible, excluded_ids=sorted(excluded))
        return visible

    def inspect_still(self, ad):
        if not self.historical_stills:
            return None
        media_dir = (self.dataset / "media").resolve()
        media = ad["media_path"] or ""
        path = (self.dataset / media).resolve()
        if "\n" in media or path.suffix.lower() not in {".jpg", ".jpeg", ".png"}:
            return None
        if not path.is_relative_to(media_dir) or not path.is_file():
            self.record("still_review_unavailable", ad_id=ad["ad_id"], path=media, reason="asset inaccessible")
            return None
        digest = sha256(path.read_bytes()).hexdigest()
        annotations = json.loads(Path(__file__).with_name("still_observations.json").read_text(encoding="utf-8"))
        observation = annotations.get(digest)
        if observation is None:
            self.record("still_review_unavailable", ad_id=ad["ad_id"], path=media, sha256=digest,
                        reason="asset has no verified observation")
            return None
        self.record("inspect_still", method="manual visual annotation verified by asset hash",
                    ad_id=ad["ad_id"], path=ad["media_path"], sha256=digest, observation=observation)
        self.cite(ad["ad_id"], observation["detail"])
        self.cite(ad["media_path"], observation["detail"])
        return observation
