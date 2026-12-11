"""Location detectors: location_invalid, location_missing, location_outlier.

Pure functions over list[Asset]; no I/O. False alarms are scored against us:
a photo with no location and no nearby located evidence is not a finding.
"""
from __future__ import annotations

import bisect
import math
from datetime import datetime, timezone

from photofix import detect_dates
from photofix.model import Asset, Finding, current_of, haversine_km


# --------------------------------------------------------------------------
# validity and timeline helpers
# --------------------------------------------------------------------------

def is_valid(a: Asset) -> bool:
    """True when lat/lon are present, not NaN, in range, and not (0, 0)."""
    lat, lon = a.lat, a.lon
    if lat is None or lon is None:
        return False
    if math.isnan(lat) or math.isnan(lon):
        return False
    if not -90.0 <= lat <= 90.0 or not -180.0 <= lon <= 180.0:
        return False
    if abs(lat) <= 1e-6 and abs(lon) <= 1e-6:
        return False
    return True


def _t(a: Asset) -> datetime | None:
    """Timeline time: the naive local wall time.

    Mixing UTC (assets with an offset) and naive local times (cameras
    without one) in one sorted timeline put neighbours hours apart; photos of
    one event share a time zone, so local wall time is the better key.
    """
    return a.date


def _key(a: Asset) -> float:
    """Totally-ordered sort key for the timeline time.

    Naive dates are counted as UTC so they sort with UTC-stamped assets
    without a TypeError; per-pair comparisons then use `_gap_s`'s rule.
    """
    t = _t(a)
    if t is None:
        return 0.0
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return t.timestamp()


def _gap_s(a: Asset, b: Asset) -> float:
    """Absolute time gap in seconds. When one side has a known UTC time and
    the other does not, compare their naive local dates instead."""
    ta, tb = _t(a), _t(b)
    if ta is None or tb is None:
        return float("inf")
    if (ta.tzinfo is None) != (tb.tzinfo is None):
        ta, tb = a.date, b.date
    return abs((ta - tb).total_seconds())


def _datable(a: Asset, now: datetime) -> bool:
    """A date set, not a file date, and not implausible on its own terms."""
    return (a.date is not None and a.date_source != "file"
            and detect_dates.is_implausible_date(a, now) is None)


def _located_context(assets: list[Asset], now: datetime) -> tuple[list[Asset], list[float]]:
    """L: the valid + datable assets, sorted by timeline time, and their
    sort keys (one pass each, so 100,000 assets stay fast)."""
    L = [a for a in assets if is_valid(a) and _datable(a, now)]
    L.sort(key=_key)
    keys = [_key(a) for a in L]
    return L, keys


def _coords(lat: float, lon: float) -> dict:
    return {"lat": round(lat, 6), "lon": round(lon, 6)}


def _finding(a: Asset, issue: str, proposed: dict | None,
             confidence: float, evidence: str,
             group: str | None = None) -> Finding:
    return Finding(
        asset_id=a.asset_id,
        path=a.path,
        category="location",
        issue=issue,
        current=current_of(a),
        proposed=proposed,
        confidence=confidence,
        evidence=evidence,
        group=group,
    )


# --------------------------------------------------------------------------
# location_missing inference (also used to propose a fix for invalid GPS)
# --------------------------------------------------------------------------

def _infer_location(a: Asset, L: list[Asset], keys: list[float]
                    ) -> tuple[dict | None, float | None, str]:
    """Infer a location for `a` from its located neighbours in L.

    Returns (proposed, confidence, evidence); proposed is None when there
    is no nearby located evidence, which is not a finding.
    """
    idx = bisect.bisect_left(keys, _key(a))
    before = L[idx - 1] if idx > 0 else None
    after = L[idx] if idx < len(L) else None
    gb = _gap_s(a, before) if before is not None else None
    ga = _gap_s(a, after) if after is not None else None
    p = before if gb is not None and gb <= 1800 else None  # within 30 min
    n = after if ga is not None and ga <= 1800 else None

    if p is not None and n is not None:
        dist = haversine_km(p.lat, p.lon, n.lat, n.lon)
        if dist <= 1.0:
            # both neighbours agree: take the nearer-in-time one's location
            if gb <= ga:
                near, near_gap = p, gb
            else:
                near, near_gap = n, ga
            confidence = 0.9 if max(gb, ga) <= 600 else 0.8
            proposed = _coords(near.lat, near.lon)
            evidence = (f"no location; {p.filename} {round(gb / 60)} min before and "
                        f"{n.filename} {round(ga / 60)} min after were taken "
                        f"{dist:.1f} km apart at {near.lat:.4f}, {near.lon:.4f}")
            group = f"loc-{a.date:%Y%m%d}-{near.asset_id}"
            return proposed, confidence, evidence, group
        # neighbours disagree: interpolate by time between them
        span = gb + ga
        w = gb / span if span > 0 else 0.0
        proposed = _coords(p.lat + w * (n.lat - p.lat),
                          p.lon + w * (n.lon - p.lon))
        evidence = (f"no location; {p.filename} {round(gb / 60)} min before and "
                    f"{n.filename} {round(ga / 60)} min after were taken "
                    f"{dist:.1f} km apart, interpolated by time between them")
        return proposed, 0.55, evidence, None

    only = p if p is not None else n
    if only is not None:
        gap = gb if p is not None else ga
        confidence = 0.7 if gap <= 600 else 0.55
        evidence = (f"no location; {only.filename} {round(gap / 60)} min "
                    f"{'before' if p is not None else 'after'} was taken at "
                    f"{only.lat:.4f}, {only.lon:.4f}")
        return _coords(only.lat, only.lon), confidence, evidence, None

    return None, None, "", None


# --------------------------------------------------------------------------
# location_invalid
# --------------------------------------------------------------------------

def _invalid_reason(a: Asset) -> str | None:
    """Name the bad values, or None when the coordinates are valid."""
    lat, lon = a.lat, a.lon
    if lat is None or lon is None:
        return f"GPS has only {'latitude' if lat is not None else 'longitude'}"
    if math.isnan(lat) or math.isnan(lon):
        return "GPS latitude or longitude is NaN"
    if not -90.0 <= lat <= 90.0:
        return f"latitude {lat} is out of range"
    if not -180.0 <= lon <= 180.0:
        return f"longitude {lon} is out of range"
    if abs(lat) <= 1e-6 and abs(lon) <= 1e-6:
        return f"GPS says {lat:.6f}, {lon:.6f} (null island)"
    return None


def find_invalid(assets: list[Asset], now: datetime) -> list[Finding]:
    L, keys = _located_context(assets, now)
    out = []
    for a in assets:
        if a.lat is None and a.lon is None:
            continue  # both missing is location_missing's business
        if is_valid(a):
            continue
        reason = _invalid_reason(a)
        proposed = None
        if a.date is not None and _datable(a, now):
            inferred, _conf, _evidence, _group = _infer_location(a, L, keys)
            proposed = inferred
        out.append(_finding(a, "location_invalid", proposed, 0.95, reason))
    return out


# --------------------------------------------------------------------------
# location_missing
# --------------------------------------------------------------------------

def find_missing(assets: list[Asset], now: datetime) -> list[Finding]:
    L, keys = _located_context(assets, now)
    out = []
    for a in assets:
        if a.lat is not None or a.lon is not None:
            continue
        if not _datable(a, now) or a.is_screenshot or a.is_scan:
            continue
        proposed, confidence, evidence, group = _infer_location(a, L, keys)
        if proposed is not None:
            out.append(_finding(a, "location_missing", proposed,
                                confidence, evidence, group=group))
    return out


# --------------------------------------------------------------------------
# location_outlier
# --------------------------------------------------------------------------

def find_outliers(assets: list[Asset], now: datetime) -> list[Finding]:
    L, keys = _located_context(assets, now)
    out = []
    for i, a in enumerate(L):
        if i == 0 or i == len(L) - 1:
            continue  # need a neighbour on both sides
        p, n = L[i - 1], L[i + 1]
        gp = _gap_s(a, p)
        gn = _gap_s(a, n)
        if gp > 6 * 3600 or gn > 6 * 3600:
            continue
        dp = haversine_km(a.lat, a.lon, p.lat, p.lon)
        dn = haversine_km(a.lat, a.lon, n.lat, n.lon)
        if min(dp, dn) < 20.0:
            continue
        tp = max(gp / 3600.0, 1.0 / 60.0)
        tn = max(gn / 3600.0, 1.0 / 60.0)
        if dp / tp <= 400.0 or dn / tn <= 400.0:
            continue
        # the two neighbours must agree with each other; a is the odd one out
        if haversine_km(p.lat, p.lon, n.lat, n.lon) > max(5.0, 0.2 * min(dp, dn)):
            continue
        near = p if gp <= gn else n
        dist = dp if gp <= gn else dn
        speed = dist / (min(gp, gn) / 3600.0) if min(gp, gn) > 0 else float("inf")
        confidence = 0.9 if haversine_km(p.lat, p.lon, n.lat, n.lon) <= 1.0 else 0.8
        evidence = (f"location {a.lat:.4f}, {a.lon:.4f} is {dist:,.0f} km from "
                    f"photos {round(gp / 60)} min before and {round(gn / 60)} min "
                    f"after (near {near.lat:.4f}, {near.lon:.4f}): "
                    f"{speed:,.0f} km/h")
        out.append(_finding(a, "location_outlier", _coords(near.lat, near.lon),
                            confidence, evidence))
    return out


# --------------------------------------------------------------------------

def detect(assets: list[Asset], now: datetime | None = None) -> list[Finding]:
    now = now or datetime.now()
    return find_invalid(assets, now) + find_missing(assets, now) + find_outliers(assets, now)