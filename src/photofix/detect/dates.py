"""Date detectors: date_missing, date_implausible, date_mismatch.

`detect(assets, now)` gives each asset at most one finding. Precedence:
implausible > mismatch > missing. Date_shifted is a separate detector.
"""
from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from photofix.cameras import release_year
from photofix.filename_dates import parse
from photofix.model import Asset, Finding, current_of, iso

DAY = timedelta(days=1)
HARD_DEFAULTS = [datetime(1970, 1, 1), datetime(1980, 1, 1)]
SOFT_DEFAULTS = [datetime(y, 1, 1) for y in (2000, 2001, 2002, 2004, 2005, 2010)]
_SEQ = re.compile(r"^(.*?)(\d+)$")
SEQ_REACH = 20


def _fmt(d: datetime) -> str:
    return d.strftime("%Y-%m-%d %H:%M:%S")


def _utc_naive(g: datetime) -> datetime:
    if g.tzinfo is None:
        return g
    return g.astimezone(timezone.utc).replace(tzinfo=None)


def _default_stamp(d: datetime, tz: int | None = None) -> datetime | None:
    """The firmware default this date sits on (before the neighbour check).

    With a known UTC offset the UTC time is checked too: a camera that reset to
    2001-01-01 00:37 UTC shows 2000-12-31 17:37 in a -07:00 zone.
    """
    hit = _default_local(d)
    if hit is None and tz is not None:
        hit = _default_local(d - timedelta(seconds=tz))
    return hit


def _default_local(d: datetime) -> datetime | None:
    for D in HARD_DEFAULTS:
        if abs(d - D) <= DAY:
            return D
    for D in SOFT_DEFAULTS:
        if abs(d - D) <= DAY:
            if D.year == 2010 and not (d.date() == D.date() and d.hour == 0 and d.minute < 10):
                continue
            return D
    return None


def _pre_release(a: Asset, d: datetime, skip: frozenset = frozenset()) -> int | None:
    if a.camera in skip:
        return None
    ry = release_year(a.make, a.model)
    if ry is not None and d < datetime(ry - 1, 1, 1):
        return ry
    return None


def _wrong_release_cameras(assets: list[Asset], now: datetime) -> frozenset:
    """Cameras whose table release year the data contradicts.

    When more than 5 % (and over 10) of a camera's metadata-dated photos would
    be "before release", the name is ambiguous (another product sold under it),
    so the pre-release rule is skipped for that camera.
    """
    total: dict[str, int] = {}
    early: dict[str, int] = {}
    for a in assets:
        d = a.date
        if d is None or not a.date_from_metadata or d.year < 1990 or d > now + DAY:
            continue
        if _default_stamp(d, a.tz_offset) is not None:
            continue
        total[a.camera] = total.get(a.camera, 0) + 1
        if _pre_release(a, d) is not None:
            early[a.camera] = early.get(a.camera, 0) + 1
    return frozenset(c for c, n in early.items() if n > 10 and n > 0.05 * total[c])


def _basic_ok(a: Asset, now: datetime, skip: frozenset = frozenset()) -> bool:
    """Metadata date that no rule here would call implausible."""
    d = a.date
    if d is None or not a.date_from_metadata:
        return False
    return (d.year >= 1990 and d <= now + DAY and _default_stamp(d, a.tz_offset) is None
            and _pre_release(a, d, skip) is None)


def _seq_of(filename: str) -> tuple[str, int] | None:
    stem = filename.rsplit(".", 1)[0] if "." in filename else filename
    m = _SEQ.match(stem)
    return (m.group(1), int(m.group(2))) if m else None


@dataclass
class _Imp:
    kind: str                 # early | default | future | prerelease
    text: str
    default: datetime | None = None


def _years_away(a: Asset, D: datetime, cam_dates: list[datetime]) -> bool:
    """True when no other photo from this camera sits within a year of a's date."""
    d = a.date
    lo = bisect_left(cam_dates, d - timedelta(days=365))
    hi = bisect_right(cam_dates, d + timedelta(days=365))
    return all(abs(x - D) <= DAY for x in cam_dates[lo:hi])


def _implausible(a: Asset, now: datetime, cam_dates: dict[str, list[datetime]],
                 skip: frozenset) -> _Imp | None:
    d = a.date
    if d is None:
        return None
    if d > now + DAY:
        return _Imp("future", f"date {_fmt(d)} is in the future (after today, {now:%Y-%m-%d})")
    if a.is_scan:
        return None
    default = _default_stamp(d, a.tz_offset)
    utc_note = ""
    if default is not None and _default_local(d) is None:
        utc_note = f" (as UTC {_fmt(d - timedelta(seconds=a.tz_offset))})"
    if d.year < 1990:
        extra = f", within a day of the default {default:%Y-%m-%d}" if default else ""
        return _Imp("early", f"date {_fmt(d)} is before 1990{extra}", default)
    if default is not None and _years_away(a, default, cam_dates.get(a.camera, [])):
        return _Imp("default", f"date {_fmt(d)}{utc_note} is within a day of the firmware default "
                    f"{default:%Y-%m-%d} and no other {a.camera} photo is within a year of it",
                    default)
    ry = _pre_release(a, d, skip)
    if ry is not None:
        return _Imp("prerelease", f"date {_fmt(d)} is before the {a.camera} existed (released {ry})")
    return None


def _usable_fd(a: Asset, fd, now: datetime, skip: frozenset = frozenset()):
    """Filename date, if it is itself believable for this camera."""
    if fd is None:
        return None
    dt, _ = fd
    if dt > now + DAY or _pre_release(a, dt, skip) is not None:
        return None
    return fd


def _fd_value(fd) -> tuple[datetime, float]:
    dt, prec = fd
    if prec == "second":
        return dt, 0.85
    return dt.replace(hour=12), 0.6


def _build_seq_index(assets: list[Asset], now: datetime, skip: frozenset):
    idx: dict[tuple[str, str], list[tuple[int, Asset]]] = {}
    for a in assets:
        if not _basic_ok(a, now, skip):
            continue
        s = _seq_of(a.filename)
        if s:
            idx.setdefault((a.camera, s[0]), []).append((s[1], a))
    for v in idx.values():
        v.sort(key=lambda t: t[0])
    return {k: ([t[0] for t in v], [t[1] for t in v]) for k, v in idx.items()}


def _interpolate(a: Asset, seq_index) -> tuple[datetime, int | None, str] | None:
    s = _seq_of(a.filename)
    if not s:
        return None
    entry = seq_index.get((a.camera, s[0]))
    if not entry:
        return None
    seqs, members = entry
    i = bisect_left(seqs, s[1]) - 1
    j = bisect_right(seqs, s[1])
    if i < 0 or j >= len(seqs):
        return None
    lo, hi = members[i], members[j]
    if s[1] - seqs[i] > SEQ_REACH or seqs[j] - s[1] > SEQ_REACH:
        return None
    if abs(hi.date - lo.date) >= timedelta(days=2):
        return None
    frac = (s[1] - seqs[i]) / (seqs[j] - seqs[i])
    when = (lo.date + (hi.date - lo.date) * frac).replace(microsecond=0)
    tz = lo.tz_offset if lo.tz_offset == hi.tz_offset else None
    ev = (f"{a.filename} (number {s[1]}) sits between {lo.filename} ({_fmt(lo.date)}) and "
          f"{hi.filename} ({_fmt(hi.date)}) from the same camera; interpolated by file number")
    return when, tz, ev


def _implausible_finding(a, imp, fd, group, seq_index, now, skip) -> Finding:
    fd = _usable_fd(a, fd, now, skip)
    if fd:
        when, conf = _fd_value(fd)
        proposed = {"date": iso(when, a.tz_offset)}
        evidence = (f"{imp.text}; the file name {a.filename} says {_fmt(fd[0])}"
                    f"{'' if fd[1] == 'second' else ' (date only, time set to 12:00)'}")
    else:
        interp = _interpolate(a, seq_index)
        if interp:
            when, tz, ev = interp
            proposed = {"date": iso(when, tz if tz is not None else a.tz_offset)}
            conf, evidence = 0.6, f"{imp.text}; {ev}"
        else:
            proposed, conf = None, 0.9
            evidence = f"{imp.text}; no file name date or numbered neighbours to correct it"
    return Finding(a.asset_id, a.path, "date_implausible", current_of(a), proposed, conf,
                   evidence, group)


def _mismatch(a: Asset, fd) -> list[tuple[float, dict | None, str]]:
    """Candidate mismatch findings as (confidence, proposed, evidence)."""
    out: list[tuple[float, dict | None, str]] = []
    d = a.date
    shot = a.is_screenshot
    # (a) file name date versus date
    if fd and (a.date_from_metadata or shot):
        fdt, prec = fd
        if prec == "second":
            secs = int((d - fdt).total_seconds())
            limit = 2 * 86400 if shot else 120
            hours = round(secs / 3600)
            tz_only = (not shot) and hours != 0 and abs(hours) <= 14 and abs(secs - hours * 3600) <= 120
            if abs(secs) > limit and not tz_only:
                out.append((0.8, {"date": iso(fdt, a.tz_offset)},
                            f"file name {a.filename} says {_fmt(fdt)} but the date is {_fmt(d)} "
                            f"({_human(secs)} apart)"))
        else:
            days = abs((d.date() - fdt.date()).days)
            if days > (2 if shot else 1):
                new = datetime.combine(fdt.date(), d.time())
                out.append((0.6, {"date": iso(new, a.tz_offset)},
                            f"file name {a.filename} says {fdt:%Y-%m-%d} but the date is "
                            f"{_fmt(d)} ({days} days apart)"))
    if shot:
        return out
    # (b) GPS time versus local time
    if a.gps_datetime is not None and a.date_from_metadata:
        g = _utc_naive(a.gps_datetime)
        if a.tz_offset is not None:
            diff = ((d - timedelta(seconds=a.tz_offset)) - g).total_seconds()
            if 180 < abs(diff) < 2 * 86400:
                new = g + timedelta(seconds=a.tz_offset)
                out.append((0.75, {"date": iso(new, a.tz_offset)},
                            f"GPS time {_fmt(g)} UTC with offset {_hhmm(a.tz_offset)} gives local "
                            f"{_fmt(new)} but the date is {_fmt(d)} ({_human(int(diff))} off)"))
        else:
            diff = (d - g).total_seconds()
            k = round(diff / 900)
            if not (abs(k) <= 56 and abs(diff - k * 900) <= 120):
                out.append((0.5, None,
                            f"date {_fmt(d)} minus GPS time {_fmt(g)} UTC is {_human(int(diff))}, "
                            "not a plausible timezone offset"))
    # (c) embedded date versus date shown. In this kind of library the shown
    # date is usually the owner's own fix, so never propose reverting to EXIF.
    if a.exif_date is not None and a.tz_offset is not None:
        e = a.exif_date
        diff = (d - e).total_seconds()
        k = round(diff / 900)
        zone_like = abs(k) <= 56 and abs(diff - k * 900) <= 120
        e_bad = (e.year < 1990 or _default_stamp(e, a.tz_offset) is not None)
        if abs(diff) >= 86400 and not zone_like and not e_bad:
            out.append((0.35, None,
                        f"Photos shows {_fmt(d)} but the file's embedded date is {_fmt(e)}; "
                        "one of them was edited, check which is right"))
    return out


def _human(secs: int) -> str:
    sign = "-" if secs < 0 else ""
    secs = abs(secs)
    days, rem = divmod(secs, 86400)
    h, rem = divmod(rem, 3600)
    m, s = divmod(rem, 60)
    parts = [f"{days}d"] if days else []
    parts += [f"{h}h"] if h else []
    parts += [f"{m}m"] if m else []
    parts += [f"{s}s"] if s or not parts else []
    return sign + "".join(parts)


def _hhmm(off: int) -> str:
    sign = "-" if off < 0 else "+"
    off = abs(off)
    return f"{sign}{off // 3600:02d}:{off % 3600 // 60:02d}"


def _missing(a: Asset, fd, now: datetime, skip: frozenset) -> Finding:
    cur = f"date {_fmt(a.date)} is a file or import date" if a.date else "no date at all"
    fd = _usable_fd(a, fd, now, skip)
    if fd:
        when, conf = _fd_value(fd)
        proposed = {"date": iso(when, a.tz_offset)}
        note = "" if fd[1] == "second" else " (date only, time set to 12:00)"
        evidence = f"no embedded capture date ({cur}); file name {a.filename} says {_fmt(fd[0])}{note}"
    elif a.gps_datetime is not None and a.tz_offset is not None:
        g = _utc_naive(a.gps_datetime)
        new = g + timedelta(seconds=a.tz_offset)
        proposed, conf = {"date": iso(new, a.tz_offset)}, 0.7
        evidence = (f"no embedded capture date ({cur}); GPS time {_fmt(g)} UTC with offset "
                    f"{_hhmm(a.tz_offset)} gives {_fmt(new)}")
    else:
        proposed, conf = None, 0.7
        evidence = f"no embedded capture date ({cur}) and no file name or GPS time to recover it"
    return Finding(a.asset_id, a.path, "date_missing", current_of(a), proposed, conf, evidence)


def detect(assets: list[Asset], now: datetime) -> list[Finding]:
    if now.tzinfo is not None:
        now = now.astimezone().replace(tzinfo=None)

    skip = _wrong_release_cameras(assets, now)
    cam_dates: dict[str, list[datetime]] = {}
    for a in assets:
        if _basic_ok(a, now, skip):
            cam_dates.setdefault(a.camera, []).append(a.date)
    for v in cam_dates.values():
        v.sort()
    seq_index = _build_seq_index(assets, now, skip)

    imps = [_implausible(a, now, cam_dates, skip) for a in assets]
    group_count: dict[tuple[str, str], int] = {}

    def gkey(a, imp):
        day = imp.default if imp.default else a.date
        return a.camera, f"{day:%Y-%m-%d}"

    for a, imp in zip(assets, imps):
        if imp and imp.kind in ("early", "default"):
            k = gkey(a, imp)
            group_count[k] = group_count.get(k, 0) + 1

    findings: list[Finding] = []
    for a, imp in zip(assets, imps):
        fd = parse(a.filename)
        if imp:
            group = None
            if imp.kind in ("early", "default"):
                k = gkey(a, imp)
                if group_count[k] >= 2:
                    group = f"implausible-{k[0]}-{k[1]}"
            findings.append(_implausible_finding(a, imp, fd, group, seq_index, now, skip))
            continue
        if a.is_scan:
            continue
        if a.date is not None and (a.date_from_metadata or a.is_screenshot):
            cands = _mismatch(a, _usable_fd(a, fd, now, skip))
            if cands:
                conf, proposed, evidence = max(cands, key=lambda c: c[0])
                findings.append(Finding(a.asset_id, a.path, "date_mismatch", current_of(a),
                                        proposed, conf, evidence))
                continue
        if (not a.date_from_metadata or a.date is None) and not a.is_screenshot:
            findings.append(_missing(a, fd, now, skip))
    return findings
