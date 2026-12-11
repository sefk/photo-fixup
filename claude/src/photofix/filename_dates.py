"""Extract a capture date from a file name.

`parse(name)` returns `(naive datetime, precision)` with precision "second"
or "day", or None when the name carries no believable date. Impossible
values (month 13, hour 25) and years outside 1990..2100 are rejected, and
sequence numbers (`IMG_1234`) and UUIDs never match.
"""
from __future__ import annotations

import re
from datetime import datetime

MIN_YEAR = 1990
MAX_YEAR = 2100

_UUID = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)

_AMPM = r"(?:[\s ]*([AaPp])\.?[Mm]\.?)?"

# 20170704_101500, PXL_20190812_154501123, IMG-20170704-101500
_COMPACT_DT = re.compile(
    r"(?<!\d)(\d{4})(\d{2})(\d{2})[_-]?(\d{2})(\d{2})(\d{2})\d{0,3}(?!\d)"
)
# 2017-07-04 10.15.00, 2017-07-04_10-15-00, Screenshot 2019-03-02 at 10.11.12 AM,
# signal-2020-01-02-10-15-00-123
_DASH_DT = re.compile(
    r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?:[ _T]+(?:at[ _]+)?|-)"
    r"(\d{1,2})[.\-:_](\d{2})[.\-:_](\d{2})(?!\d)" + _AMPM
)
# signal-2020-01-02-101500
_DASH_DCOMPACT = re.compile(
    r"(?<!\d)(\d{4})-(\d{2})-(\d{2})[ _T-]+(\d{2})(\d{2})(\d{2})(?!\d)"
)
# Day precision. A date followed by a six-digit group that failed to parse as
# a time is rejected rather than downgraded.
_DASH_DAY = re.compile(
    r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)"
    r"(?![ _T-]+(?:at[ _]+)?\d{2}[.\-:_]?\d{2}[.\-:_]?\d{2}(?!\d))"
)
_COMPACT_DAY = re.compile(r"(?<!\d)(\d{4})(\d{2})(\d{2})(?!\d)(?![_-]?\d{6}(?!\d))")


def _build(y, mo, d, h=0, mi=0, s=0, ampm: str | None = None) -> datetime | None:
    y, mo, d, h, mi, s = (int(v) for v in (y, mo, d, h, mi, s))
    if not MIN_YEAR <= y <= MAX_YEAR:
        return None
    if ampm:
        if not 1 <= h <= 12:
            return None
        h = h % 12 + (12 if ampm.lower() == "p" else 0)
    try:
        return datetime(y, mo, d, h, mi, s)
    except ValueError:
        return None


def parse(name: str) -> tuple[datetime, str] | None:
    """Parse a capture date out of a file name (see module docstring)."""
    if not name:
        return None
    name = _UUID.sub("_", name)
    for rx in (_DASH_DT, _DASH_DCOMPACT, _COMPACT_DT):
        for m in rx.finditer(name):
            g = m.groups()
            dt = _build(*g[:6], ampm=g[6] if len(g) > 6 else None)
            if dt:
                return dt, "second"
    for rx in (_DASH_DAY, _COMPACT_DAY):
        for m in rx.finditer(name):
            dt = _build(*m.groups())
            if dt:
                return dt, "day"
    return None
