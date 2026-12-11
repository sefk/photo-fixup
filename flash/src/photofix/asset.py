"""The Asset record: one file, plus the metadata the owner sees for it."""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from typing import Any


@dataclass
class Asset:
    """Metadata for a single photo or video file.

    ``date`` is what the owner sees today: local, naive, no offset. The offset
    that goes with it (if any) lives in ``tz_offset``.
    """

    asset_id: str
    path: str
    filename: str = ""
    kind: str = "photo"
    make: str | None = None
    model: str | None = None
    software: str | None = None
    date: str | None = None
    tz_offset: int | None = None
    date_source: str = "none"
    exif_date: str | None = None
    gps_utc: str | None = None
    lat: float | None = None
    lon: float | None = None
    width: int | None = None
    height: int | None = None
    is_screenshot: bool = False
    is_scan: bool = False
    file_mtime: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Asset":
        known = {f.name for f in dataclasses.fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in known})


def _format_offset(tz_offset: int) -> str:
    total = int(tz_offset)
    sign = "-" if total < 0 else "+"
    total = abs(total)
    hours, remainder = divmod(total, 3600)
    minutes = remainder // 60
    return f"{sign}{hours:02d}:{minutes:02d}"


def iso_with_offset(date: str | None, tz_offset: int | None) -> str | None:
    """Attach a UTC offset to a naive local date string when we know one.

    ``"2011-07-04T03:12:09"`` with ``-25200`` becomes
    ``"2011-07-04T03:12:09-07:00"``. Without an offset the naive string is
    returned unchanged; without a date, ``None``.
    """

    if not date:
        return None
    if tz_offset is None:
        return date
    return f"{date}{_format_offset(tz_offset)}"
