"""Location detectors: location_invalid, location_outlier, location_missing.

All three work from one list of "trusted" assets sorted by time, using bisect
and small capped windows, so 100k assets cost O(n log n).

Trust: only assets whose `date` comes from capture metadata, is in 1990 or
later, and is not a screenshot or scan take part as time evidence or as
candidates for missing/outlier. `location_invalid` looks at every asset.
Each asset gets at most one finding (invalid > outlier > missing).
"""
from __future__ import annotations

import math
from bisect import bisect_left
from datetime import datetime

from photofix.geo import haversine_km, valid
from photofix.model import Asset, Finding, current_of

_EPOCH = datetime(1970, 1, 1)
MIN_YEAR = 1990

# location_missing
MISSING_WINDOW_S = 30 * 60
BRACKET_MAX_KM = 1.0
BRACKET_FAST_S = 10 * 60
ONE_SIDE_WINDOW_S = 15 * 60
ONE_SIDE_MAX_KM = 0.5
DISAGREE_KM = 2.0
SIDE_CAP = 6          # at most this many neighbours per side are examined

# location_outlier
OUTLIER_WINDOW_S = 2 * 3600
AB_MAX_KM = 5.0
FAR_KM = 50.0
FAST_KMH = 900.0
VERY_FAST_KMH = 3000.0
MIN_GAP_S = 60.0
CORROBORATE_WINDOW_S = 30 * 60
CORROBORATE_KM = 5.0

# Coarse (cell-tower / Wi-Fi) fixes: their position error can exceed any
# plausible "impossible travel" distance, so they are not evidence.
COARSE_ACCURACY_M = 1000.0
COARSE_SHARE = 0.5
ACCURACY_FACTOR = 10.0   # distances must exceed this x the reported accuracy
FIRST_GEN_MODEL = "iPhone"   # original iPhone: no GPS chip


def _ts(d: datetime) -> float:
    return (d - _EPOCH).total_seconds()


def _trusted(a: Asset) -> bool:
    return (a.date is not None and a.date_from_metadata and a.date.year >= MIN_YEAR
            and not a.is_screenshot and not a.is_scan)


def _finite(x) -> bool:
    return x is not None and math.isfinite(x)


def _current(a: Asset) -> dict:
    cur = current_of(a)
    # NaN/inf cannot be serialised as strict JSON; show them as absent.
    for k in ("lat", "lon"):
        if not _finite(cur[k]):
            cur[k] = None
    return cur


# Located, valid, trusted assets, sorted by time: (t, lat, lon, asset).
_Loc = tuple[float, float, float, Asset]


def _real_gap(p: _Loc, q: _Loc) -> float:
    """Seconds from p to q (q - p), in UTC when both offsets are known.

    Naive local times from different timezones are not the same clock; with an
    unknown offset on either side the naive difference is all we have.
    """
    op, oq = p[3].tz_offset, q[3].tz_offset
    gap = q[0] - p[0]
    if op is not None and oq is not None:
        gap -= oq - op
    return gap


def _tz_foreign(tz: int | None, others: list[_Loc]) -> bool:
    """True if `tz` is known and every neighbour with a known offset differs."""
    if tz is None:
        return False
    known = [x[3].tz_offset for x in others if x[3].tz_offset is not None]
    return bool(known) and all(k != tz for k in known)


def _dist(p: _Loc, q: _Loc) -> float:
    return haversine_km(p[1], p[2], q[1], q[2])


def _spread(pts: list[_Loc]) -> float:
    """Largest pairwise distance (km); pts is small (capped)."""
    worst = 0.0
    for i in range(len(pts)):
        for j in range(i + 1, len(pts)):
            d = _dist(pts[i], pts[j])
            if d > worst:
                worst = d
    return worst


def _neighbours(t: float, ts: list[float], locs: list[_Loc], window: float):
    """(before, after): nearest-first located neighbours within `window` s."""
    idx = bisect_left(ts, t)
    before: list[_Loc] = []
    j = idx - 1
    while j >= 0 and len(before) < SIDE_CAP and t - ts[j] <= window:
        before.append(locs[j])
        j -= 1
    after: list[_Loc] = []
    j = idx
    n = len(locs)
    while j < n and len(after) < SIDE_CAP and ts[j] - t <= window:
        after.append(locs[j])
        j += 1
    return before, after


def _interp(t: float, p: _Loc, n: _Loc) -> tuple[float, float]:
    span = n[0] - p[0]
    if span <= 0:
        return p[1], p[2]
    f = (t - p[0]) / span
    return p[1] + (n[1] - p[1]) * f, p[2] + (n[2] - p[2]) * f


def _event_group(first: _Loc) -> str:
    return f"event-{first[3].date:%Y-%m-%d-%H}"


def _neighbour_fix(t: float, ts: list[float], locs: list[_Loc],
                   tz: int | None = None) -> dict | None:
    """Location proposed for an asset at time `t` from nearby located photos.

`tz` is the asset's UTC offset when known; if every neighbour with a known
offset has a different one, there is no proposal.
"""
    before, after = _neighbours(t, ts, locs, MISSING_WINDOW_S)
    allnb = before + after
    if not allnb:
        return None
    if _tz_foreign(tz, allnb):
        return None   # taken in another timezone: not the same moment
    if _spread(allnb) > DISAGREE_KM:
        return None

    evidence: list[_Loc] | None = None
    lat = lon = conf = None
    if before and after:
        p, n = before[0], after[0]
        if _dist(p, n) <= BRACKET_MAX_KM:
            gp, gn = t - p[0], n[0] - t
            lat, lon = _interp(t, p, n)
            conf = 0.85 if max(gp, gn) <= BRACKET_FAST_S else 0.7
            reach = max(gp, gn)
            evidence = [x for x in allnb if abs(x[0] - t) <= reach]
    if evidence is None:
        best = None
        for side in (before, after):
            near = [x for x in side if abs(x[0] - t) <= ONE_SIDE_WINDOW_S]
            if len(near) >= 2 and _spread(near) <= ONE_SIDE_MAX_KM:
                gap = abs(near[0][0] - t)
                if best is None or gap < best[0]:
                    best = (gap, near)
        if best is None:
            return None
        evidence = best[1]
        lat, lon = evidence[0][1], evidence[0][2]
        conf = 0.6

    lat, lon = round(lat, 6), round(lon, 6)
    minutes = max(1, math.ceil(max(abs(x[0] - t) for x in evidence) / 60))
    cams = sorted({x[3].model or x[3].camera for x in evidence})
    first = min(evidence, key=lambda x: x[0])
    text = (f"{len(evidence)} photos within {minutes} min ({', '.join(cams)}) "
            f"were taken within {_spread(evidence):.1f} km of each other "
            f"at {lat:.4f},{lon:.4f}")
    return {"lat": lat, "lon": lon, "conf": conf, "text": text,
            "group": _event_group(first)}


def _invalid_reason(a: Asset) -> str:
    lat, lon = a.lat, a.lon
    if not (_finite(lat) and _finite(lon)):
        return f"Location {lat},{lon} is not a number"
    if abs(lat) > 90 or abs(lon) > 180:
        return f"Location {lat},{lon} is out of range"
    return f"Location {lat},{lon} is 0,0 (null island), not a real place"


def _detect_invalid(assets, ts, locs):
    out = []
    for a in assets:
        if not a.has_location or valid(a.lat, a.lon):
            continue
        reason = _invalid_reason(a)
        fix = (_neighbour_fix(_ts(a.date), ts, locs, a.tz_offset)
               if _trusted(a) else None)
        if fix:
            out.append(Finding(
                a.asset_id, a.path, "location_invalid", _current(a),
                {"lat": fix["lat"], "lon": fix["lon"]}, 0.8,
                f"{reason}; nearby: {fix['text']}", fix["group"]))
        else:
            out.append(Finding(
                a.asset_id, a.path, "location_invalid", _current(a), None, 0.9,
                f"{reason}; no nearby photo gives a replacement"))
    return out


def _accuracy_m(a: Asset) -> float:
    """Reported horizontal accuracy in metres; 0 when unknown (<= 0 or absent)."""
    acc = a.extra.get("gps_accuracy") if a.extra else None
    return float(acc) if isinstance(acc, (int, float)) and acc > 0 else 0.0


def coarse_cameras(locs: list[_Loc]) -> set[str]:
    """Cameras whose locations are too coarse to prove impossible travel.

    The first-generation iPhone (model exactly "iPhone"), and any camera with
    at least half of its located photos reporting `gps_accuracy` > 1000 m.
    """
    total: dict[str, int] = {}
    bad: dict[str, int] = {}
    for loc in locs:
        a = loc[3]
        cam = a.camera
        total[cam] = total.get(cam, 0) + 1
        if _accuracy_m(a) > COARSE_ACCURACY_M:
            bad[cam] = bad.get(cam, 0) + 1
    out = {c for c, n in total.items() if bad.get(c, 0) >= COARSE_SHARE * n}
    out |= {loc[3].camera for loc in locs
            if (loc[3].model or "").strip() == FIRST_GEN_MODEL}
    return out


def _corroborated(i: int, ts: list[float], locs: list[_Loc]) -> bool:
    """True if another located photo within +-30 min is within 5 km of locs[i]."""
    p = locs[i]
    t = p[0]
    j = i - 1
    while j >= 0 and t - ts[j] <= CORROBORATE_WINDOW_S:
        if _dist(p, locs[j]) <= CORROBORATE_KM:
            return True
        j -= 1
    j = i + 1
    n = len(locs)
    while j < n and ts[j] - t <= CORROBORATE_WINDOW_S:
        if _dist(p, locs[j]) <= CORROBORATE_KM:
            return True
        j += 1
    return False


def _detect_outliers(locs: list[_Loc], ts: list[float] | None = None) -> list[Finding]:
    """Located photo P far from both time-neighbours A and B, which agree.

    (A real move to a new place is not flagged: then B, the next located
    photo, is near P, so dist(P, B) > 50 km fails.)

    P must also be uncorroborated (no other located photo within 30 min lies
    within 5 km of it), and none of A, B, P may be a coarse-location camera
    or have a reported accuracy comparable to the distances involved.
    """
    if ts is None:
        ts = [x[0] for x in locs]
    coarse = coarse_cameras(locs)
    out = []
    for i in range(1, len(locs) - 1):
        a, p, b = locs[i - 1], locs[i], locs[i + 1]
        ga, gb = _real_gap(a, p), _real_gap(p, b)
        if not (0 <= ga <= OUTLIER_WINDOW_S and 0 <= gb <= OUTLIER_WINDOW_S):
            continue
        if _tz_foreign(p[3].tz_offset, [a, b]):
            continue   # P was shot in another timezone than both neighbours
        if _dist(a, b) >= AB_MAX_KM:
            continue
        dap, dpb = _dist(a, p), _dist(p, b)
        if dap <= FAR_KM or dpb <= FAR_KM:
            continue
        if coarse and (a[3].camera in coarse or p[3].camera in coarse
                       or b[3].camera in coarse):
            continue
        acc_p = _accuracy_m(p[3])
        if (max(acc_p, _accuracy_m(a[3])) / 1000 * ACCURACY_FACTOR >= dap
                or max(acc_p, _accuracy_m(b[3])) / 1000 * ACCURACY_FACTOR >= dpb):
            continue
        sa = dap / (max(ga, MIN_GAP_S) / 3600)
        sb = dpb / (max(gb, MIN_GAP_S) / 3600)
        if sa <= FAST_KMH or sb <= FAST_KMH:
            continue
        if _corroborated(i, ts, locs):
            continue
        lat, lon = _interp(p[0], a, b)
        conf = 0.9 if min(sa, sb) > VERY_FAST_KMH else 0.8
        asset = p[3]
        ev = (f"Located {dap:.0f} km from the photo {ga / 60:.0f} min earlier "
              f"({a[3].model or a[3].camera}) and {dpb:.0f} km from the photo "
              f"{gb / 60:.0f} min later ({b[3].model or b[3].camera}), "
              f"which are {_dist(a, b):.1f} km apart; "
              f"implied speeds {sa:.0f} and {sb:.0f} km/h")
        out.append(Finding(asset.asset_id, asset.path, "location_outlier",
                           _current(asset),
                           {"lat": round(lat, 6), "lon": round(lon, 6)},
                           conf, ev))
    return out


NO_GPS_CONFIDENCE_CAP = 0.5
NO_GPS_NOTE = "(this camera never records location; inferred from other devices)"


def _detect_missing(trusted: list[Asset], ts, locs, skip: set[str],
                    gps_cameras: set[str]):
    out = []
    for a in trusted:
        if a.asset_id in skip or (a.has_location and valid(a.lat, a.lon)):
            continue
        if a.has_location:   # invalid: handled by _detect_invalid
            continue
        fix = _neighbour_fix(_ts(a.date), ts, locs, a.tz_offset)
        if not fix:
            continue
        conf, evidence = fix["conf"], f"No location; {fix['text']}"
        if a.camera not in gps_cameras:
            # a camera with no valid located photo anywhere: it never records
            # GPS, so the neighbours' position is a guess about the scene
            conf = min(conf, NO_GPS_CONFIDENCE_CAP)
            evidence += f" {NO_GPS_NOTE}"
        out.append(Finding(
            a.asset_id, a.path, "location_missing", _current(a),
            {"lat": fix["lat"], "lon": fix["lon"]}, conf, evidence, fix["group"]))
    return out


def detect(assets: list[Asset], now: datetime) -> list[Finding]:
    trusted = sorted((a for a in assets if _trusted(a)),
                     key=lambda a: (a.date, a.asset_id))
    locs: list[_Loc] = [(_ts(a.date), a.lat, a.lon, a) for a in trusted
                        if a.has_location and valid(a.lat, a.lon)]
    ts = [x[0] for x in locs]
    gps_cameras = {a.camera for a in assets if a.has_location and valid(a.lat, a.lon)}

    outliers = _detect_outliers(locs, ts)
    # A located photo that is itself an outlier is junk evidence: it must not
    # make its neighbours look like they disagree.
    bad = {f.asset_id for f in outliers}
    clean = [x for x in locs if x[3].asset_id not in bad]
    cts = [x[0] for x in clean]

    invalid = _detect_invalid(assets, cts, clean)
    seen = {f.asset_id for f in invalid}
    outliers = [f for f in outliers if f.asset_id not in seen]
    seen |= {f.asset_id for f in outliers}
    missing = _detect_missing(trusted, cts, clean, seen, gps_cameras)
    return invalid + outliers + missing
