"""Restrict adjudicated media clearance to its source, authorization and reviewed scope."""

from dataclasses import dataclass

from observation_cache import digest, key
from requirements import Resolution
from reviewed_media import Gate


@dataclass(frozen=True)
class Proof:
    case_id: str
    scope_id: str
    ad_id: str
    cutoff: str
    limit_id: str | None
    signed_rule: str | None
    source_path: str
    view_key: str
    view: dict
    status: Resolution
    detail: str
    segment_ids: tuple[str, ...]


class ScopedReviewGate:
    """Use only separately adjudicated proofs; hosted records cannot enter this interface."""

    def __init__(self, proofs):
        self.proofs = {}
        for proof in proofs:
            if not isinstance(proof, Proof) or proof.status not in {Resolution.VERIFIED, Resolution.FAILED}:
                raise ValueError("The review gate accepts only independently adjudicated proof objects")
            if key(proof.view) != proof.view_key:
                raise ValueError("The evidence view identity was modified")
            self.proofs.setdefault((proof.case_id, proof.scope_id, proof.ad_id), []).append(proof)

    def __call__(self, source, item, _, bounds, segment_refs, crop_percent):
        options = self.proofs.get((source.case_id, *item.key), ())
        media_path = item.ad["media_path"] or ""
        if not options or "\n" in media_path or not media_path:
            return None
        path = (source.dataset / media_path).resolve()
        if not path.is_relative_to((source.dataset / "media").resolve()) or not path.is_file():
            return None
        candidates = [p for p in options if p.source_path == media_path and p.cutoff == str(item.req.cutoff)
                      and (p.limit_id is None or (item.limit and item.limit["limit_id"] == p.limit_id))
                      and (p.signed_rule is None or (item.limit and item.limit["reason"] == p.signed_rule))]
        if not candidates:
            return None
        asset = digest(path)
        matched = []
        for proof in candidates:
            view = proof.view
            if view["asset_sha256"] != asset:
                continue
            if view["modality"] == "video":
                if not bounds or len(bounds) != len(item.delivery_ids):
                    continue
                if not all(b["observed_intervals_ms"] == view["observed_intervals_ms"] for b in bounds):
                    continue
                if not set(proof.segment_ids) <= set(segment_refs):
                    continue
            elif view["crop_pixels"] is not None or (crop_percent is not None and crop_percent != 100):
                continue  # This study has no unseen authorized crop qualifier.
            matched.append(proof)
        if not matched or len(matched) != len(candidates):
            return None
        statuses = {p.status for p in matched}
        if len(statuses) != 1:
            return Gate(Resolution.UNRESOLVED, "Conflicting independent reviews require reconciliation.")
        refs = tuple(dict.fromkeys([item.key[1], media_path, *segment_refs,
                                   *(p.limit_id for p in matched if p.limit_id)]))
        return Gate(matched[0].status, " ".join(dict.fromkeys(p.detail for p in matched)), refs)
