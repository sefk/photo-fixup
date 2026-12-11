"""Location checks: junk coordinates, missing locations, impossible travel.

A camera's GPS is either right or obviously wrong, and the photos taken
minutes before and after it are the evidence. Everything here works on the
asset list alone (no database, no network), compares times as naive local
datetimes -- except between three photos whose UTC offsets are all known,
where the offsets are subtracted first -- and touches only assets whose own
date is trustworthy enough to place them next to a phone's photo.

Three findings, at most one per asset:

``location_invalid``  coordinates that cannot be real (0,0, out of range, NaN)
``location_missing``  no location while nearby photos have one
``location_outlier``  a location that implies faster than an aeroplane
"""

from __future__ import annotations

import math
from bisect import bisect_left
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timezone

from .asset import Asset
from .detect_dates import NO_DATE_SOURCES
from .findings import Finding, make_finding
from .timeutil import parse_dt

EARTH_RADIUS_KM = 6371.0088

NEAR_SECONDS = 10 * 60  # a neighbour this close is strong evidence
WINDOW_SECONDS = 30 * 60  # how far to look for neighbours at all
OUTLIER_WINDOW = 6 * 3600  # an outlier's neighbours, either side
NEAR_PLACE_KM = 1.0  # "the same place" for the strongest confidence
SAME_EVENT_KM = 5.0
OUTLIER_DISTANCE_KM = 50.0
OUTLIER_SPEED_KMH = 800.0
NEIGHBOUR_APART_KM = 25.0  # further apart than this, the owner was travelling
EVENT_GAP = 2 * 3600  # a longer quiet stretch ends an event
MIN_SECONDS = 60.0  # speeds over a shorter gap are meaningless


# --------------------------------------------------------------------------
# geometry and validity
# --------------------------------------------------------------------------


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance between two points, in kilometres."""

    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = (
        math.sin(dphi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    )
    return 2.0 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(a)))


def _isnan(value: object) -> bool:
    return isinstance(value, float) and math.isnan(value)


def is_valid_location(asset: Asset) -> bool:
    """Real coordinates: both present, finite, in range, not null island."""

    lat, lon = asset.lat, asset.lon
    if lat is None or lon is None or _isnan(lat) or _isnan(lon):
        return False
    if not -90.0 <= lat <= 90.0 or not -180.0 <= lon <= 180.0:
        return False
    return not (abs(lat) < 0.001 and abs(lon) < 0.001)


def has_location(asset: Asset) -> bool:
    """Anything at all in the coordinate fields, valid or not."""

    return asset.lat is not None or asset.lon is not None


def is_eligible(asset: Asset) -> bool:
    """May this asset's date place it next to another device's photo?"""

    if not asset.date or parse_dt(asset.date) is None:
        return False
    if asset.date_source in NO_DATE_SOURCES:
        return False
    return not asset.is_screenshot and not asset.is_scan


def _epoch(dt: datetime) -> float:
    """Seconds for a naive local datetime, monotonic within the list."""

    return dt.replace(tzinfo=timezone.utc).timestamp()


# --------------------------------------------------------------------------
# the time-ordered index
# --------------------------------------------------------------------------


@dataclass
class Point:
    """One asset in time order, with its parsed date and coordinates."""

    ts: float
    dt: datetime
    asset: Asset

    @property
    def lat(self) -> float:
        return float(self.asset.lat)  # type: ignore[arg-type]

    @property
    def lon(self) -> float:
        return float(self.asset.lon)  # type: ignore[arg-type]


def _points(assets: list[Asset]) -> list[Point]:
    dated = [(parse_dt(a.date), a) for a in assets if is_eligible(a)]
    points = [Point(_epoch(dt), dt, a) for dt, a in dated]
    points.sort(key=lambda p: (p.ts, p.asset.asset_id))
    return points


def _events(points: list[Point]) -> dict[str, str]:
    """Event id per point: a gap over 2 hours starts a new event."""

    out: dict[str, str] = {}
    previous: float | None = None
    group: str | None = None
    for point in points:
        if previous is None or point.ts - previous > EVENT_GAP:
            group = "ev-" + point.dt.isoformat(timespec="seconds").replace(":", "")
        out[point.asset.asset_id] = str(group)
        previous = point.ts
    return out


def events_for(assets: list[Asset]) -> dict[str, str]:
    """Event id per eligible asset: new event when the gap exceeds 2 hours."""

    return _events(_points(assets))


class Index:
    """Eligible assets in time order, and the located ones among them.

    ``distrusted`` asset ids stay in the timeline -- they still break events
    and hold their own place -- but they are never offered as neighbours: a
    photo that cannot have been where it says it was says nothing about where
    the photos around it were.
    """

    def __init__(
        self, assets: list[Asset], distrusted: Iterable[str] = ()
    ) -> None:
        skip = set(distrusted)
        self.all = _points(assets)
        self.located = [
            p
            for p in self.all
            if is_valid_location(p.asset) and p.asset.asset_id not in skip
        ]
        self.keys = [p.ts for p in self.located]
        self.events = _events(self.all)

    def nearest_located(
        self, ts: float, exclude: Asset | None = None
    ) -> tuple[Point | None, Point | None]:
        """Nearest valid-location points strictly before and after ``ts``."""

        i = bisect_left(self.keys, ts)
        left = i - 1
        while left >= 0 and self.located[left].asset is exclude:
            left -= 1
        right = i
        while right < len(self.located) and self.located[right].asset is exclude:
            right += 1
        before = self.located[left] if left >= 0 else None
        after = self.located[right] if right < len(self.located) else None
        return before, after


# --------------------------------------------------------------------------
# wording
# --------------------------------------------------------------------------


def _device_name(asset: Asset) -> str:
    """How to call the thing that took a neighbour's photo."""

    return (asset.model or "").strip() or "unknown device"


def _fmt_coords(lat: float, lon: float) -> str:
    return f"{round(float(lat), 6)},{round(float(lon), 6)}"


def _fmt_km(distance: float) -> str:
    if abs(distance) >= 100.0:
        return f"{distance:,.0f}"
    return f"{distance:.1f}"


def _fmt_ago(seconds: float) -> str:
    """A gap in time as ``45 s``, ``4 min`` or ``1 h 20 min``."""

    total = int(round(abs(seconds)))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours} h {minutes} min" if minutes else f"{hours} h"
    if minutes:
        return f"{minutes} min"
    return f"{secs} s"


def _proposed_location(point: Point) -> dict[str, float | None]:
    return {"lat": round(point.lat, 6), "lon": round(point.lon, 6)}


def _distance(a: Point, b: Point) -> float:
    return haversine_km(a.lat, a.lon, b.lat, b.lon)


def _speed_kmh(distance: float, seconds: float) -> float:
    return distance / (max(abs(seconds), MIN_SECONDS) / 3600.0)


def _utc_ts(point: Point) -> float | None:
    """``point``'s time as UTC seconds, or None when its zone is unknown."""

    if point.asset.tz_offset is None:
        return None
    return point.ts - point.asset.tz_offset


def _moment(
    previous: Point, point: Point, following: Point
) -> tuple[float, float, float]:
    """Times to compare the three with: UTC when all three zones are known.

    Local times from different zones cannot be subtracted meaningfully -- a
    photo taken in Tokyo an hour after one from Sydney looks nine hours apart.
    With any zone unknown the local values are all we have.
    """

    stamps = [_utc_ts(p) for p in (previous, point, following)]
    if any(stamp is None for stamp in stamps):
        return previous.ts, point.ts, following.ts
    before_ts, here_ts, after_ts = stamps
    return float(before_ts), float(here_ts), float(after_ts)


# --------------------------------------------------------------------------
# location_invalid
# --------------------------------------------------------------------------


def invalid_reason(asset: Asset) -> str | None:
    """Why these coordinates cannot be real, or ``None`` if they can."""

    lat, lon = asset.lat, asset.lon
    if _isnan(lat) or _isnan(lon):
        return f"location {lat},{lon} is not a number"
    if lat is None and lon is None:
        return None
    if lat is not None and lon is not None:
        if abs(lat) < 0.001 and abs(lon) < 0.001:
            return f"location {lat},{lon} is null island"
        if not -90.0 <= lat <= 90.0:
            return f"latitude {lat} out of range"
        if not -180.0 <= lon <= 180.0:
            return f"longitude {lon} out of range"
        return None
    missing = "latitude" if lat is None else "longitude"
    present = lon if lat is None else lat
    return f"{missing} is missing while {present} is set"


def _within(point: Point | None, ts: float, limit: float) -> Point | None:
    """``point`` itself when it is within ``limit`` seconds of ``ts``."""

    if point is not None and abs(point.ts - ts) <= limit:
        return point
    return None


def _nearer(before: Point | None, after: Point | None, ts: float) -> Point | None:
    """The closer in time of two neighbours, earlier winning a tie."""

    if before is None:
        return after
    if after is None:
        return before
    return before if ts - before.ts <= after.ts - ts else after


def check_invalid(assets: list[Asset], index: Index) -> dict[str, Finding]:
    """Junk coordinates, replaced by a nearby photo's location if there is one.

    Every asset with any coordinate gets this look, eligible or not: junk is
    junk whatever the date says.
    """

    findings: dict[str, Finding] = {}
    for asset in assets:
        if not has_location(asset):
            continue
        reason = invalid_reason(asset)
        if reason is None:
            continue
        dt = parse_dt(asset.date)
        ts = _epoch(dt) if dt is not None else None
        before = after = None
        if ts is not None:
            found_before, found_after = index.nearest_located(ts, exclude=asset)
            before = _within(found_before, ts, WINDOW_SECONDS)
            after = _within(found_after, ts, WINDOW_SECONDS)
        neighbour = _nearer(before, after, ts if ts is not None else 0.0)
        if neighbour is None or ts is None:
            proposed: dict[str, float | None] = {"lat": None, "lon": None}
            evidence = f"{reason}; no located photo within 30 min to copy"
        else:
            side = "earlier" if neighbour.ts <= ts else "later"
            proposed = _proposed_location(neighbour)
            evidence = (
                f"{reason}; nearest valid location is the {_device_name(neighbour.asset)} "
                f"photo {_fmt_ago(ts - neighbour.ts)} {side} "
                f"at {_fmt_coords(neighbour.lat, neighbour.lon)}"
            )
        findings[asset.asset_id] = make_finding(
            asset, "location", "location_invalid", proposed, 0.95, evidence
        )
    return findings


# --------------------------------------------------------------------------
# location_missing
# --------------------------------------------------------------------------


def _missing_finding(
    point: Point, before: Point, after: Point, group: str | None
) -> Finding:
    """A photo with no location, judged against its located neighbours."""

    ts = point.ts
    gap_before = ts - before.ts if before else None
    gap_after = after.ts - ts if after else None
    chosen = _nearer(before, after, ts)
    assert chosen is not None

    if before is not None and after is not None:
        apart = _distance(before, after)
        near_both = (
            gap_before is not None
            and gap_after is not None
            and gap_before <= NEAR_SECONDS
            and gap_after <= NEAR_SECONDS
        )
        if near_both and apart <= NEAR_PLACE_KM:
            confidence = 0.85
        elif apart <= SAME_EVENT_KM:
            confidence = 0.7
        else:
            confidence = 0.4
        evidence = (
            f"no location; {_device_name(before.asset)} photo "
            f"{_fmt_ago(gap_before)} earlier at {_fmt_coords(before.lat, before.lon)} "
            f"and {_fmt_ago(gap_after)} later {_fmt_km(apart)} km away"
        )
    else:
        side = "earlier" if before is not None else "later"
        other = before or after
        assert other is not None
        gap = gap_before if before is not None else gap_after
        assert gap is not None
        confidence = 0.6 if gap <= NEAR_SECONDS else 0.4
        evidence = (
            f"no location; {_device_name(other.asset)} photo "
            f"{_fmt_ago(gap)} {side} at {_fmt_coords(other.lat, other.lon)}"
        )

    return make_finding(
        point.asset,
        "location",
        "location_missing",
        _proposed_location(chosen),
        confidence,
        evidence,
        group=group,
    )


def check_missing(index: Index) -> list[Finding]:
    """Eligible assets with no coordinates at all, next to photos that have them."""

    findings: list[Finding] = []
    for point in index.all:
        asset = point.asset
        if asset.lat is not None or asset.lon is not None:
            continue
        before, after = index.nearest_located(point.ts)
        before = _within(before, point.ts, WINDOW_SECONDS)
        after = _within(after, point.ts, WINDOW_SECONDS)
        if before is None and after is None:
            continue
        findings.append(
            _missing_finding(
                point, before, after, index.events.get(asset.asset_id)
            )
        )
    return findings


# --------------------------------------------------------------------------
# location_outlier
# --------------------------------------------------------------------------


def check_outlier(index: Index) -> list[Finding]:
    """A located photo whose neighbours say it cannot have been there."""

    findings: list[Finding] = []
    for point in index.located:
        previous, following = index.nearest_located(point.ts, exclude=point.asset)
        if previous is None or following is None:
            continue
        before_ts, here_ts, after_ts = _moment(previous, point, following)
        gap_before = here_ts - before_ts
        gap_after = after_ts - here_ts
        if abs(gap_before) > OUTLIER_WINDOW or abs(gap_after) > OUTLIER_WINDOW:
            continue

        distance_before = _distance(previous, point)
        distance_after = _distance(point, following)
        if distance_before <= OUTLIER_DISTANCE_KM:
            continue
        if distance_after <= OUTLIER_DISTANCE_KM:
            continue
        if _speed_kmh(distance_before, gap_before) <= OUTLIER_SPEED_KMH:
            continue
        if _speed_kmh(distance_after, gap_after) <= OUTLIER_SPEED_KMH:
            continue

        # Neighbours that are themselves a long way apart describe a trip, and
        # a photo somewhere along it is ordinary, not an outlier.
        apart = _distance(previous, following)
        if apart > NEIGHBOUR_APART_KM:
            continue

        mean_distance = (distance_before + distance_after) / 2.0
        evidence = (
            f"location is {_fmt_km(mean_distance)} km from photos "
            f"{_fmt_ago(gap_before)} before and {_fmt_ago(gap_after)} after, "
            f"which are {_fmt_km(apart)} km apart"
        )
        chosen = previous if gap_before <= gap_after else following
        findings.append(
            make_finding(
                point.asset,
                "location",
                "location_outlier",
                _proposed_location(chosen),
                0.8,
                evidence,
            )
        )
    return findings


# --------------------------------------------------------------------------
# entry point
# --------------------------------------------------------------------------


def check_locations(assets: list[Asset]) -> list[Finding]:
    """Location findings, at most one per asset: junk first, then gaps,
    then impossible travel.

    Impossible travel is judged against every located neighbour; the other two
    are judged against those neighbours minus the ones that turned out to be
    outliers, so a photo parked in the wrong city does not become the answer
    for the photos either side of it.
    """

    outliers = check_outlier(Index(assets))
    index = Index(assets, distrusted={f.asset_id for f in outliers})
    by_asset: dict[str, Finding] = check_invalid(assets, index)
    for finding in check_missing(index) + outliers:
        by_asset.setdefault(finding.asset_id, finding)
    return sorted(by_asset.values(), key=lambda f: (f.id, f.issue))
