"""Core data model: Asset and Finding, plus time helpers.

See DESIGN.md for the field definitions. Follow them exactly.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone

_DATETIME_FIELDS = ("date", "exif_date", "gps_utc", "file_mtime")


@dataclass
class Asset:
    asset_id: str              # folder: path relative to root (posix); library: ZUUID
    path: str                  # absolute path of the original
    kind: str                  # "photo" | "video"
    filename: str              # name to parse for dates/sequence (library: original filename)
    date: datetime | None      # capture date as the owner sees it. Naive LOCAL wall time.
    tz_offset: int | None      # seconds east of UTC for `date`, if known
    date_source: str           # "exif" | "quicktime" | "filename" | "file" | "photos"
    exif_date: datetime | None  # DateTimeOriginal (or QuickTime CreateDate converted to local if offset known), naive
    gps_utc: datetime | None   # GPSDateStamp+GPSTimeStamp, naive UTC
    lat: float | None
    lon: float | None
    make: str | None
    model: str | None
    is_screenshot: bool = False
    is_scan: bool = False
    file_mtime: datetime | None = None
    extra: dict = field(default_factory=dict)   # free-form, JSON-serialisable

    @property
    def device(self) -> str:
        """'Make Model', dropping a duplicated make prefix on the model.

        make "Canon", model "Canon PowerShot S95" -> "Canon PowerShot S95".
        "unknown" when both are missing.
        """
        make = (self.make or "").strip()
        model = (self.model or "").strip()
        if make and model.startswith(make):
            model = model[len(make):].strip()
        parts = [p for p in (make, model) if p]
        return " ".join(parts) if parts else "unknown"

    @property
    def utc(self) -> datetime | None:
        """date - tz_offset when both known, else None."""
        if self.date is None or self.tz_offset is None:
            return None
        return self.date - timedelta(seconds=self.tz_offset)

    def to_dict(self) -> dict:
        d = asdict(self)
        for name in _DATETIME_FIELDS:
            value = d[name]
            if isinstance(value, datetime):
                d[name] = value.isoformat()
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Asset":
        data = dict(d)
        for name in _DATETIME_FIELDS:
            value = data.get(name)
            if isinstance(value, str):
                data[name] = datetime.fromisoformat(value)
            else:
                data[name] = value
        return cls(**data)


@dataclass
class Finding:
    asset_id: str
    path: str
    category: str              # "date" | "location"
    issue: str                 # one of the issue codes in SPEC.md
    current: dict              # {"date": iso|None, "lat": float|None, "lon": float|None}
    proposed: dict | None      # only the fields to change, or None
    confidence: float          # 0..1, rounded to 2 places
    evidence: str
    group: str | None = None
    id: str = ""               # filled in by findings.finalize

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "asset_id": self.asset_id,
            "path": self.path,
            "category": self.category,
            "issue": self.issue,
            "current": self.current,
            "proposed": self.proposed,
            "confidence": self.confidence,
            "evidence": self.evidence,
            "group": self.group,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Finding":
        return cls(
            id=d.get("id", ""),
            asset_id=d["asset_id"],
            path=d["path"],
            category=d["category"],
            issue=d["issue"],
            current=d["current"],
            proposed=d.get("proposed"),
            confidence=d["confidence"],
            evidence=d["evidence"],
            group=d.get("group"),
        )


def iso(dt: datetime | None, offset_seconds: int | None) -> str | None:
    """Format a datetime as ISO 8601, with a UTC offset when one is known.

    Microseconds are dropped. `offset_seconds` is seconds east of UTC.
    """
    if dt is None:
        return None
    dt = dt.replace(microsecond=0)
    if offset_seconds is None:
        return dt.isoformat()
    tz = timezone(timedelta(seconds=offset_seconds))
    return dt.replace(tzinfo=tz).isoformat()


def current_of(asset: Asset) -> dict:
    """The `current` dict for a finding: what the owner sees today."""
    return {
        "date": iso(asset.date, asset.tz_offset),
        "lat": asset.lat,
        "lon": asset.lon,
    }


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in km between two (lat, lon) points."""
    from math import asin, cos, radians, sin, sqrt

    r = 6371.0088  # mean Earth radius, km
    phi1, phi2 = radians(lat1), radians(lat2)
    dphi = radians(lat2 - lat1)
    dlmb = radians(lon2 - lon1)
    a = sin(dphi / 2) ** 2 + cos(phi1) * cos(phi2) * sin(dlmb / 2) ** 2
    return 2 * r * asin(sqrt(a))


_EXIF_DT_RE = re.compile(
    r"^(\d{4})[-:](\d{2})[-:](\d{2})"     # date (accept - or : separators)
    r"[T ](\d{2}):(\d{2}):(\d{2})"       # time
    r"(?:\.(\d+))?"                        # optional subseconds
    r"(?:Z|[+-]\d{2}:?\d{2})?$"             # optional offset (ignored)
)


def parse_exif_datetime(s: str | None) -> datetime | None:
    """Parse an EXIF DateTime like '2011:07:04 03:12:09'.

    Accepts optional subseconds and a trailing offset ('+02:00' / 'Z'); the
    offset is ignored -- the result is naive wall time. Returns None for empty,
    zeroed, or unparseable input.
    """
    if not s:
        return None
    m = _EXIF_DT_RE.match(s.strip())
    if not m:
        return None
    year, month, day, hour, minute, second = (int(g) for g in m.groups()[:6])
    frac = m.group(7)
    if year == 0:
        return None
    micro = int(frac[:6].ljust(6, "0")) if frac else 0
    try:
        dt = datetime(year, month, day, hour, minute, second, micro)
    except ValueError:
        return None
    return dt


def parse_gps_utc(gps_date, gps_time) -> datetime | None:
    """Combine GPSDateStamp + GPSTimeStamp into a naive UTC datetime.

    Either part missing, empty, or unparseable -> None.
    """
    if not gps_date or not gps_time:
        return None
    gps_date = str(gps_date).strip()
    gps_time = str(gps_time).strip()
    if not gps_date or not gps_time:
        return None
    return parse_exif_datetime(f"{gps_date} {gps_time}")


_OFFSET_RE = re.compile(r"^([+-])(\d{2}):?(\d{2})$")


def parse_offset(s: str | None) -> int | None:
    """'+02:00' -> 7200, '-07:00' -> -25200, 'Z' -> 0, else None."""
    if s is None:
        return None
    s = s.strip()
    if s == "Z" or s == "z":
        return 0
    m = _OFFSET_RE.match(s)
    if not m:
        return None
    sign, hours, minutes = m.groups()
    total = int(hours) * 3600 + int(minutes) * 60
    return total if sign == "+" else -total
