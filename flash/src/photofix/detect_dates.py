"""Per-photo date checks: missing, implausible and contradictory dates.

Every detector here works on ``Asset`` records only — no exiftool, no file
system, no database — so they can be tested by building assets in code. One
asset produces at most one date finding: the checks are ordered from "we are
sure something is wrong" to "these two sources disagree", and the first one
that fires wins.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta

from .asset import Asset, iso_with_offset
from .findings import Finding, make_finding
from .timeutil import camera_release_year, filename_date, fmt_dt, parse_dt

# Jan 1 of these years is what a clock looks like after a reset: firmware and
# epoch defaults. The time is near midnight too.
DEFAULT_CLOCK_YEARS = frozenset({1970, 1980, 2000, 2001, 2002, 2004, 2005, 2010})

# A reset clock keeps ticking, so accept up to an hour past midnight.
DEFAULT_CLOCK_LIMIT = time(1, 0)

FUTURE_GRACE = timedelta(days=1)

# Earliest year a digital camera could have taken the picture.
FIRST_DIGITAL_CAMERA_YEAR = 1995

# date_source values meaning "the file itself has no capture date".
NO_DATE_SOURCES = frozenset({"file", "none"})

FILENAME_TOLERANCE = 120  # seconds
EMBEDDED_TOLERANCE = 60  # seconds
# A difference this close to a multiple of a quarter hour is the two sources
# disagreeing about the zone, not about the moment.
TIMEZONE_SHAPE_SLACK = 120
GPS_TOLERANCE = 300  # seconds
MAX_UTC_OFFSET = timedelta(hours=14)
# Two zones can sit up to 26 h apart (+14:00 vs -12:00), which is how wide a
# difference rule 4 still excuses as "the two sources disagree about the zone".
MAX_ZONE_GAP = timedelta(hours=26)
QUARTER_HOUR = 900  # seconds


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------


def proposed_date(asset: Asset, dt: datetime | None) -> dict[str, str] | None:
    """The ``proposed`` payload for a corrected local date.

    Carries the asset's UTC offset when we know one, so the value means the
    same instant to whoever reads it.
    """

    if dt is None:
        return None
    return {"date": iso_with_offset(fmt_dt(dt), asset.tz_offset)}


def _camera_name(asset: Asset) -> str:
    parts = [str(p).strip() for p in (asset.make, asset.model) if p and str(p).strip()]
    if len(parts) == 2 and parts[1].lower().startswith(parts[0].lower()):
        parts = parts[1:]
    return " ".join(parts) or "this camera"


def _human_delta(seconds: float) -> str:
    total = int(round(abs(seconds)))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours and minutes:
        return f"{hours}h {minutes}m"
    if hours:
        return f"{hours}h"
    if minutes:
        return f"{minutes}m"
    return f"{secs}s"


def _with_filename(
    reason: str, fn: tuple[datetime, bool] | None, verb: str = "gives"
) -> str:
    if fn is None:
        return f"{reason}; no date in the file name"
    return f"{reason}; file name {verb} {fmt_dt(fn[0])}"


# --------------------------------------------------------------------------
# the checks; each returns a Finding or None
# --------------------------------------------------------------------------


def _implausible(
    asset: Asset, dt: datetime, fn: tuple[datetime, bool] | None, now: datetime
) -> Finding | None:
    """Rule 1: dates that cannot be a capture date."""

    reason: str | None = None
    confidence = 0.0

    if (
        dt.month == 1
        and dt.day == 1
        and dt.year in DEFAULT_CLOCK_YEARS
        and dt.time() < DEFAULT_CLOCK_LIMIT
    ):
        reason, confidence = f"date {fmt_dt(dt)} is a clock-reset default", 0.95
    elif dt.year < 1900:
        reason, confidence = f"date {fmt_dt(dt)} is before 1900", 0.95
    elif dt > now + FUTURE_GRACE:
        reason, confidence = (
            f"date {fmt_dt(dt)} is in the future (now {fmt_dt(now)})",
            0.95,
        )
    else:
        released = camera_release_year(asset.make, asset.model)
        if released is not None and dt.year < released:
            reason, confidence = (
                f"date {fmt_dt(dt)} predates the {_camera_name(asset)}, "
                f"released in {released}",
                0.9,
            )
        elif asset.make and not asset.is_scan and dt.year < FIRST_DIGITAL_CAMERA_YEAR:
            reason, confidence = (
                f"date {fmt_dt(dt)} is before digital cameras existed",
                0.7,
            )

    if reason is None:
        return None

    if fn is None:
        proposed = None
    elif fn[1]:
        proposed = fn[0]
    else:
        proposed = fn[0].replace(hour=dt.hour, minute=dt.minute, second=dt.second)

    return make_finding(
        asset,
        "date",
        "date_implausible",
        proposed_date(asset, proposed),
        confidence,
        _with_filename(reason, fn),
    )


def _missing(asset: Asset, fn: tuple[datetime, bool] | None) -> Finding:
    """Rule 2: the file carries no capture date, so Photos shows a file date."""

    if fn is None:
        proposed = None
        confidence = 0.9
    else:
        dt = fn[0] if fn[1] else fn[0].replace(hour=12, minute=0, second=0)
        proposed = dt
        confidence = 0.85 if fn[1] else 0.75

    if asset.is_screenshot or asset.is_scan:
        # A screenshot's or scan's own date is rarely the date of the scene.
        confidence = 0.4

    if asset.date_source == "file":
        reason = (
            "no capture date in metadata; shown date comes from the file's "
            "modification time"
        )
    else:
        reason = "no capture date in metadata; no date is recorded for this asset"

    return make_finding(
        asset,
        "date",
        "date_missing",
        proposed_date(asset, proposed),
        confidence,
        _with_filename(reason, fn, verb="says"),
    )


def _filename_mismatch(
    asset: Asset, dt: datetime, fn: tuple[datetime, bool]
) -> Finding | None:
    """Rule 3: the date written into the file name disagrees with the photo."""

    fn_dt, has_time = fn

    if has_time:
        delta = (fn_dt - dt).total_seconds()
        if abs(delta) <= FILENAME_TOLERANCE:
            return None
        whole_hours = int(round(delta / 3600))
        is_timezone_like = (
            abs(whole_hours) <= 14 and abs(delta - whole_hours * 3600) < 1e-6
        )
        confidence = 0.6 if is_timezone_like else 0.8
        evidence = (
            f"file name says {fmt_dt(fn_dt)}, photo date is {fmt_dt(dt)} "
            f"({_human_delta(delta)} apart"
            + (", a whole number of hours: possibly only the timezone)"
               if is_timezone_like else ")")
        )
        proposed = fn_dt
    else:
        days = abs((fn_dt.date() - dt.date()).days)
        if days <= 1:
            return None
        proposed = fn_dt.replace(hour=dt.hour, minute=dt.minute, second=dt.second)
        confidence = 0.6
        evidence = (
            f"file name says {fmt_dt(fn_dt)} (no time), photo date is "
            f"{fmt_dt(dt)}: the calendar dates are {days} days apart"
        )

    return make_finding(
        asset,
        "date",
        "date_mismatch",
        proposed_date(asset, proposed),
        confidence,
        evidence,
    )


def _is_timezone_shape(delta: float) -> bool:
    """Does this difference look like two opinions about the timezone?

    Zones come in multiples of 15 minutes and two zones can sit up to 26 h
    apart (+14:00 vs -12:00), so a difference that lands near one of those
    steps within that span says nothing about the moment.
    """

    limit = MAX_ZONE_GAP.total_seconds()
    steps = round(delta / QUARTER_HOUR)
    guess = max(-limit, min(limit, steps * QUARTER_HOUR))
    return abs(delta - guess) <= TIMEZONE_SHAPE_SLACK


def _embedded_mismatch(asset: Asset, dt: datetime, exif: datetime) -> Finding | None:
    """Rule 4: EXIF in the file disagrees with what Photos shows.

    Videos are left alone: for a converted AVI or MP4 the date Photos records
    is the conversion date, years after the capture. A difference shaped like
    a timezone is skipped too -- there the two sources disagree about the
    zone, not the moment.
    """

    if asset.kind == "video":
        return None
    delta = (exif - dt).total_seconds()
    if abs(delta) <= EMBEDDED_TOLERANCE or _is_timezone_shape(delta):
        return None
    return make_finding(
        asset,
        "date",
        "date_mismatch",
        proposed_date(asset, exif),
        0.5,
        f"embedded EXIF date {fmt_dt(exif)} differs from the date Photos "
        f"shows {fmt_dt(dt)} ({_human_delta(delta)} apart); Photos may have "
        "been adjusted on purpose",
    )


def _gps_mismatch(
    asset: Asset, dt: datetime, gps: datetime
) -> Finding | None:
    """Rule 5: the GPS timestamp does not agree with the local time."""

    if asset.tz_offset is not None:
        offset = timedelta(seconds=asset.tz_offset)
        implied_utc = dt - offset
        if abs((implied_utc - gps).total_seconds()) <= GPS_TOLERANCE:
            return None
        local = gps + offset
        evidence = (
            f"GPS time {fmt_dt(gps)}Z implies {fmt_dt(local)} local; "
            f"photo says {fmt_dt(dt)}"
        )
        return make_finding(
            asset,
            "date",
            "date_mismatch",
            proposed_date(asset, local),
            0.75,
            evidence,
        )

    # No offset recorded: the difference between the two dates is a guess at
    # one. Timezones come in multiples of a quarter hour within +/-14h.
    delta = (dt - gps).total_seconds()
    limit = MAX_UTC_OFFSET.total_seconds()
    steps = round(delta / QUARTER_HOUR)
    guess = max(-limit, min(limit, steps * QUARTER_HOUR))
    if abs(delta - guess) <= GPS_TOLERANCE and abs(delta) <= limit + GPS_TOLERANCE:
        return None

    offset = timedelta(seconds=guess)
    local = gps + offset
    hours, remainder = divmod(abs(int(guess)), 3600)
    sign = "-" if guess < 0 else "+"
    evidence = (
        f"GPS time {fmt_dt(gps)}Z implies {fmt_dt(local)} local at an offset "
        f"of {sign}{hours:02d}:{remainder // 60:02d}; photo says {fmt_dt(dt)}"
    )
    return make_finding(
        asset,
        "date",
        "date_mismatch",
        proposed_date(asset, local),
        0.6,
        evidence,
    )


# --------------------------------------------------------------------------
# entry point
# --------------------------------------------------------------------------


def check_dates(
    assets: list[Asset], now: datetime | None = None
) -> list[Finding]:
    """One date finding per asset, for the assets whose dates look wrong."""

    if now is None:
        now = datetime.now()

    findings: list[Finding] = []
    for asset in assets:
        fn = filename_date(asset.filename or "")
        dt = parse_dt(asset.date)

        # 1. implausible (a file's modification time is not a claim about the
        #    capture, so an odd mtime is just "no capture date" - rule 2).
        if dt is not None and asset.date_source != "file":
            finding = _implausible(asset, dt, fn, now)
            if finding:
                findings.append(finding)
                continue

        # 2. no capture date at all.
        if asset.date_source in NO_DATE_SOURCES:
            findings.append(_missing(asset, fn))
            continue

        if dt is None:
            continue

        # 3. the file name disagrees. Screenshots included: their names are
        #    written by the device that took them.
        finding = _filename_mismatch(asset, dt, fn) if fn else None
        if finding:
            findings.append(finding)
            continue

        # 4. embedded EXIF versus what Photos shows (library mode).
        exif = parse_dt(asset.exif_date)
        if exif is not None and asset.date_source == "photos":
            finding = _embedded_mismatch(asset, dt, exif)
            if finding:
                findings.append(finding)
                continue

        # 5. GPS time versus local time. Video GPS timestamps are the track's
        #    start in a format of their own, so leave videos alone.
        gps = parse_dt(asset.gps_utc)
        if gps is not None and not asset.is_screenshot and asset.kind != "video":
            finding = _gps_mismatch(asset, dt, gps)
            if finding:
                findings.append(finding)

    return findings
