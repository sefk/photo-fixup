"""Date detectors: date_missing, date_implausible, date_mismatch.

Pure functions over list[Asset]; no I/O. `detect` runs the four rules in
order and gives an asset at most one date finding: the first rule that
fires for it wins.
"""
from __future__ import annotations

import bisect
import os
import statistics
from dataclasses import replace
from datetime import date, datetime, timedelta

from photofix import filenames, model
from photofix.model import Asset, Finding

# First year each camera model shipped, matched case-insensitively as a
# substring of Asset.model (longest key first; the key must be followed by a
# space or the end of the model name so "iPhone 4" never matches "iPhone 4S").
MODEL_YEAR = {
    "iPhone": 2007,
    "iPhone 3G": 2008,
    "iPhone 3GS": 2009,
    "iPhone 4": 2010,
    "iPhone 4S": 2011,
    "iPhone 5": 2012,
    "iPhone 5s": 2013,
    "iPhone 5c": 2013,
    "iPhone 6": 2014,
    "iPhone 6s": 2015,
    "iPhone SE": 2016,
    "iPhone 7": 2016,
    "iPhone 8": 2017,
    "iPhone X": 2017,
    "iPhone XS": 2018,
    "iPhone XR": 2018,
    "iPhone 11": 2019,
    "iPhone 12": 2020,
    "iPhone 13": 2021,
    "iPhone 14": 2022,
    "iPhone 15": 2023,
    "iPhone 16": 2024,
    "iPhone 17": 2025,
    "Pixel": 2016,
    "Pixel 2": 2017,
    "Pixel 3": 2018,
    "Pixel 4": 2019,
    "Pixel 5": 2020,
    "Pixel 6": 2021,
    "Pixel 7": 2022,
    "Pixel 8": 2023,
    "Canon PowerShot S95": 2010,
    "Canon EOS 5D Mark II": 2008,
    "Canon EOS 5D Mark III": 2012,
    "NIKON D90": 2008,
    "NIKON D750": 2014,
    "ILCE-7M3": 2018,
    "DMC-LX7": 2012,
    "X100V": 2020,
}

_DEFAULT_DAYS = (date(1970, 1, 1), date(1980, 1, 1), date(2000, 1, 1), date(2001, 1, 1))


def detect(assets: list[Asset], now: datetime | None = None) -> list[Finding]:
    now = now or datetime.now()
    index = build_sequence_index(assets, now)
    out: list[Finding] = []
    flagged: set[str] = set()
    for fn in (find_implausible, find_missing, find_shifted):
        new = fn([a for a in assets if a.asset_id not in flagged], assets, now, index)
        out += new
        flagged |= {f.asset_id for f in new}
    out += find_mismatch([a for a in assets if a.asset_id not in flagged], assets, now)
    return out


# --------------------------------------------------------------------------
# implausibility
# --------------------------------------------------------------------------

def _model_ship_year(asset: Asset) -> int | None:
    """First year asset.model's model existed, or None when not recognised.

    Longest key first; a key only matches at the start of the model or after
    a space, and when the next character after it is a space or the end (so
    "iPhone 4" does not match "iPhone 4S", "iPhone X" does not match
    "iPhone XS", and "Pixel" does not match inside "1.3 Megapixel").
    """
    if not asset.model:
        return None
    low = asset.model.lower()
    for key in sorted(MODEL_YEAR, key=len, reverse=True):
        klow = key.lower()
        start = low.find(klow)
        while start != -1:
            end = start + len(klow)
            if ((start == 0 or low[start - 1] == " ")
                    and (end == len(low) or low[end] == " ")):
                return MODEL_YEAR[key]
            start = low.find(klow, start + 1)
    return None


def is_implausible_date(asset: Asset, now: datetime | None = None) -> str | None:
    """A reason string when the asset's own date cannot be right, else None.

    Only considered when date_source != "file" (a file date is already known
    to be no capture date).
    """
    now = now or datetime.now()
    if asset.date_source == "file" or asset.date is None:
        return None
    d = asset.date

    if d > now + timedelta(days=1):
        return "in the future"

    epoch_default = d.date() in (date(1970, 1, 1), date(1980, 1, 1))
    if d.year < 1990 and (asset.make or asset.model or epoch_default):
        return "before 1990, earlier than digital cameras"

    if d.date() in _DEFAULT_DAYS:
        return "a camera/firmware default date"

    if d.month == 1 and d.day == 1 and d.hour == 0 and d.minute == 0 and d.year <= 2010:
        return "a clock-reset default"

    ship = _model_ship_year(asset)
    if ship is not None and d.year < ship:
        return f"before the {asset.model} existed ({ship})"

    return None


# --------------------------------------------------------------------------
# sequence-number inference
# --------------------------------------------------------------------------

def build_sequence_index(
    all_assets: list[Asset], now: datetime | None = None
) -> dict[tuple[str, str, str], list[tuple[int, Asset]]]:
    """(directory, sequence prefix, device) -> [(sequence number, asset)],
    sorted by number, for the assets that can serve as a sequence neighbour:
    a real date (date_source != "file") and not implausible.

    Built once per detect() call; lookups are then a bisect.
    """
    index: dict[tuple[str, str, str], list[tuple[int, Asset]]] = {}
    for a in all_assets:
        if a.date_source == "file" or a.date is None:
            continue
        if is_implausible_date(a, now) is not None:
            continue
        seq = filenames.sequence_number(a.filename)
        if seq is None:
            continue
        key = (os.path.dirname(a.asset_id), seq[0], a.device)
        index.setdefault(key, []).append((seq[1], a))
    for entries in index.values():
        entries.sort(key=lambda pair: pair[0])
    return index


def _sequence_neighbours(
    asset: Asset, all_assets: list[Asset] | None = None,
    index: dict | None = None,
) -> tuple[tuple[int, Asset] | None, tuple[int, Asset] | None] | None:
    """(nearest lower, nearest higher) sequence neighbour, or None.

    Neighbours share the asset's directory, sequence prefix and device, have
    a real date (date_source != "file") and are not implausible.
    """
    seq = filenames.sequence_number(asset.filename)
    if seq is None:
        return None
    prefix, num = seq
    if index is None:
        index = build_sequence_index(all_assets or [])
    entries = index.get((os.path.dirname(asset.asset_id), prefix, asset.device))
    if not entries:
        return None
    # entries is sorted by sequence number, so one bisect finds both neighbours
    at = bisect.bisect_right(entries, num, key=lambda pair: pair[0])
    lo = entries[at - 1] if at > 0 else None
    hi = entries[at] if at < len(entries) else None
    return lo, hi


def infer_from_sequence(
    asset: Asset, all_assets: list[Asset] | None = None, index: dict | None = None
) -> datetime | None:
    """Linear interpolation by sequence number between the two nearest
    sequence neighbours, when both exist within 20 of the asset's number and
    their dates are less than a day apart."""
    found = _sequence_neighbours(asset, all_assets, index)
    if found is None:
        return None
    lo, hi = found
    if lo is None or hi is None:
        return None
    seq = filenames.sequence_number(asset.filename)
    assert seq is not None
    num = seq[1]
    if num - lo[0] > 20 or hi[0] - num > 20:
        return None
    lo_dt, hi_dt = lo[1].date, hi[1].date
    if abs((hi_dt - lo_dt).total_seconds()) >= 86400:
        return None
    t = (num - lo[0]) / (hi[0] - lo[0])
    interp = lo_dt + timedelta(seconds=round((hi_dt - lo_dt).total_seconds() * t))
    return interp.replace(microsecond=0)


# --------------------------------------------------------------------------
# finding builders
# --------------------------------------------------------------------------

def _finding(
    asset: Asset,
    issue: str,
    proposed_dt: datetime | None,
    confidence: float,
    evidence: str,
    group: str | None = None,
) -> Finding:
    proposed = {"date": model.iso(proposed_dt, asset.tz_offset)} if proposed_dt is not None else None
    return Finding(
        asset_id=asset.asset_id,
        path=asset.path,
        category="date",
        issue=issue,
        current=model.current_of(asset),
        proposed=proposed,
        confidence=confidence,
        evidence=evidence,
        group=group,
    )


# --------------------------------------------------------------------------
# date_implausible
# --------------------------------------------------------------------------

_HIGH_CONFIDENCE_REASONS = ("in the future", "a camera/firmware default date", "a clock-reset default")


def find_implausible(
    candidates: list[Asset], all_assets: list[Asset], now: datetime,
    index: dict | None = None,
) -> list[Finding]:
    out = []
    for a in candidates:
        if a.is_scan:
            continue
        reason = is_implausible_date(a, now)
        if reason is None:
            continue

        proposed: datetime | None = None
        fd = filenames.date_from_filename(a.filename)
        if fd is not None:
            fn_dt, has_time = fd
            if not has_time:
                fn_dt = fn_dt.replace(hour=12)
            if is_implausible_date(replace(a, date=fn_dt), now) is None:
                proposed = fn_dt
        if proposed is None:
            proposed = infer_from_sequence(a, all_assets, index)

        confidence = 0.9 if reason in _HIGH_CONFIDENCE_REASONS else 0.85
        evidence = f"date {model.iso(a.date, a.tz_offset)} is {reason}"
        if proposed is not None:
            evidence += f"; the file suggests {model.iso(proposed, a.tz_offset)} instead"
        out.append(_finding(a, "date_implausible", proposed, confidence,
                            evidence, group=f"implausible-{a.device}"))
    return out


# --------------------------------------------------------------------------
# date_missing
# --------------------------------------------------------------------------

def find_missing(
    candidates: list[Asset], all_assets: list[Asset], now: datetime,
    index: dict | None = None,
) -> list[Finding]:
    out = []
    for a in candidates:
        if a.is_scan or a.date_source != "file":
            continue

        proposed: datetime | None = None
        confidence = 0.0
        fd = filenames.date_from_filename(a.filename)

        if fd is not None:
            fn_dt, has_time = fd
            if has_time:
                proposed, confidence = fn_dt, 0.85
                evidence = (f"file name {a.filename} says "
                            f"{model.iso(fn_dt, a.tz_offset)}; no capture date in metadata")
            else:
                proposed, confidence = fn_dt.replace(hour=12), 0.7
                evidence = (f"file name {a.filename} says only a date, "
                            f"{fn_dt.date().isoformat()}; no capture date in metadata")
        else:
            found = _sequence_neighbours(a, all_assets, index)
            lo = hi = None
            if found is not None:
                lo, hi = found
            if lo is not None and hi is not None:
                num = filenames.sequence_number(a.filename)[1]
                if num - lo[0] <= 20 and hi[0] - num <= 20:
                    lo_dt, hi_dt = lo[1].date, hi[1].date
                    if abs((hi_dt - lo_dt).total_seconds()) < 86400:
                        t = (num - lo[0]) / (hi[0] - lo[0])
                        proposed = (lo_dt + timedelta(seconds=round(
                            (hi_dt - lo_dt).total_seconds() * t))).replace(microsecond=0)
                        confidence = 0.7
                        evidence = (f"no capture date in metadata; sequence neighbours "
                                    f"{lo[1].filename} ({model.iso(lo_dt, a.tz_offset)}) and "
                                    f"{hi[1].filename} ({model.iso(hi_dt, a.tz_offset)}) suggest "
                                    f"{model.iso(proposed, a.tz_offset)}")
        if proposed is None and confidence == 0.0:
            shown = model.iso(a.date, a.tz_offset)
            evidence = f"no capture date in metadata; shown date {shown} is the file modification time"
            confidence = 0.6
        out.append(_finding(a, "date_missing", proposed, confidence, evidence))
    return out


# --------------------------------------------------------------------------
# date_shifted
# --------------------------------------------------------------------------

def _gps_clock_error(a: Asset) -> timedelta | None:
    """How far asset's own clock is from its GPS time, or None when unknowable.

    The same judgement `find_mismatch` rule 3 makes:
      * offset known: (date - offset) - gps_utc;
      * offset unknown, longitude known: the part of (date - gps_utc) that is
        not the longitude's UTC offset (zero when the two agree);
      * both unknown: (date - gps_utc) snapped to the nearest 15-minute
        multiple, i.e. the sub-quarter-hour part of the difference, when the
        difference is under 14 h.
    """
    if a.gps_utc is None or a.gps_utc.year < 2000 or a.date is None:
        return None
    delta_s = (a.date - a.gps_utc).total_seconds()
    if a.tz_offset is not None:
        return timedelta(seconds=delta_s - a.tz_offset)
    consistent = (abs(delta_s - round(delta_s / 900) * 900) <= 120
                  and abs(delta_s) <= 14 * 3600
                  and (a.lon is None or abs(delta_s / 3600 - a.lon / 15) <= 2))
    if consistent:
        return timedelta(0)
    if a.lon is not None:
        return timedelta(seconds=delta_s - round(a.lon / 15) * 3600)
    if abs(delta_s) > 14 * 3600:
        return None
    return timedelta(seconds=delta_s - round(delta_s / 900) * 900)


def _tz_label_only(a: Asset, err: timedelta | None) -> bool:
    """True when `a` is a library (Photos) asset whose shown date only carries
    a wrong time-zone label, so the shown wall time is not wrong.

    True when date_source == "photos", the embedded EXIF date is set and
    within 120 s of the shown date, and the GPS clock error is a whole
    number of hours (within 2 min) up to 14 h -- a time-zone interpretation --
    or a non-zero whole number of days (within 2 min): the GPS date-stamp bug.
    """
    if err is None or a.date_source != "photos" or a.date is None:
        return False
    # In a real library, phone GPS stamps are often stale fixes (odd offsets
    # like 3h 48m) while the phone's own clock is network time: trust it.
    if _is_phone_make(a.make):
        return True
    if a.exif_date is None:
        return False
    if abs((a.exif_date - a.date).total_seconds()) > 120:
        return False
    err_s = err.total_seconds()
    hours = round(err_s / 3600)
    if abs(hours) <= 14 and abs(err_s - hours * 3600) <= 120:
        return True
    days = round(err_s / 86400)
    if days != 0 and abs(err_s - days * 86400) <= 120:
        return True
    return False


def _offset_text(delta: timedelta) -> str:
    """A timedelta as 'Xh YYm' (absolute value)."""
    total = abs(round(delta.total_seconds() / 60))
    return f"{total // 60}h {total % 60:02d}m"


def _gps_run_findings(device: str, run: list[tuple[datetime, Asset]]) -> list[Finding]:
    """One date_shifted finding per asset of a run of 3 or more, or []."""
    if len(run) < 3:
        return []
    errs = sorted(_gps_clock_error(a).total_seconds() for _, a in run)
    median_err = timedelta(seconds=statistics.median(errs))
    first_dt = run[0][0]
    group = f"shift-gps-{device}-{first_dt:%Y%m%d}"
    evidence = (f"{len(run)} photos from {device} have clocks "
                f"{_offset_text(median_err)} "
                f"{'ahead' if median_err > timedelta(0) else 'behind'} of their GPS time")
    return [_finding(a, "date_shifted", a.date - median_err, 0.85, evidence, group=group)
            for _, a in run]


def _shift_gps_runs(
    candidates: list[Asset], all_assets: list[Asset], now: datetime
) -> list[Finding]:
    """Signal A: runs of 3+ photos of one device whose clocks disagree with
    their GPS time by the same amount. Shorter runs are left to find_mismatch.
    """
    by_device: dict[str, list[tuple[datetime, Asset, float]]] = {}
    for a in candidates:
        if a.is_scan or a.date_source == "file" or a.date is None:
            continue
        err = _gps_clock_error(a)
        if err is None or abs(err.total_seconds()) <= 600:
            continue
        if _tz_label_only(a, err):
            continue
        by_device.setdefault(a.device, []).append((a.date, a, err.total_seconds()))

    out: list[Finding] = []
    for device in sorted(by_device):
        items = sorted(by_device[device], key=lambda item: item[0])
        run: list[tuple[datetime, Asset]] = []
        errs: list[float] = []
        for dt, a, err_s in items:
            if run and abs(err_s - statistics.median(errs)) > 120:
                out += _gps_run_findings(device, run)
                run, errs = [], []
            run.append((dt, a))
            bisect.insort(errs, err_s)
        out += _gps_run_findings(device, run)
    return out


PHONE_MAKES = frozenset(("apple", "google", "samsung", "huawei", "xiaomi", "oneplus"))

# Shifts tried by signal B: whole hours within +-14 h (time-zone sized
# errors). Larger shifts and whole days made a camera run on the next day
# "match" a phone run the day before.
_SHIFTS_TO_TRY = tuple(h * 3600 for h in range(-14, 15) if h != 0)


def _is_phone_make(make: str | None) -> bool:
    """True for makes whose phones keep network time."""
    return bool(make) and make.strip().lower() in PHONE_MAKES


def _is_trusted(a: Asset) -> bool:
    """An asset whose own clock can be believed: its GPS time agrees with it,
    or it is a phone (phones keep network time)."""
    if _is_phone_make(a.make):
        return True
    err = _gps_clock_error(a)
    return err is not None and abs(err.total_seconds()) <= 600


def _shift_text(seconds: int) -> str:
    """A shift as 'Xh YYm' or as whole days."""
    if seconds % 86400 == 0:
        days = abs(seconds) // 86400
        return "1 day" if days == 1 else f"{days} days"
    return _offset_text(timedelta(seconds=seconds))


def _hours_text(seconds: int) -> str:
    """A shift as loosely as possible: '9h' or '1 day'."""
    if seconds % 86400 == 0:
        days = abs(seconds) // 86400
        return "1 day" if days == 1 else f"{days} days"
    return f"{abs(seconds) // 3600}h"


def _date_runs(assets: list[Asset]) -> list[list[tuple[datetime, Asset]]]:
    """(date, asset) pairs sorted by date, split into runs at gaps over 24 h."""
    items = sorted(((a.date, a) for a in assets), key=lambda pair: pair[0])
    runs: list[list[tuple[datetime, Asset]]] = []
    for item in items:
        if not runs or (item[0] - runs[-1][-1][0]) > timedelta(hours=24):
            runs.append([])
        runs[-1].append(item)
    return runs


def _count_interleaved(shifted: list[datetime], others) -> tuple[int, str, int, int]:
    """(matched run assets, best trusted device, how many of them it matched,
    distinct partner photos of that device).

    A run asset counts when its shifted time is within 20 minutes of some
    trusted time of another device; one bisect per asset per device. The
    distinct partner count is the number of distinct indexes into the best
    device's `times` list that were the nearest match within 20 minutes of
    some shifted run time: a dense burst next to a few phone photos must not
    read as many partners.
    """
    total = 0
    per_device: dict[str, int] = {}
    partners: dict[str, set[int]] = {}
    for value in shifted:
        hit = False
        for device, times in others:
            at = bisect.bisect_left(times, value)
            close = False
            if at < len(times) and abs((times[at] - value).total_seconds()) <= 1200:
                close = True
            elif at > 0 and abs((times[at - 1] - value).total_seconds()) <= 1200:
                close = True
            if close:
                hit = True
                per_device[device] = per_device.get(device, 0) + 1
                # index of the nearest trusted time, for the distinct count
                # (close guarantees at least one neighbour is within tolerance,
                # and the nearer of the two is then within tolerance too)
                if at > 0 and (
                        at >= len(times)
                        or abs((times[at - 1] - value).total_seconds())
                        < abs((times[at] - value).total_seconds())):
                    nearest = at - 1
                else:
                    nearest = at
                partners.setdefault(device, set()).add(nearest)
        total += hit  # each run asset counts once, however many devices match
    if per_device:
        best_device = min(per_device, key=lambda d: (-per_device[d], d))
        return total, best_device, per_device[best_device], len(partners[best_device])
    return 0, "", 0, 0


def _interleave_run(
    run: list[tuple[datetime, Asset]], others
) -> tuple[int, list[Finding]] | None:
    """(shift in seconds, one date_shifted finding per asset) for a run that
    interleaves with a trusted device's photos, or None when the run does not
    prove a shift."""
    times = [dt for dt, _ in run]
    scores = [(s, _count_interleaved([t + timedelta(seconds=s) for t in times], others)[0])
              for s in _SHIFTS_TO_TRY]
    # most matches first; ties go to the smallest shift
    scores.sort(key=lambda pair: (-pair[1], abs(pair[0])))
    best_s, best_n = scores[0]
    # A run spanning over an hour partly matches at S*+-1h too, so judge
    # uniqueness only against shifts at least 2 h away from the best one.
    second_n = max((n for s, n in scores[1:] if abs(s - best_s) >= 7200), default=0)
    unshifted = _count_interleaved(times, others)[0]
    # Contrast: a real clock error stands out against the other tried shifts,
    # where a dense phone timeline matches many of them at home. m(S*) must be
    # at least 3 times the mean of m(S) for the other shifts (0.5 floor).
    mean_other = max(0.5, sum(n for _, n in scores[1:]) / len(scores[1:]))
    _, device, _, distinct_partners = _count_interleaved(
        [t + timedelta(seconds=best_s) for t in times], others)
    # Interleaving needs many distinct partner photos: a dense camera burst
    # next to a handful of phone photos is not proof of a clock error.
    if not (best_n >= max(5, 0.6 * len(run))
            and distinct_partners >= max(5, 0.2 * len(run))
            and unshifted <= 0.2 * len(run)
            and second_n < 0.6 * best_n and best_n >= 3 * mean_other):
        return None
    text = _shift_text(best_s)
    direction = "behind" if best_s > 0 else "ahead"
    evidence = (f"{len(run)} photos from {run[0][1].device} are {text} {direction}: "
                f"shifted {_hours_text(best_s)} they interleave with {distinct_partners} photos from "
                f"{device} (trusted clock)")
    group = f"shift-interleave-{run[0][1].device}-{run[0][0]:%Y%m%d}"
    findings = [_finding(a, "date_shifted", dt + timedelta(seconds=best_s), 0.7, evidence,
                         group=group)
                for dt, a in run]
    return best_s, findings


def _shift_interleave(
    candidates: list[Asset], all_assets: list[Asset], now: datetime
) -> list[Finding]:
    """Signal B: runs of 5+ photos of one non-phone device, none of them
    trusted, that interleave with another device's trusted photos once shifted
    by a constant."""
    trusted: dict[str, list[datetime]] = {}
    for a in all_assets:
        if a.is_scan or a.date_source == "file" or a.date is None:
            continue
        if _is_trusted(a):
            trusted.setdefault(a.device, []).append(a.date)
    for times in trusted.values():
        times.sort()

    by_device: dict[str, list[Asset]] = {}
    for a in candidates:
        if a.is_scan or a.date_source == "file" or a.date is None:
            continue
        by_device.setdefault(a.device, []).append(a)

    out: list[Finding] = []
    for device in sorted(by_device):
        assets = by_device[device]
        if any(_is_phone_make(a.make) for a in assets):
            continue
        others = [(d, times) for d, times in trusted.items() if d != device]
        if not others:
            continue
        if device == "unknown":
            continue  # no make/model lumps different cameras together
        cand: list[tuple[datetime, int, list[Finding]]] = []
        for run in _date_runs(assets):
            if len(run) < 5 or any(_is_trusted(a) for _, a in run):
                continue
            found = _interleave_run(run, others)
            if found is not None:
                cand.append((run[0][0], found[0], found[1]))
        # A real clock error is one per device: drop a candidate run when
        # another candidate run of the same device within 90 days (first date
        # to first date) has a different shift. Runs that agree, or have no
        # other candidates within 90 days, are kept.
        for first_dt, s, findings in cand:
            if any(abs((other_dt - first_dt).total_seconds()) <= 90 * 86400
                   and other_s != s for other_dt, other_s, _ in cand):
                continue
            out += findings
    return out


def _seq_block_findings(
    device: str, prefix: str, items: list[tuple[int, Asset]]
) -> list[Finding]:
    """Signal C on one (directory, device, sequence prefix) group, already
    sorted by sequence number: a small minority block (at most 50 assets) whose
    two bounding gaps are large, opposite in sign and cancel out, and whose
    outer neighbours are continuous, so the block alone is shifted.
    """
    n = len(items)
    if n < 4:
        return []
    gaps = [(items[t + 1][1].date - items[t][1].date).total_seconds()
            for t in range(n - 1)]

    out: list[Finding] = []
    i = 0
    while i < n - 1:
        if abs(gaps[i]) < 3600:
            i += 1
            continue
        k = None
        for t in range(i + 1, n - 1):
            # the numbers from i to t+1 must be consecutive (gaps of 1..5);
            # stopping at the first break keeps this linear on big libraries
            if not 0 < items[t + 1][0] - items[t][0] <= 5 or not 0 < items[i + 1][0] - items[i][0] <= 5:
                break
            if t < i + 2:
                continue
            # opposite sign, at least 1 h each, and the two gaps cancel
            if gaps[t] * gaps[i] >= 0 or abs(gaps[t]) < 3600:
                continue
            if abs(gaps[i] + gaps[t]) > max(600, 0.05 * abs(gaps[i])):
                continue
            size = t - i  # items i+1 .. t
            if size < 2 or size >= n - size:  # the minority is the wrong one
                continue
            k = t
            break
        if k is None:
            i += 1
            continue

        est_s = (gaps[i] - gaps[k]) / 2
        whole_s = round(est_s / 3600) * 3600
        if abs(est_s - whole_s) <= 300:
            est_s = whole_s
        # coincidence guards: at most 50 assets in the block, and the photos
        # just outside it are continuous (0 <= outer gap <= min(24 h, |est|/2))
        if k - i > 50:
            i += 1
            continue
        outer_s = (items[k + 1][1].date - items[i][1].date).total_seconds()
        if not 0 <= outer_s <= min(24 * 3600, abs(est_s) / 2):
            i += 1
            continue
        est = timedelta(seconds=est_s)
        block = items[i + 1:k + 1]
        group = f"shift-seq-{device}-{prefix}{items[i + 1][0]}"
        word = "back" if est_s < 0 else "forward"
        second = "forward again" if word == "back" else "back again"
        evidence = (f"{block[0][1].filename}..{block[-1][1].filename} jump "
                    f"{_offset_text(est)} {word} from {items[i][1].filename} "
                    f"and {second} at {items[k + 1][1].filename}")
        out += [_finding(a, "date_shifted", a.date - est, 0.7, evidence, group=group)
                for _, a in block]
        i = k + 1
    return out


def _shift_sequence(
    candidates: list[Asset], all_assets: list[Asset], now: datetime,
    index: dict | None = None,
) -> list[Finding]:
    """Signal C: sequence-number blocks (see `_seq_block_findings`)."""
    if index is None:
        index = build_sequence_index(all_assets, now)
    considered = {a.asset_id for a in candidates
                  if not a.is_scan and a.date_source != "file" and a.date is not None
                  and a.device != "unknown" and not _is_phone_make(a.make)}
    if not considered:
        return []

    groups: dict[tuple[str, str, str], list[tuple[int, Asset]]] = {}
    for key, entries in index.items():
        kept = [e for e in entries if e[1].asset_id in considered]
        if len(kept) > 1:
            groups[key] = kept

    out: list[Finding] = []
    for key in sorted(groups):
        items = groups[key]
        items.sort(key=lambda pair: pair[0])
        out += _seq_block_findings(items[0][1].device, key[1], items)
    return out


def find_shifted(
    candidates: list[Asset], all_assets: list[Asset], now: datetime,
    index: dict | None = None,
) -> list[Finding]:
    """Runs of photos from one device with a clock off by a constant.

    Three independent signals, in order: A (GPS clock runs), B (interleaving
    with a device whose clock is trusted) and C (sequence-number blocks).
    An asset found by one is not considered by the next.
    """
    if index is None:
        index = build_sequence_index(all_assets, now)
    out = _shift_gps_runs(candidates, all_assets, now)
    if out:
        found = {f.asset_id for f in out}
        candidates = [a for a in candidates if a.asset_id not in found]
    out += _shift_interleave(candidates, all_assets, now)
    found = {f.asset_id for f in out}
    remaining = [a for a in candidates if a.asset_id not in found]
    out += _shift_sequence(remaining, all_assets, now, index)
    return out


# --------------------------------------------------------------------------
# date_mismatch
# --------------------------------------------------------------------------

def _gps_mismatch(a: Asset) -> Finding | None:
    """Rule 3: GPS timestamp versus local/shown date."""
    if a.gps_utc is None or a.gps_utc.year < 2000:
        return None
    if a.date_source not in ("exif", "quicktime", "photos"):
        return None
    if a.date is None:
        return None
    if _tz_label_only(a, _gps_clock_error(a)):
        return None

    if a.tz_offset is not None:
        err = (a.date - timedelta(seconds=a.tz_offset)) - a.gps_utc
        err_s = err.total_seconds()
        if abs(err_s) > 600:
            evidence = (f"GPS time {model.iso(a.gps_utc, None)} UTC is "
                        f"{abs(err_s) / 3600:.2f} h from the shown date")
            return _finding(a, "date_mismatch", a.gps_utc + timedelta(seconds=a.tz_offset),
                            0.7, evidence)
        return None

    delta = a.date - a.gps_utc
    delta_s = delta.total_seconds()
    tz = round(a.lon / 15) if a.lon is not None else None
    consistent = (
        abs(delta_s - round(delta_s / 900) * 900) <= 120
        and abs(delta_s) <= 14 * 3600
        and (a.lon is None or abs(delta_s / 3600 - a.lon / 15) <= 2)
    )
    if consistent:
        return None
    if tz is not None:
        evidence = (f"GPS time {model.iso(a.gps_utc, None)} UTC with longitude {a.lon} "
                    f"implies a {tz:+d} h offset, not the shown date's")
        return _finding(a, "date_mismatch", a.gps_utc + timedelta(hours=tz), 0.6, evidence)
    nearest_s = round(delta_s / 900) * 900
    proposed = a.gps_utc + timedelta(seconds=nearest_s) if abs(nearest_s) <= 14 * 3600 else None
    evidence = (f"GPS time {model.iso(a.gps_utc, None)} UTC is "
                f"{delta_s / 3600:.2f} h from the shown date and there is no GPS or "
                f"longitude to say which clock is right")
    return _finding(a, "date_mismatch", proposed, 0.55, evidence)


def find_mismatch(candidates: list[Asset], all_assets: list[Asset], now: datetime) -> list[Finding]:
    out = []
    for a in candidates:
        if a.is_scan or a.date_source == "file" or a.date is None:
            continue
        finding = None

        fd = filenames.date_from_filename(a.filename)
        if fd is not None:
            fn_dt, has_time = fd
            if has_time:
                # Rule 1: file-name time disagrees with the shown date.
                diff_s = abs((fn_dt - a.date).total_seconds())
                if diff_s > 120:
                    evidence = (f"file name {a.filename} says {model.iso(fn_dt, a.tz_offset)} "
                                f"but the shown date is {model.iso(a.date, a.tz_offset)}")
                    hours = round(diff_s / 3600)
                    if 0 < hours <= 14 and abs(diff_s - hours * 3600) <= 60:
                        evidence += "; the difference is a whole number of hours, " \
                                    "possibly a time-zone error"
                    finding = _finding(a, "date_mismatch", fn_dt, 0.8, evidence)
            else:
                # Rule 2: file-name date only disagrees by more than 2 days.
                day_diff = abs((fn_dt.date() - a.date.date()).days)
                if day_diff > 2:
                    proposed = fn_dt.replace(
                        hour=a.date.hour, minute=a.date.minute, second=a.date.second)
                    evidence = (f"file name {a.filename} says {fn_dt.date().isoformat()} "
                                f"but the shown date is {model.iso(a.date, a.tz_offset)} "
                                f"({day_diff} days apart)")
                    finding = _finding(a, "date_mismatch", proposed, 0.6, evidence)

        if finding is None:
            finding = _gps_mismatch(a)

        if finding is None and a.exif_date is not None and a.date_source != "exif":
            # Rule 4: embedded EXIF date differs from the shown date.
            # Videos are skipped: their EXIF-timestamp string is often the
            # import date, not the capture date.
            if a.kind != "video":
                diff_s = abs((a.exif_date - a.date).total_seconds())
                # A difference within 60 s of a whole number of hours up to
                # 14 h is a time-zone interpretation, not a wrong date,
                # whether or not the offset is known.
                hours = round(diff_s / 3600)
                tz_artifact = abs(hours) <= 14 and abs(diff_s - hours * 3600) <= 60
                if diff_s > 120 and not tz_artifact:
                    evidence = (f"embedded EXIF date {model.iso(a.exif_date, a.tz_offset)} "
                                f"differs from the shown date "
                                f"{model.iso(a.date, a.tz_offset)}")
                    finding = _finding(a, "date_mismatch", a.exif_date, 0.5, evidence)

        if finding is not None:
            out.append(finding)
    return out