"""Shared data contract between scanners, detectors, review and apply.

Scanners (folder / library) produce `Asset`s. Detectors consume a list of
Assets and return `Finding`s. Nothing in this module does I/O.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta, timezone

CATEGORY = {
    "date_missing": "date",
    "date_implausible": "date",
    "date_mismatch": "date",
    "date_shifted": "date",
    "location_missing": "location",
    "location_invalid": "location",
    "location_outlier": "location",
}


@dataclass
class Asset:
    asset_id: str                 # folder: relative path; library: ZASSET.ZUUID
    path: str                     # absolute path to the original file
    filename: str                 # original file name (used for filename dates, sequence numbers)
    kind: str = "photo"           # "photo" | "video"
    make: str | None = None
    model: str | None = None
    # What the owner sees today, as local wall-clock time (naive).
    date: datetime | None = None
    tz_offset: int | None = None  # seconds east of UTC for `date`, when known
    # True when `date` comes from embedded capture metadata (EXIF
    # DateTimeOriginal / CreateDate, QuickTime CreationDate). False when it is
    # only a file-system / import date.
    date_from_metadata: bool = False
    exif_date: datetime | None = None   # embedded capture date, naive local
    gps_datetime: datetime | None = None  # GPS timestamp, aware (UTC)
    lat: float | None = None
    lon: float | None = None
    file_date: datetime | None = None   # file mtime (folder) / import date (library), naive local
    is_screenshot: bool = False
    is_scan: bool = False
    width: int | None = None
    height: int | None = None
    extra: dict = field(default_factory=dict)  # scanner-specific bits, never required

    @property
    def camera(self) -> str:
        """Stable device key used to group photos into runs."""
        if self.make or self.model:
            return f"{(self.make or '').strip()} {(self.model or '').strip()}".strip()
        return "unknown"

    @property
    def has_location(self) -> bool:
        return self.lat is not None and self.lon is not None

    @property
    def utc(self) -> datetime | None:
        """`date` as aware UTC if the offset is known, else None."""
        if self.date is None or self.tz_offset is None:
            return None
        return (self.date - timedelta(seconds=self.tz_offset)).replace(tzinfo=timezone.utc)

    def iso_date(self) -> str | None:
        return iso(self.date, self.tz_offset)


def iso(d: datetime | None, tz_offset: int | None = None) -> str | None:
    """ISO 8601, with a UTC offset when one is known."""
    if d is None:
        return None
    d = d.replace(microsecond=0, tzinfo=None)
    if tz_offset is None:
        return d.isoformat()
    return d.replace(tzinfo=timezone(timedelta(seconds=tz_offset))).isoformat()


def finding_id(asset_id: str, issue: str) -> str:
    """Stable across reruns on the same input."""
    h = hashlib.sha1(f"{asset_id}\x00{issue}".encode()).hexdigest()[:12]
    return f"f-{h}"


@dataclass
class Finding:
    asset_id: str
    path: str
    issue: str
    current: dict                 # {"date": iso|None, "lat": float|None, "lon": float|None}
    proposed: dict | None         # only fields to change; None = wrong but unknown fix
    confidence: float
    evidence: str
    group: str | None = None
    id: str = ""
    category: str = ""

    def __post_init__(self):
        if self.issue not in CATEGORY:
            raise ValueError(f"unknown issue {self.issue}")
        self.category = CATEGORY[self.issue]
        if not self.id:
            self.id = finding_id(self.asset_id, self.issue)
        self.confidence = round(max(0.0, min(1.0, float(self.confidence))), 2)

    def to_dict(self) -> dict:
        d = asdict(self)
        order = ["id", "asset_id", "path", "category", "issue", "current",
                 "proposed", "confidence", "evidence", "group"]
        return {k: d[k] for k in order}


def current_of(a: Asset) -> dict:
    return {"date": a.iso_date(), "lat": a.lat, "lon": a.lon}
