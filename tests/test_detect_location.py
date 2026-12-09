"""Tests for the location detectors: location_invalid, location_missing, location_outlier."""
from __future__ import annotations

import time
from datetime import datetime, timedelta

from photofix import detect_location
from photofix.detect_location import detect, find_invalid, find_missing, find_outliers
from photofix.model import Asset

NOW = datetime(2026, 6, 1, 12, 0, 0)
SF = (37.7749, -122.4194)
PARIS = (48.8584, 2.2945)


def mk(name="IMG_0001.jpg", asset_id=None, date=None, tz_offset=None,
       date_source="exif", lat=None, lon=None, is_scan=False,
       is_screenshot=False) -> Asset:
    asset_id = asset_id if asset_id is not None else name
    return Asset(
        asset_id=asset_id,
        path=f"/fake/{asset_id}",
        kind="photo",
        filename=name,
        date=date,
        tz_offset=tz_offset,
        date_source=date_source,
        exif_date=None,
        gps_utc=None,
        lat=lat,
        lon=lon,
        make=None,
        model=None,
        is_screenshot=is_screenshot,
        is_scan=is_scan,
    )


def photo_at(dt, lat=None, lon=None, **kw) -> Asset:
    return mk(date=dt, lat=lat, lon=lon, **kw)


# --------------------------------------------------------------------------
# location_invalid
# --------------------------------------------------------------------------

def test_null_island_alone_is_invalid_without_proposal():
    a = mk(date=NOW, lat=0.0, lon=0.0)
    findings = detect([a], NOW)
    assert len(findings) == 1
    assert findings[0].issue == "location_invalid"
    assert findings[0].proposed is None
    assert "null island" in findings[0].evidence
    assert findings[0].confidence == 0.95


def test_null_island_with_located_neighbours_gets_a_proposal():
    t0 = datetime(2024, 6, 1, 12, 0, 0)
    before = photo_at(t0 - timedelta(minutes=3), *SF, name="a.jpg")
    junk = photo_at(t0, 0.0, 0.0, name="b.jpg")
    after = photo_at(t0 + timedelta(minutes=3), *SF, name="c.jpg")
    findings = find_invalid([junk, before, after], NOW)
    assert len(findings) == 1
    assert findings[0].issue == "location_invalid"
    assert findings[0].proposed is not None
    assert findings[0].proposed["lat"] == round(SF[0], 6)
    assert findings[0].proposed["lon"] == round(SF[1], 6)


def test_out_of_range_latitude_is_invalid():
    a = mk(date=NOW, lat=91.5, lon=0.0)
    findings = detect([a], NOW)
    assert len(findings) == 1
    assert findings[0].issue == "location_invalid"
    assert "out of range" in findings[0].evidence


def test_out_of_range_longitude_is_invalid():
    a = mk(date=NOW, lat=48.0, lon=181.0)
    findings = find_invalid([a], NOW)
    assert len(findings) == 1
    assert findings[0].issue == "location_invalid"


def test_nan_is_invalid():
    a = mk(date=NOW, lat=float("nan"), lon=12.0)
    findings = find_invalid([a], NOW)
    assert len(findings) == 1
    assert findings[0].issue == "location_invalid"


def test_normal_location_is_not_invalid():
    a = mk(date=NOW, lat=48.8584, lon=2.2945)
    assert find_invalid([a], NOW) == []


# --------------------------------------------------------------------------
# location_missing
# --------------------------------------------------------------------------

def test_missing_between_two_agreeing_photos():
    t0 = datetime(2024, 6, 1, 12, 0, 0)
    before = photo_at(t0 - timedelta(minutes=2), *SF, name="IMG_1.jpg")
    gap = photo_at(t0, name="IMG_2.jpg")
    after = photo_at(t0 + timedelta(minutes=3), *SF, name="IMG_3.jpg")
    findings = find_missing([before, gap, after], NOW)
    assert len(findings) == 1
    f = findings[0]
    assert f.issue == "location_missing"
    assert f.confidence == 0.9
    assert f.proposed["lat"] == round(SF[0], 6)
    assert f.proposed["lon"] == round(SF[1], 6)
    assert "IMG_1.jpg" in f.evidence and "IMG_3.jpg" in f.evidence
    assert f.group is not None and f.group.startswith("loc-20240601-")
    assert f.current["lat"] is None and f.current["lon"] is None


def test_missing_with_far_apart_neighbours_is_none():
    t0 = datetime(2024, 6, 1, 12, 0, 0)
    before = photo_at(t0 - timedelta(hours=2), *SF, name="a.jpg")
    gap = photo_at(t0, name="b.jpg")
    assert find_missing([before, gap], NOW) == []


def test_missing_with_no_located_photos_is_none():
    a = photo_at(datetime(2024, 6, 1, 12, 0, 0), name="a.jpg")
    assert find_missing([a], NOW) == []


def test_screenshot_is_not_missing():
    t0 = datetime(2024, 6, 1, 12, 0, 0)
    before = photo_at(t0 - timedelta(minutes=2), *SF, name="a.jpg")
    after = photo_at(t0 + timedelta(minutes=2), *SF, name="c.jpg")
    shot = photo_at(t0, is_screenshot=True, name="s.png")
    assert find_missing([before, shot, after], NOW) == []


def test_scan_is_not_missing():
    t0 = datetime(2024, 6, 1, 12, 0, 0)
    before = photo_at(t0 - timedelta(minutes=2), *SF, name="a.jpg")
    after = photo_at(t0 + timedelta(minutes=2), *SF, name="c.jpg")
    scan = photo_at(t0, is_scan=True, name="scan.jpg")
    assert find_missing([before, scan, after], NOW) == []


def test_file_date_source_is_not_missing():
    t0 = datetime(2024, 6, 1, 12, 0, 0)
    before = photo_at(t0 - timedelta(minutes=2), *SF, name="a.jpg")
    after = photo_at(t0 + timedelta(minutes=2), *SF, name="c.jpg")
    filey = photo_at(t0, date_source="file", name="b.jpg")
    assert find_missing([before, filey, after], NOW) == []


def test_missing_between_disagreeing_neighbours_interpolates():
    t0 = datetime(2024, 6, 1, 12, 0, 0)
    before = photo_at(t0 - timedelta(minutes=3), 37.0, -122.0, name="a.jpg")
    gap = photo_at(t0, name="b.jpg")
    after = photo_at(t0 + timedelta(minutes=4), 38.0, -121.0, name="c.jpg")
    findings = find_missing([before, gap, after], NOW)
    assert len(findings) == 1
    f = findings[0]
    assert f.confidence == 0.55
    # linear interpolation by time: 3 min before, 4 min after -> 3/7 of the way
    w = 3 / 7
    assert abs(f.proposed["lat"] - round(37.0 + w * 1.0, 6)) < 1e-6
    assert abs(f.proposed["lon"] - round(-122.0 + w * 1.0, 6)) < 1e-6


def test_missing_with_one_near_neighbour():
    t0 = datetime(2024, 6, 1, 12, 0, 0)
    before = photo_at(t0 - timedelta(minutes=5), *SF, name="a.jpg")
    gap = photo_at(t0, name="b.jpg")
    findings = find_missing([before, gap], NOW)
    assert len(findings) == 1
    assert findings[0].confidence == 0.7


# --------------------------------------------------------------------------
# location_outlier
# --------------------------------------------------------------------------

def test_paris_photo_among_sf_photos_is_an_outlier():
    t0 = datetime(2024, 6, 1, 12, 0, 0)
    assets = [
        photo_at(t0, *SF, name="1.jpg"),
        photo_at(t0 + timedelta(minutes=5), *SF, name="2.jpg"),
        photo_at(t0 + timedelta(minutes=10), *PARIS, name="3.jpg"),
        photo_at(t0 + timedelta(minutes=15), *SF, name="4.jpg"),
        photo_at(t0 + timedelta(minutes=20), *SF, name="5.jpg"),
    ]
    findings = find_outliers(assets, NOW)
    assert len(findings) == 1
    f = findings[0]
    assert f.issue == "location_outlier"
    assert f.asset_id == "3.jpg"
    assert f.proposed["lat"] == round(SF[0], 6)
    assert f.proposed["lon"] == round(SF[1], 6)
    assert f.confidence == 0.9
    assert "km/h" in f.evidence


def test_real_flight_is_not_an_outlier():
    t0 = datetime(2024, 6, 1, 12, 0, 0)
    assets = [
        photo_at(t0, *SF, name="1.jpg"),
        photo_at(t0 + timedelta(hours=11), *PARIS, name="2.jpg"),
        photo_at(t0 + timedelta(hours=11, minutes=5), *PARIS, name="3.jpg"),
    ]
    assert find_outliers(assets, NOW) == []


def test_road_trip_is_not_an_outlier():
    # 20 km in 30-minute steps: a steady 40 km/h, not impossible travel
    t0 = datetime(2024, 6, 1, 12, 0, 0)
    assets = []
    lat = 37.0
    for i in range(6):
        assets.append(photo_at(t0 + timedelta(minutes=30 * i), lat, -122.0,
                               name=f"{i}.jpg"))
        lat += 20 / 111.0  # 20 km north
    assert find_outliers(assets, NOW) == []


def test_two_consecutive_far_photos_do_not_crash():
    t0 = datetime(2024, 6, 1, 12, 0, 0)
    assets = [
        photo_at(t0 - timedelta(minutes=5), *SF, name="1.jpg"),
        photo_at(t0, *PARIS, name="2.jpg"),
        photo_at(t0 + timedelta(seconds=1), *PARIS, name="3.jpg"),
        photo_at(t0 + timedelta(minutes=5), *SF, name="4.jpg"),
    ]
    detect(assets, NOW)  # must not raise; findings not required here


# --------------------------------------------------------------------------
# performance
# --------------------------------------------------------------------------

def test_100k_assets_under_10s():
    t0 = datetime(2024, 6, 1, 12, 0, 0)
    assets = []
    for i in range(100_000):
        dt = t0 + timedelta(minutes=i)
        if i % 2 == 0:
            assets.append(photo_at(dt, lat=37.0 + (i % 100) / 1000,
                                   lon=-122.0 + (i % 100) / 1000,
                                   asset_id=f"a{i:06d}", name=f"a{i:06d}.jpg"))
        else:
            assets.append(photo_at(dt, asset_id=f"a{i:06d}", name=f"a{i:06d}.jpg"))
    started = time.monotonic()
    detect(assets, NOW)
    duration = time.monotonic() - started
    assert duration < 10.0, f"took {duration:.2f}s"