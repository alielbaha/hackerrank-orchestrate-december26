"""Freeze a development sample using inventory metadata and declared stratification."""

from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "development/phase4b4"
INVENTORY = ROOT / "development/phase4b1/evidence"
SEED = "phase4b4-v1-metadata-strata"


def stable_rank(value):
    return sha256(f"{SEED}/{value}".encode()).hexdigest()


def freeze(path, document):
    content = (json.dumps(document, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()
    with Path(path).open("xb") as handle:
        handle.write(content)
    return sha256(content).hexdigest()


def condition_bindings(inventory):
    bindings = defaultdict(dict)
    for packet in inventory["packets"].values():
        if packet["kind"] != "placement_rule":
            continue
        for cid, use in packet["cases"].items():
            if use["priority"] != "funding":
                continue
            for link in use["links"]:
                if link["role"] != "current_candidate":
                    continue
                for view in link["views"]:
                    doc = {"case_id": cid, "ad_id": link["ad_id"], "scope_id": link["scope_id"],
                           "delivery_id": link["delivery_id"], "as_of": use["as_of"],
                           "condition": packet["question"], "signed_rule": link["effective_rule"],
                           "limit_id": link["limit_id"],
                           "segment_ids": sorted(r["segment_report_id"] for r in link["segment_reports"])}
                    key = json.dumps(doc, sort_keys=True)
                    bindings[view][key] = doc
    return {view: list(records.values()) for view, records in bindings.items()}


def selection(inventory, prior_assets):
    views = inventory["views"]
    all_groups, candidates = defaultdict(set), defaultdict(set)
    tags, bindings = {}, condition_bindings(inventory)
    for view_key, view in views.items():
        identity = view["identity"]
        asset = identity["asset_sha256"]
        all_groups[asset].add(view_key)
        if asset in prior_assets or view.get("reuse_record_keys"):
            continue
        if identity["modality"] == "video" and not identity["observed_intervals_ms"]:
            continue
        candidates[asset].add(view_key)
        hints = " ".join(b["condition"] for b in bindings.get(view_key, ())).casefold()
        flags = {identity["modality"]}
        if view["requires_audio_review"]:
            flags.add("audio")
        if identity["crop_pixels"]:
            flags.add("crop")
        if re.search(r"\b(?:screen|ui|menu|app|dialog|dashboard|control|workflow)\b", hints):
            flags.add("ui")
        if re.search(r"\b(?:text|wording|caption|copy|headline|label|address|language)\b", hints):
            flags.add("text")
        if re.search(r"\b(?:not|only|without|omit|exclud\w+|reject\w+)\b", hints):
            flags.add("exclusion")
        if view["requires_continuous_review"]:
            flags.add("short_event_risk")
        if bindings.get(view_key):
            flags.add("placement_condition")
        tags[view_key] = flags

    eligible = set().union(*candidates.values())
    budgets = {"image": 13, "video": 9}
    selected, used = set(), Counter()

    def group_counts(group):
        return Counter(views[k]["identity"]["modality"] for k in group - selected)

    def fits(group):
        return all(used[k] + n <= budgets[k] for k, n in group_counts(group).items())

    def add(group):
        used.update(group_counts(group))
        selected.update(group)

    ranked = sorted(candidates, key=stable_rank)
    # Reserve one group for the scarce strata and keep every selected asset's eligible views together.
    for flag in ("audio", "crop", "ui", "short_event_risk", "text", "exclusion"):
        if any(flag in tags[k] for k in selected):
            continue
        match = next((candidates[a] for a in ranked if fits(candidates[a]) and any(flag in tags[k] for k in candidates[a])), None)
        if match:
            add(match)
    repeated = next((candidates[a] for a in ranked if len(candidates[a]) > 1 and fits(candidates[a])), None)
    if repeated:
        add(repeated)

    case_views = defaultdict(set)
    for view_key, records in bindings.items():
        for b in records:
            case_views[b["case_id"]].add(view_key)
    for cid in sorted(case_views, key=stable_rank):
        member_keys = case_views[cid]
        if member_keys <= eligible:
            groups = set().union(*(candidates[views[k]["identity"]["asset_sha256"]] for k in member_keys))
            if fits(groups):
                add(groups)
    for asset in ranked:
        if fits(candidates[asset]):
            add(candidates[asset])
    if not 20 <= len(selected) <= 25:
        raise ValueError("Sample could not meet the frozen size range")

    cases = {cid: {"sample_complete": keys <= selected, "views": sorted(keys)}
             for cid, keys in case_views.items() if keys & selected}
    # One scored case per equivalent visual condition and candidate bundle, keeping multiplicities visible.
    signatures = set()
    for cid in sorted(cases, key=stable_rank):
        item = cases[cid]
        signatures_for_case = {b["condition"] for k in item["views"] for b in bindings[k] if b["case_id"] == cid}
        signature = (tuple(item["views"]), tuple(sorted(signatures_for_case)))
        item["score_case"] = signature not in signatures
        signatures.add(signature)
    records = []
    for index, view_key in enumerate(sorted(selected, key=stable_rank), 1):
        view = views[view_key]
        asset = view["identity"]["asset_sha256"]
        records.append({"id": f"v{index:02}", "view_sha256": view_key, "asset_sha256": asset,
                        "tags": sorted(tags[view_key] | ({"reused_asset"} if len(candidates[asset]) > 1 else set())),
                        "view": {k: view[k] for k in ("identity", "reference", "requires_audio_review", "requires_continuous_review")},
                        "image": view.get("image"), "binding_count": len(bindings.get(view_key, []))})
    counts = Counter(tag for r in records for tag in r["tags"])
    return {"seed": SEED, "views": records, "view_counts": counts,
            "selected_assets": len({r["asset_sha256"] for r in records}),
            "prior_assets_excluded": sorted(prior_assets), "reserve_views": len(eligible - selected),
            "reserve_assets": len({views[k]["identity"]["asset_sha256"] for k in eligible - selected})}, {
                "bindings": {r["id"]: bindings.get(r["view_sha256"], []) for r in records}, "cases": cases}


if __name__ == "__main__":
    library = json.loads((INVENTORY / "inventory.json").read_bytes())
    old = json.loads((ROOT / "development/phase4b2/selection.json").read_bytes())
    excluded = {v["original"]["sha256"] for v in old.values()}
    excluded.update(v["identity"]["asset_sha256"] for v in library["reusable_observations"].values())
    chosen, assessment = selection(library, excluded)
    manifest = OUT / "selection.json"
    digest = freeze(manifest, chosen)
    acceptance = (ROOT / "code/docs/phase4b4.md").read_bytes()
    with (OUT / "acceptance_snapshot.md").open("xb") as handle:
        handle.write(acceptance)
    freeze(OUT / "selection_freeze.json", {"sha256": digest,
           "acceptance_sha256": sha256(acceptance).hexdigest()})
    freeze(OUT / "adjudication_inputs.json", assessment)
    print(json.dumps({"views": len(chosen["views"]), "counts": chosen["view_counts"], "sha256": digest,
                      "reserve_views": chosen["reserve_views"], "reserve_assets": chosen["reserve_assets"]}))
