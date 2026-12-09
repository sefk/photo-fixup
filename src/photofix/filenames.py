"""Parse capture dates and sequence counters out of file names."""
from __future__ import annotations

import re
from datetime import datetime

_YEAR_MIN = 1990
_YEAR_MAX = 2100

_EXT_RE = re.compile(r"\.[A-Za-z0-9]+$")
_COMPACT_DATE_RE = re.compile(r"(?<!\d)(\d{4})(\d{2})(\d{2})(?!\d)")
_DASHED_DATE_RE = re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)")
_DIGITS_RE = re.compile(r"\d+")
_TIME_SEP_RE = re.compile(r"(\d{1,2})[.:_-](\d{2})[.:_-](\d{2})")
_AMPM_RE = re.compile(r"\s*([ap])\.?\s*m\.?", re.IGNORECASE)
_SEQ_RE = re.compile(r"^([A-Za-z_]+)(\d{3,7})$")
_SCAN_RE = re.compile(r"(?:^|[^a-z0-9])scan")


def _stem(name: str) -> str:
    """File name without its extension."""
    return _EXT_RE.sub("", name)


def _validate(year: int, month: int, day: int) -> bool:
    return _YEAR_MIN <= year <= _YEAR_MAX and 1 <= month <= 12 and 1 <= day <= 31


def _make_time(digits: str) -> tuple[int, int, int, int] | None:
    """(hour, minute, second, microsecond) from a compact digit run."""
    if len(digits) == 6:
        try:
            return int(digits[0:2]), int(digits[2:4]), int(digits[4:6]), 0
        except ValueError:
            return None
    if len(digits) == 9:
        try:
            return int(digits[0:2]), int(digits[2:4]), int(digits[4:6]), int(digits[6:9]) * 1000
        except ValueError:
            return None
    return None


def date_from_filename(name: str) -> tuple[datetime, bool] | None:
    """Extract a capture date from a file name.

    Returns (datetime, has_time_of_day), or None when the name has no usable
    date. Case-insensitive; any extension. Impossible dates (month 13, year
    outside 1990..2100) are rejected.
    """
    stem = _stem(name).lower()

    # Compact runs: 20110704_031209, IMG-20110704-WA0001, PXL_20210704_031209123
    m = _COMPACT_DATE_RE.search(stem)
    if m:
        year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if not _validate(year, month, day):
            return None
        has_time = False
        micro = 0
        time_digits = ""
        if len(m.group(1) + m.group(2) + m.group(3)) == 8:
            # look at the next digit run after the date
            nxt = _DIGITS_RE.search(stem, m.end())
            if nxt and nxt.start() == _end_of_non_digits(stem, m.end()) and len(nxt.group()) in (6, 9):
                parsed = _make_time(nxt.group())
                if parsed is not None:
                    time_digits = nxt.group()
        if time_digits:
            hour, minute, second, micro = _make_time(time_digits)
            try:
                return datetime(year, month, day, hour, minute, second, micro), True
            except ValueError:
                return None
        try:
            return datetime(year, month, day), False
        except ValueError:
            return None

    # Dashed: 2011-07-04 03.12.09, 2011-07-04_03-12-09,
    # Screenshot 2011-07-04 at 03.12.09, Screen Shot 2011-07-04 at 3.12.09 PM
    m = _DASHED_DATE_RE.search(stem)
    if m:
        year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if not _validate(year, month, day):
            return None
        rest = stem[m.end():]
        tm = _TIME_SEP_RE.search(rest)
        if tm:
            hour, minute, second = int(tm.group(1)), int(tm.group(2)), int(tm.group(3))
            ampm = _AMPM_RE.match(rest, tm.end())
            if ampm:
                if ampm.group(1) == "p" and hour < 12:
                    hour += 12
                elif ampm.group(1) == "a" and hour == 12:
                    hour = 0
            try:
                return datetime(year, month, day, hour, minute, second), True
            except ValueError:
                return None
        try:
            return datetime(year, month, day), False
        except ValueError:
            return None

    return None


def _end_of_non_digits(s: str, start: int) -> int:
    """Index of the first digit at or after start, or len(s) if none."""
    for i in range(start, len(s)):
        if s[i].isdigit():
            return i
    return len(s)


def sequence_number(name: str) -> tuple[str, int] | None:
    """Camera counter, e.g. IMG_3101.JPG -> ('IMG_', 3101).

    None when the name is a date name or has no trailing 3-7 digit counter.
    """
    if date_from_filename(name) is not None:
        return None
    m = _SEQ_RE.match(_stem(name))
    if not m:
        return None
    return (m.group(1), int(m.group(2)))


def looks_like_screenshot(name: str) -> bool:
    low = name.lower()
    return low.startswith("screenshot") or low.startswith("screen shot")


def looks_like_scan(name: str) -> bool:
    """'scan' as a word or prefix of the file name, case-insensitive."""
    return _SCAN_RE.search(name.lower()) is not None
