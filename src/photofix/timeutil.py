"""Dates: parsing them, reading them out of file names, and camera ages.

Everything here is pure and standard-library only, so the detectors can be
unit tested by handing them strings.
"""

from __future__ import annotations

import os
import re
from datetime import datetime

DATE_FORMAT = "%Y-%m-%dT%H:%M:%S"

# Years we believe a file name could really mean. Outside this range a run of
# digits is a serial number, not a date.
MIN_YEAR = 1990
MAX_YEAR = 2039


# --------------------------------------------------------------------------
# parsing and formatting
# --------------------------------------------------------------------------


def parse_dt(value: object) -> datetime | None:
    """Parse ``YYYY-MM-DDTHH:MM:SS`` into a naive datetime.

    Tolerates the variants that show up in metadata (space instead of ``T``,
    sub-seconds, a trailing UTC offset, which is dropped). Returns ``None``
    for ``None``, empty strings and garbage; never raises.
    """

    if value is None:
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    text = str(value).strip()
    if not text:
        return None
    try:
        parsed = datetime.strptime(text, DATE_FORMAT)
    except ValueError:
        candidate = text
        if re.match(r"^\d{4}-\d{2}-\d{2} \d", candidate):
            candidate = candidate.replace(" ", "T", 1)
        try:
            parsed = datetime.fromisoformat(candidate)
        except ValueError:
            return None
    return parsed.replace(tzinfo=None)


def fmt_dt(dt: datetime) -> str:
    """Render a datetime as ``YYYY-MM-DDTHH:MM:SS`` (year always 4 digits)."""

    naive = dt.replace(tzinfo=None) if dt.tzinfo is not None else dt
    return (
        f"{naive.year:04d}-{naive.month:02d}-{naive.day:02d}"
        f"T{naive.hour:02d}:{naive.minute:02d}:{naive.second:02d}"
    )


# --------------------------------------------------------------------------
# dates in file names
# --------------------------------------------------------------------------

# "2011-07-04", "2011_07_04", "2011.07.04", "2011 07 04"
_SEPARATED_DATE = re.compile(r"(?<!\d)(\d{4})[-._ ](\d{1,2})[-._ ](\d{1,2})(?!\d)")

# A run of digits long enough to hold a compact date: 20110704 or 20110704031209.
_DIGIT_RUN = re.compile(r"(?<!\d)(\d{8,})(?!\d)")

# Text right after a date that gives a time of day: " at 03.12.09", "_03-12-09",
# " 03:12:09", " 03 12 09".
_TIME_SEPARATED = re.compile(
    r"^[\s_.\-/]*(?:at[\s_.\-/]*)?(\d{1,2})[:.\- ](\d{2})[:.\- ](\d{2})(?!\d)"
)

# ... or a compact one: "_031209", ".031209123" (Pixel writes milliseconds).
_TIME_COMPACT = re.compile(r"^[\s_.\-T/]*(\d{6})(?:\d{3})?(?!\d)")


def _build(year: int, month: int, day: int, hour: int = 0, minute: int = 0,
           second: int = 0) -> datetime | None:
    """A real calendar date/time inside the believable year range, else None."""

    if not MIN_YEAR <= year <= MAX_YEAR:
        return None
    try:
        return datetime(year, month, day, hour, minute, second)
    except ValueError:
        return None


def _time_after(stem: str, index: int) -> tuple[int, int, int] | None:
    """Hours/minutes/seconds written immediately after position ``index``."""

    rest = stem[index:]
    m = _TIME_SEPARATED.match(rest)
    if m:
        return int(m.group(1)), int(m.group(2)), int(m.group(3))
    m = _TIME_COMPACT.match(rest)
    if m:
        digits = m.group(1)
        return (int(digits[0:2]), int(digits[2:4]), int(digits[4:6]))
    return None


def filename_date(name: str | None) -> tuple[datetime, bool] | None:
    """A date embedded in a file name, and whether it carried a time of day.

    ``("IMG_20110704_031209.jpg")`` -> ``(datetime(2011, 7, 4, 3, 12, 9), True)``;
    ``("2011-07-04.jpg")`` -> ``(datetime(2011, 7, 4), False)``. Returns
    ``None`` when the name holds no believable date (``IMG_1234.JPG``, a UUID).
    Never raises.
    """

    if not name:
        return None
    text = str(name)
    stem = os.path.splitext(os.path.basename(text.replace("\\", "/")))[0]
    if not stem:
        return None

    candidates: list[tuple[int, datetime, bool]] = []

    for m in _SEPARATED_DATE.finditer(stem):
        date = _build(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if date is None:
            continue
        time_parts = _time_after(stem, m.end())
        if time_parts:
            stamped = _build(date.year, date.month, date.day, *time_parts)
            if stamped is not None:
                candidates.append((m.start(), stamped, True))
                continue
        candidates.append((m.start(), date, False))

    for m in _DIGIT_RUN.finditer(stem):
        digits = m.group(1)
        if len(digits) == 14:
            date = _build(int(digits[0:4]), int(digits[4:6]), int(digits[6:8]))
            if date is None:
                continue
            stamped = _build(
                date.year, date.month, date.day,
                int(digits[8:10]), int(digits[10:12]), int(digits[12:14]),
            )
            if stamped is not None:
                candidates.append((m.start(), stamped, True))
            else:
                candidates.append((m.start(), date, False))
            continue
        if len(digits) != 8:
            continue
        date = _build(int(digits[0:4]), int(digits[4:6]), int(digits[6:8]))
        if date is None:
            continue
        time_parts = _time_after(stem, m.end())
        if time_parts:
            stamped = _build(date.year, date.month, date.day, *time_parts)
            if stamped is not None:
                candidates.append((m.start(), stamped, True))
                continue
        candidates.append((m.start(), date, False))

    if not candidates:
        return None
    _, dt, has_time = min(candidates, key=lambda item: item[0])
    return dt, has_time


# --------------------------------------------------------------------------
# when a camera started existing
# --------------------------------------------------------------------------

_IPHONE_YEARS = {
    "IPHONE": 2007,
    "IPHONE 3G": 2008,
    "IPHONE 3GS": 2009,
    "IPHONE 4": 2010,
    "IPHONE 4S": 2011,
    "IPHONE 5": 2012,
    "IPHONE 5C": 2013,
    "IPHONE 5S": 2013,
    "IPHONE 6": 2014,
    "IPHONE 6S": 2015,
    "IPHONE SE": 2016,
    "IPHONE 7": 2016,
    "IPHONE 8": 2017,
    "IPHONE X": 2017,
    "IPHONE XS": 2018,
    "IPHONE XR": 2018,
    "IPHONE 11": 2019,
    "IPHONE 12": 2020,
    "IPHONE 13": 2021,
    "IPHONE 14": 2022,
    "IPHONE 15": 2023,
    "IPHONE 16": 2024,
    "IPHONE 17": 2025,
}

_OTHER_MODELS_RAW = {
    "Canon PowerShot S95": 2010,
    "Canon EOS 5D Mark II": 2008,
    "NIKON D90": 2008,
    "NIKON D5000": 2009,
    "DSC-RX100": 2012,
}

_VENDORS = (
    "APPLE", "GOOGLE", "CANON", "NIKON", "SONY", "SAMSUNG", "FUJIFILM",
    "OLYMPUS", "PANASONIC", "LEICA", "HTC", "LG", "MOTOROLA", "HUAWEI",
    "ONEPLUS", "RICOH", "PENTAX", "EPSON",
)

_PIXEL_RE = re.compile(r"^PIXEL[\s]+(\d+)")


def _norm(value: object) -> str:
    """Upper-case, hyphens and underscores to spaces, runs of spaces folded."""

    text = str(value or "").upper().replace("-", " ").replace("_", " ")
    return " ".join(text.split())


# Keys normalized the same way the incoming strings are.
_OTHER_MODELS = {_norm(k): v for k, v in _OTHER_MODELS_RAW.items()}

# The same cameras written without their vendor: "PowerShot S95", "D90".
_OTHER_MODELS_BARE = {
    key.split(" ", 1)[1]: year for key, year in _OTHER_MODELS.items() if " " in key
}


def _forms(value: object) -> set[str]:
    """One metadata field as written, and without a leading vendor name."""

    text = _norm(value)
    forms: set[str] = set()
    if not text:
        return forms
    forms.add(text)
    for vendor in _VENDORS:
        if text.startswith(vendor + " "):
            stripped = text[len(vendor) + 1 :].strip()
            if stripped:
                forms.add(stripped)
    return forms


def _variants(make: object, model: object) -> list[str]:
    """Every way of writing this camera: each field alone, and make + model."""

    make_forms = _forms(make)
    model_forms = _forms(model)
    out = set(make_forms) | set(model_forms)
    for make_form in make_forms:
        for model_form in model_forms:
            if model_form != make_form and not model_form.startswith(make_form + " "):
                out.add(f"{make_form} {model_form}")
    return sorted(out)


def _iphone_year(text: str) -> int | None:
    if not text.startswith("IPHONE"):
        return None
    # Device identifiers such as "iPhone15,2" read as "iPhone 15".
    m = re.match(r"^IPHONE(?=\d)", text)
    if m:
        text = "IPHONE " + text[len("IPHONE") :]
    best_key = None
    for key in _IPHONE_YEARS:
        if text.startswith(key):
            if best_key is None or len(key) > len(best_key):
                best_key = key
    return None if best_key is None else _IPHONE_YEARS[best_key]


def _pixel_year(text: str) -> int | None:
    if not text.startswith("PIXEL"):
        return None
    m = _PIXEL_RE.match(text)
    if m:
        number = int(m.group(1))
        return 2016 + number - 1 if number >= 1 else None
    if text in ("PIXEL", "PIXEL XL"):
        return 2016
    return None


def camera_release_year(make: str | None, model: str | None) -> int | None:
    """The year a camera reached the market, or None when we do not know.

    Used only to say "this photo cannot predate this camera", so an unknown
    model is simply no evidence. Matching ignores case, punctuation and
    whether the vendor sits in ``make``, ``model`` or both.
    """

    candidates = _variants(make, model)
    if not candidates:
        return None

    for text in candidates:
        year = _iphone_year(text)
        if year is not None:
            return year
        year = _pixel_year(text)
        if year is not None:
            return year

    # "PowerShot S95" is the same camera as "Canon PowerShot S95".
    for text in candidates:
        if text in _OTHER_MODELS:
            return _OTHER_MODELS[text]
        if text in _OTHER_MODELS_BARE:
            return _OTHER_MODELS_BARE[text]
    return None
