"""Detector for `date_shifted`: a run of photos from one camera whose clock is
offset from the truth by a constant.

Three independent methods, merged per asset (highest confidence wins):

A. interleave with a reference device (a phone, or a camera whose clock agrees
   with its own GPS time): a camera session whose photos line up with the
   reference photos only after a constant offset.
B. GPS time on the same camera: `date - gps` is constant but is not a time
   zone (not a multiple of 15 minutes when the zone is unknown).
C. file-name sequence numbers: a run of consecutive numbers dated days away
   from neighbours that agree with each other.

Everything is O(n log n)-ish: sessions are built by sorting, reference photos
are located with bisect, and offsets are voted on with a coarse histogram
before any exact scoring.
"""
from __future__ import annotations

import math
import os
import re
import statistics
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from ..model import Asset, Finding, current_of, iso

ISSUE = "date_shifted"
_EPOCH = datetime(1970, 1, 1)

SESSION_GAP = 3 * 3600          # seconds between photos that splits a session
WINDOW = 14 * 3600              # offsets searched: +-14 h
TOL = 60                        # match tolerance, seconds
MIN_SHIFT = 600                 # |d| below this is "not shifted"
MIN_SESSION = 4
MAX_KM = 50.0
BIN = 2 * TOL                   # offset-histogram bin width, seconds
SAMPLE = 8                      # photos per session used to propose offsets
TOP_CANDIDATES = 10
ALPHA = 1e-4                    # Bonferroni-corrected by candidate offsets
CORROBORATE_DAYS = 120
MAX_NEIGHBOUR_GAP = 20          # Method C: file numbers between run and neighbours
CORROBORATE_TOL = 180           # same offset in another session: +-3 min

_PHONE_MAKES = {"apple", "google", "samsung", "motorola", "oneplus", "huawei",
                "xiaomi", "htc", "nokia mobile", "oppo", "vivo", "realme",
                "honor", "nothing", "fairphone", "asus", "zte"}
# Samsung also builds real cameras; these model prefixes are those.
_SAMSUNG_CAMERA = re.compile(r"^(nx|wb|st\d|pl\d|dv|es\d|mv|tl|ek-)", re.I)
_SEQ_RE = re.compile(r"^(.*?)(\d{3,})$")


# ---------------------------------------------------------------- helpers

def _ts(d: datetime) -> int:
    return int((d - _EPOCH).total_seconds())


def _is_phone(a: Asset) -> bool:
    make = (a.make or "").strip().lower()
    model = (a.model or "").strip()
    if model.lower().startswith(("iphone", "pixel")):
        return True
    if make == "samsung" and _SAMSUNG_CAMERA.match(model):
        return False
    return make in _PHONE_MAKES


def _gps_naive_utc(a: Asset) -> datetime | None:
    g = a.gps_datetime
    if g is None:
        return None
    if g.tzinfo is not None:
        g = g.astimezone(timezone.utc).replace(tzinfo=None)
    return g


def _off15(x: float) -> float:
    """Distance (seconds) from x to the nearest multiple of 15 minutes."""
    return abs(x - round(x / 900) * 900)


def _gps_residual(a: Asset) -> float | None:
    """date - gps (seconds), minus tz_offset when known. None without GPS."""
    g = _gps_naive_utc(a)
    if g is None or a.date is None:
        return None
    r = (a.date - g).total_seconds()
    if a.tz_offset is not None:
        r -= a.tz_offset
    return r


def _gps_consistent(a: Asset) -> bool:
    r = _gps_residual(a)
    if r is None:
        return False
    if a.tz_offset is not None:
        return abs(r) < 180
    return _off15(r) <= 120


def _is_reference(a: Asset) -> bool:
    if a.date is None or a.is_screenshot or a.is_scan:
        return False
    if _gps_consistent(a):
        return True
    return _is_phone(a) and a.date_from_metadata


def _eligible(a: Asset) -> bool:
    return (a.date is not None and a.date_from_metadata
            and not a.is_screenshot and not a.is_scan
            and a.camera != "unknown")


def _sessions(assets: list[Asset]) -> list[list[tuple[int, Asset]]]:
    """Maximal runs of one camera's eligible assets, split on gaps > 3 h.
    Each session is a list of (timestamp, asset) sorted by time."""
    by_cam: dict[str, list[tuple[int, Asset]]] = defaultdict(list)
    for a in assets:
        if _eligible(a):
            by_cam[a.camera].append((_ts(a.date), a))
    out = []
    for items in by_cam.values():
        items.sort(key=lambda t: t[0])
        cur = [items[0]]
        for it in items[1:]:
            if it[0] - cur[-1][0] > SESSION_GAP:
                out.append(cur)
                cur = []
            cur.append(it)
        out.append(cur)
    return out


def _fmt_delta(seconds: float) -> str:
    m = int(round(abs(seconds) / 60))
    days, rem = divmod(m, 1440)
    h, mm = divmod(rem, 60)
    if days:
        return f"{days}d{h:02d}h{mm:02d}m"
    return f"{h}h{mm:02d}m"


def _shift_asset(a: Asset, seconds: float) -> str | None:
    return iso(a.date + timedelta(seconds=seconds), a.tz_offset)


def _make_finding(a: Asset, new_date_iso: str | None, conf: float,
                  evidence: str, group: str) -> Finding:
    return Finding(
        asset_id=a.asset_id, path=a.path, issue=ISSUE, current=current_of(a),
        proposed={"date": new_date_iso}, confidence=conf, evidence=evidence,
        group=group)


def _km_span(assets: list[Asset]) -> float | None:
    """Rough extent (km) of the located assets; None when none is located."""
    pts = [(a.lat, a.lon) for a in assets if a.has_location]
    if not pts:
        return None
    lats = [p[0] for p in pts]
    lons = [p[1] for p in pts]
    lat1, lat2 = min(lats), max(lats)
    lon1, lon2 = min(lons), max(lons)
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = p2 - p1
    dl = math.radians(lon2 - lon1)
    h = (math.sin(dphi / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2)
    return 2 * 6371.0 * math.asin(min(1.0, math.sqrt(h)))


# --------------------------------------------------------------- method A

def _match(st: list[int], rts: list[int], lo: int, hi: int, d: float,
           tol: int = TOL):
    """One-to-one matching of session photos to reference photos at offset d:
    every pair within `tol` seconds is a candidate and pairs are taken
    greedily by smallest residual, each photo used at most once.
    Returns (matches, diffs, ref_indices); lo/hi bound the search."""
    pairs = []
    for si, s in enumerate(st):
        t = s + d
        j = bisect_left(rts, t - tol, lo, hi)
        while j < hi and rts[j] <= t + tol:
            pairs.append((abs(rts[j] - t), si, j))
            j += 1
    if not pairs:
        return 0, [], []
    pairs.sort()
    used_s: set[int] = set()
    used_r: set[int] = set()
    diffs = []
    idx = []
    for _, si, j in pairs:
        if si in used_s or j in used_r:
            continue
        used_s.add(si)
        used_r.add(j)
        diffs.append(rts[j] - st[si])
        idx.append(j)
    return len(diffs), diffs, idx


def _centre(st, rts, lo, hi, d) -> float:
    """Offset near d that lets the most photos match within TOL: take the
    nearest reference offsets within 2*TOL of d and centre the densest
    2*TOL-wide window of them."""
    diffs = sorted(_match(st, rts, lo, hi, d, 2 * TOL)[1])
    if not diffs:
        return d
    best = (0, 0, 0)
    j = 0
    for i in range(len(diffs)):
        while diffs[i] - diffs[j] > 2 * TOL:
            j += 1
        if i - j + 1 > best[0]:
            best = (i - j + 1, j, i)
    _, j, i = best
    return (diffs[j] + diffs[i]) / 2


def _is_round(d: float) -> bool:
    return abs(d - round(d / 1800) * 1800) <= 120


def _snap(d: float) -> float:
    """Snap to a whole/half hour when within 2 minutes of one."""
    h = round(d / 1800) * 1800
    return float(h) if abs(d - h) <= 120 else d


def _best_offset(st, rts, lo, hi):
    """Best constant offset of this session against one reference camera.
    Returns (d, matched, ref_indices, zero_score, n_candidates) or None."""
    k = min(len(st), SAMPLE)
    if k == len(st):
        sample = st
    else:
        sample = [st[round(i * (len(st) - 1) / (k - 1))] for i in range(k)]
    votes: Counter = Counter()
    for s in sample:
        a = bisect_left(rts, s - WINDOW, lo, hi)
        b = bisect_right(rts, s + WINDOW, lo, hi)
        if a < b:
            # one vote per (sample photo, bin)
            votes.update({(r - s) // BIN for r in rts[a:b]})
    if not votes:
        return None
    need = max(4, math.ceil(len(st) / 2)) if len(st) <= SAMPLE else 3
    # Matches of one true offset fall in at most two adjacent bins, so some
    # bin holds >= 2 of any >= 3 votes; smooth only around those.
    cands: list[tuple[int, int]] = []
    for b, v in votes.items():
        if v < 2:
            continue
        sm = v + max(votes.get(b - 1, 0), votes.get(b + 1, 0))
        if sm < need:
            continue
        if abs(b * BIN + BIN // 2) < MIN_SHIFT - 2 * BIN:
            continue
        cands.append((sm, b))
    if not cands:
        return None
    cands.sort(reverse=True)
    best = None
    seen: set[int] = set()
    for _, b in cands[:TOP_CANDIDATES]:
        if any(abs(b - x) <= 1 for x in seen):
            continue
        seen.add(b)
        d0 = b * BIN + BIN / 2
        n0, diffs0, idx0 = _match(st, rts, lo, hi, d0)
        if n0 == 0:
            continue
        for _ in range(2):      # re-centre on the densest cluster of matches
            d1 = _centre(st, rts, lo, hi, d0)
            n1, diffs1, idx1 = _match(st, rts, lo, hi, d1)
            if n1 < n0 or d1 == d0:
                break
            d0, n0, diffs0, idx0 = d1, n1, diffs1, idx1
        d1 = d0
        d2 = _snap(d1)
        n2, _, idx2 = _match(st, rts, lo, hi, d2)
        if n2 >= n0:
            d0, n0, idx0 = d2, n2, idx2
        # Periodic shooting (a burst every N minutes) makes offsets one slot
        # apart tie on matches. Prefer a whole/half-hour offset (a clock or
        # time-zone slip is far likelier than a slot-shifted one), then the
        # smaller one.
        key = (n0, _is_round(d0), -abs(d0))
        if best is None or key > best[3]:
            best = (d0, n0, idx0, key)
    if best is None:
        return None
    d, n, idx, _ = best
    # score of the current alignment: best of d=0 and offsets within +-10 min
    zs = _match(st, rts, lo, hi, 0.0)[0]
    for c in range(-MIN_SHIFT - TOL, MIN_SHIFT + TOL + 1, TOL):
        zs = max(zs, _match(st, rts, lo, hi, float(c))[0])
    return d, n, idx, zs, len(votes)


def _chance_tail(st, rts, lo, hi, d, n) -> float:
    """P(at least n of the session's photos match by luck) at a random offset,
    from the local reference density (binomial tail)."""
    a = bisect_left(rts, st[0] + d - 3600, lo, hi)
    b = bisect_right(rts, st[-1] + d + 3600, lo, hi)
    span = st[-1] - st[0] + 7200
    p = 1 - math.exp(-(b - a) / span * 2 * TOL)
    k = len(st)
    return sum(math.comb(k, i) * p**i * (1 - p) ** (k - i)
               for i in range(n, k + 1))


def _candidates_a(sessions, refs) -> list[dict]:
    """Per camera session, the best offset against any reference camera that
    passes the statistical filters (acceptance is decided later)."""
    out: list[dict] = []
    for sess in sessions:
        if len(sess) < MIN_SESSION:
            continue
        cam = sess[0][1].camera
        if _is_phone(sess[0][1]):
            continue
        if sum(_is_reference(a) for _, a in sess) * 2 >= len(sess):
            continue
        st = [t for t, _ in sess]
        lo_t, hi_t = st[0] - WINDOW, st[-1] + WINDOW
        best = None
        for rcam, (rts, ras) in refs.items():
            if rcam == cam:
                continue
            lo = bisect_left(rts, lo_t)
            hi = bisect_right(rts, hi_t)
            if hi <= lo:
                continue
            res = _best_offset(st, rts, lo, hi)
            if res is None:
                continue
            d, n, idx, zs, n_cand = res
            if not MIN_SHIFT <= abs(d) <= WINDOW:
                continue
            if n < max(4, math.ceil(len(st) / 2)):
                continue
            if n < 3 * zs:
                continue
            tail = _chance_tail(st, rts, lo, hi, d, n)
            if tail >= ALPHA / max(1, n_cand):
                continue
            matched_refs = [ras[i] for i in idx]
            span = _km_span(matched_refs)
            if span is not None and span > MAX_KM:
                continue
            if best is None or n > best["n"]:
                best = {"sess": sess, "cam": cam, "n": n, "d": d,
                        "rcam": rcam}
        if best is not None:
            out.append(best)
    return out


def _method_a(sessions, refs) -> list[Finding]:
    cands = _candidates_a(sessions, refs)
    by_cam: dict[str, list[dict]] = defaultdict(list)
    for c in cands:
        c["start"] = c["sess"][0][0]
        by_cam[c["cam"]].append(c)
    out: list[Finding] = []
    for c in cands:
        sess, d, n = c["sess"], c["d"], c["n"]
        # (a) a whole/half-hour offset (clock or time-zone slip), well matched
        rule_a = (abs(d - round(d / 1800) * 1800) <= 120
                  and n >= 6 and n >= 0.7 * len(sess))
        # (b) the same offset found independently in another session of this
        # camera within 120 days
        others = [o for o in by_cam[c["cam"]] if o is not c
                  and abs(o["start"] - c["start"]) <= CORROBORATE_DAYS * 86400
                  and abs(o["d"] - d) <= CORROBORATE_TOL]
        rule_b = bool(others)
        if not (rule_a or rule_b):
            continue
        conf = 0.55
        if rule_a:
            conf += 0.15
        if rule_b:
            conf += 0.15
        if n >= 0.8 * len(sess):
            conf += 0.1
        conf = min(conf, 0.92)
        cam, rcam = c["cam"], c["rcam"]
        day = sess[0][1].date.date().isoformat()
        direction = "ahead of" if d < 0 else "behind"
        ev = (f"{len(sess)} photos from {cam} on {day} are "
              f"{_fmt_delta(d)} {direction} {n} interleaved {rcam} photos "
              f"(matched one-to-one within {TOL} s at a constant offset")
        if rule_b:
            ev += f"; same offset in {len(others)} other session(s)"
        ev += ")"
        group = f"shift-{cam}-{day}"
        for _, a in sess:
            out.append(_make_finding(a, _shift_asset(a, d), conf, ev, group))
    return out


# --------------------------------------------------------------- method B

def _method_b(sessions) -> list[Finding]:
    out: list[Finding] = []
    for sess in sessions:
        gps = [(a, r) for _, a in sess
               if (r := _gps_residual(a)) is not None]
        if len(gps) < 3:
            continue
        med = statistics.median(r for _, r in gps)
        inl = [(a, r) for a, r in gps if abs(r - med) <= 120]
        if len(inl) < 3 or len(inl) * 5 < len(gps) * 3:
            continue
        errs = []
        for a, r in inl:
            errs.append(r if a.tz_offset is not None
                        else r - round(r / 900) * 900)
        # A time zone (multiple of 15 min) is not a clock error when the zone
        # is unknown; with a known zone any residual >= 3 min is.
        unknown_tz = [r for a, r in inl if a.tz_offset is None]
        if unknown_tz and _off15(statistics.median(unknown_tz)) <= 120:
            continue
        e = float(statistics.median(errs))
        if abs(e) < 180:
            continue
        cam = sess[0][1].camera
        day = sess[0][1].date.date().isoformat()
        direction = "ahead of" if e > 0 else "behind"
        ev = (f"{len(sess)} photos from {cam} on {day} are {_fmt_delta(e)} "
              f"{direction} their own GPS time ({len(inl)} photos with GPS, "
              f"constant to within 2 min)")
        group = f"shift-{cam}-{day}"
        inl_ids = {a.asset_id for a, _ in inl}
        for _, a in sess:
            if a.asset_id in inl_ids and a.tz_offset is not None:
                new = iso(_gps_naive_utc(a) + timedelta(seconds=a.tz_offset),
                          a.tz_offset)
            else:
                new = _shift_asset(a, -e)
            out.append(_make_finding(a, new, 0.8, ev, group))
    return out


# --------------------------------------------------------------- method C

def _implausible(d: datetime, now: datetime) -> bool:
    if d.year < 1990:
        return True
    if d.month == 1 and d.day == 1 and d.year in (2000, 2001, 2002):
        return True
    return d > now


def _method_c(assets: list[Asset], now: datetime) -> list[Finding]:
    two_days = 2 * 86400
    groups: dict[tuple[str, str], list[tuple[int, int, Asset]]] = defaultdict(list)
    for a in assets:
        if not _eligible(a) or _is_phone(a):
            continue      # phone numbering is not monotonic in time
        m = _SEQ_RE.match(os.path.splitext(a.filename)[0])
        if not m:
            continue
        groups[(a.camera, m.group(1).lower())].append(
            (int(m.group(2)), _ts(a.date), a))
    out: list[Finding] = []
    for (cam, _prefix), items in groups.items():
        if len(items) < 5:
            continue
        items.sort(key=lambda t: (t[0], t[1]))
        ts = [t for _, t, _ in items]
        bounds = [k for k in range(1, len(items))
                  if abs(ts[k] - ts[k - 1]) > two_days]
        for x in range(len(bounds) - 1):
            i, nxt = bounds[x], bounds[x + 1]
            if nxt - i < 3:
                continue
            if any(items[k][0] - items[k - 1][0] > 5 for k in range(i + 1, nxt)):
                continue      # file numbers inside the run must be contiguous
            if len({items[k][0] for k in range(i, nxt)}) < 3:
                continue      # copies of one or two files are not a run
            p, n = i - 1, nxt
            if (items[i][0] - items[p][0] > MAX_NEIGHBOUR_GAP
                    or items[n][0] - items[nxt - 1][0] > MAX_NEIGHBOUR_GAP):
                continue      # distant neighbours: counter reset or 2nd body
            if abs(ts[n] - ts[p]) > two_days:
                continue
            run = items[i:nxt]
            if any(_implausible(a.date, now)
                   for a in (items[p][2], items[n][2], *(r[2] for r in run))):
                continue
            first = run[0][2]
            d = ts[p] + 60 - ts[i]
            pa, na = items[p][2], items[n][2]
            direction = "ahead of" if d < 0 else "behind"
            ev = (f"{len(run)} photos ({first.filename} to "
                  f"{run[-1][2].filename}) from {cam} are dated "
                  f"{_fmt_delta(d)} {direction} their neighbours in the file "
                  f"sequence ({pa.filename} on {pa.date.date().isoformat()}, "
                  f"{na.filename} on {na.date.date().isoformat()}), "
                  f"which agree with each other")
            group = f"shift-{cam}-seq-{first.filename}"
            for _, _, a in run:
                out.append(_make_finding(a, _shift_asset(a, d), 0.5, ev, group))
    return out


# -------------------------------------------------------------------- API

def detect(assets: list[Asset], now: datetime) -> list[Finding]:
    """Return `date_shifted` findings; at most one per asset."""
    sessions = _sessions(assets)

    refs_raw: dict[str, list[tuple[int, Asset]]] = defaultdict(list)
    for a in assets:
        if _is_reference(a):
            refs_raw[a.camera].append((_ts(a.date), a))
    refs = {}
    for cam, items in refs_raw.items():
        items.sort(key=lambda t: t[0])
        refs[cam] = ([t for t, _ in items], [a for _, a in items])

    found = (_method_a(sessions, refs) + _method_b(sessions)
             + _method_c(assets, now))
    best: dict[str, Finding] = {}
    for f in found:
        cur = best.get(f.asset_id)
        if cur is None or f.confidence > cur.confidence:
            best[f.asset_id] = f
    order = {a.asset_id: i for i, a in enumerate(assets)}
    return sorted(best.values(), key=lambda f: order.get(f.asset_id, 0))
