"""Provenance for a locally prepared input."""

from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass(frozen=True)
class MediaInput:
    path: Path
    sha256: str
    kind: str
    point: dict | None = None
    interval_ms: tuple[int | float, int | float] | None = None
    clip_origin_ms: float | None = None
    tracks: tuple[str, ...] = ()

    def provenance(self):
        fields = asdict(self)
        fields.pop("path")
        if self.clip_origin_ms is None:
            fields.pop("clip_origin_ms")
        if not self.tracks:
            fields.pop("tracks")
        return fields
