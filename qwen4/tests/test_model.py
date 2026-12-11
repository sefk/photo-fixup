from datetime import datetime, timedelta

import pytest

from photofix.model import (
    Asset,
    Finding,
    current_of,
    haversine_km,
    iso,
    parse_exif_datetime,
    parse_offset,
)


def make_asset(**kw):
    defaults = dict(
        asset_id="a1",
        path="/photos/a1.jpg",
        kind="photo",
        filename="a1.jpg",
        date=None,
        tz_offset=None,
        date_source="exif",
        exif_date=None,
        gps_utc=None,
        lat=None,
        lon=None,
        make=None,
        model=None,
    )
    defaults.update(kw)
    return Asset(**defaults)


# --- Asset.device ------------------------------------------------------


def test_device_make_model():
    a = make_asset(make="Canon", model="PowerShot S95")
    assert a.device == "Canon PowerShot S95"


def test_device_dedupes_duplicated_make_prefix():
    a = make_asset(make="Canon", model="Canon PowerShot S95")
    assert a.device == "Canon PowerShot S95"


def test_device_strips_whitespace():
    a = make_asset(make=" Apple ", model=" iPhone ")
    assert a.device == "Apple iPhone"


def test_device_unknown_when_both_missing():
    assert make_asset().device == "unknown"


def test_device_single_part():
    assert make_asset(make="Canon").device == "Canon"
    assert make_asset(model="PowerShot S95").device == "PowerShot S95"


# --- Asset.utc ---------------------------------------------------------


def test_utc_subtracts_offset():
    a = make_asset(date=datetime(2011, 7, 4, 3, 12, 9), tz_offset=-25200)
    assert a.utc == datetime(2011, 7, 4, 10, 12, 9)


def test_utc_none_when_date_missing():
    assert make_asset(tz_offset=-25200).utc is None


def test_utc_none_when_offset_missing():
    assert make_asset(date=datetime(2011, 7, 4, 3, 12, 9)).utc is None


# --- Asset round trip --------------------------------------------------


def test_asset_round_trip():
    a = make_asset(
        date=datetime(2011, 7, 4, 3, 12, 9),
        tz_offset=-25200,
        exif_date=datetime(2011, 7, 4, 3, 12, 9),
        gps_utc=datetime(2011, 7, 4, 10, 12, 9),
        file_mtime=datetime(2020, 1, 2, 3, 4, 5),
        lat=37.5,
        lon=-122.3,
        make="Canon",
        model="PowerShot S95",
        extra={"note": "hi", "n": 3},
    )
    b = Asset.from_dict(a.to_dict())
    assert b == a


def test_asset_to_dict_datetimes_are_iso_strings():
    a = make_asset(date=datetime(2011, 7, 4, 3, 12, 9))
    d = a.to_dict()
    assert d["date"] == "2011-07-04T03:12:09"
    assert d["exif_date"] is None


# --- Finding -------------------------------------------------------------


def _finding(**kw):
    defaults = dict(
        asset_id="a1",
        path="/photos/a1.jpg",
        category="date",
        issue="date_missing",
        current={"date": None, "lat": None, "lon": None},
        proposed=None,
        confidence=0.5,
        evidence="because",
    )
    defaults.update(kw)
    return Finding(**defaults)


def test_finding_to_dict_key_order():
    f = _finding(group="g1")
    d = f.to_dict()
    assert list(d.keys()) == [
        "id", "asset_id", "path", "category", "issue",
        "current", "proposed", "confidence", "evidence", "group",
    ]


def test_finding_round_trip():
    f = _finding(group="g1", id="f-x")
    g = Finding.from_dict(f.to_dict())
    assert g == f


# --- iso ----------------------------------------------------------------


def test_iso_none():
    assert iso(None, None) is None
    assert iso(None, 3600) is None


def test_iso_no_offset():
    assert iso(datetime(2011, 7, 4, 3, 12, 9), None) == "2011-07-04T03:12:09"


def test_iso_negative_offset():
    assert iso(datetime(2011, 7, 4, 3, 12, 9), -25200) == "2011-07-04T03:12:09-07:00"


def test_iso_positive_offset():
    assert iso(datetime(2011, 7, 4, 3, 12, 9), 19800) == "2011-07-04T03:12:09+05:30"


def test_iso_zero_offset():
    assert iso(datetime(2011, 7, 4, 3, 12, 9), 0) == "2011-07-04T03:12:09+00:00"


def test_iso_drops_microseconds():
    assert iso(datetime(2011, 7, 4, 3, 12, 9, 123456), None) == "2011-07-04T03:12:09"


# --- current_of ---------------------------------------------------------


def test_current_of():
    a = make_asset(date=datetime(2011, 7, 4, 3, 12, 9), tz_offset=-25200, lat=1.0, lon=2.0)
    assert current_of(a) == {
        "date": "2011-07-04T03:12:09-07:00",
        "lat": 1.0,
        "lon": 2.0,
    }


def test_current_of_empty():
    assert current_of(make_asset()) == {"date": None, "lat": None, "lon": None}


# --- haversine_km -------------------------------------------------------


def test_haversine_zero():
    assert haversine_km(37.0, -122.0, 37.0, -122.0) == 0.0


def test_haversine_known_distance():
    # London (51.5074, -012) -> Paris (48.8567, 2.3522): ~343 km great circle
    d = haversine_km(51.5074, -0.1278, 48.8567, 2.3522)
    assert 330 < d < 355


def test_haversine_symmetry():
    assert haversine_km(10.0, 20.0, -30.0, 40.0) == pytest.approx(
        haversine_km(-30.0, 40.0, 10.0, 20.0)
    )


# --- parse_exif_datetime ------------------------------------------------


def test_parse_exif_datetime_basic():
    assert parse_exif_datetime("2011:07:04 03:12:09") == datetime(2011, 7, 4, 3, 12, 9)


def test_parse_exif_datetime_subseconds():
    assert parse_exif_datetime("2011:07:04 03:12:09.123") == datetime(2011, 7, 4, 3, 12, 9, 123000)


def test_parse_exif_datetime_offset_ignored():
    assert parse_exif_datetime("2011:07:04 03:12:09+02:00") == datetime(2011, 7, 4, 3, 12, 9)


def test_parse_exif_datetime_z_ignored():
    assert parse_exif_datetime("2011:07:04 03:12:09Z") == datetime(2011, 7, 4, 3, 12, 9)


def test_parse_exif_datetime_rejects_bad():
    assert parse_exif_datetime("") is None
    assert parse_exif_datetime(None) is None
    assert parse_exif_datetime("0000:00:00 00:00:00") is None
    assert parse_exif_datetime("garbage") is None
    assert parse_exif_datetime("2011:13:04 03:12:09") is None


# --- parse_offset -------------------------------------------------------


def test_parse_offset_positive():
    assert parse_offset("+02:00") == 7200


def test_parse_offset_negative():
    assert parse_offset("-07:00") == -25200


def test_parse_offset_z():
    assert parse_offset("Z") == 0


def test_parse_offset_junk():
    assert parse_offset("") is None
    assert parse_offset(None) is None
    assert parse_offset("nope") is None
