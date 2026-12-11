"""The per-photo date checks, driven by Asset records built in code."""

from datetime import datetime

import pytest

from photofix.asset import Asset
from photofix.detect import run_all
from photofix.detect_dates import check_dates

NOW = datetime(2026, 12, 1)


def _asset(**overrides) -> Asset:
    """A plain photo with a sane date, unless the test says otherwise."""

    base = dict(
        asset_id="a.jpg",
        path="/pics/a.jpg",
        filename="a.jpg",
        kind="photo",
        date="2011-07-04T03:12:09",
        date_source="exif",
    )
    base.update(overrides)
    return Asset(**base)


def _one(*assets, **kwargs) -> "object":
    findings = check_dates(list(assets), now=NOW)
    assert len(findings) == 1, [f.to_dict() for f in findings]
    return findings[0]


# --------------------------------------------------------------------------
# nothing wrong
# --------------------------------------------------------------------------


def test_consistent_photo_is_left_alone():
    asset = _asset(
        filename="IMG_20110704_031209.jpg",
        make="Canon",
        model="Canon PowerShot S95",
        exif_date="2011-07-04T03:12:09",
        tz_offset=-25200,
        gps_utc="2011-07-04T10:12:09",  # 03:12:09 local at -07:00
    )
    assert check_dates([asset], now=NOW) == []


def test_plain_photo_with_a_dumb_file_name_is_left_alone():
    asset = _asset(filename="IMG_1234.JPG", make="Canon", model="Canon PowerShot S95")
    assert check_dates([asset], now=NOW) == []


def test_no_assets_no_findings():
    assert check_dates([], now=NOW) == []


# --------------------------------------------------------------------------
# 1. date_implausible
# --------------------------------------------------------------------------


@pytest.mark.parametrize("year", [1970, 1980, 2000, 2001, 2002, 2004, 2005, 2010])
def test_clock_reset_defaults(year):
    asset = _asset(date=f"{year}-01-01T00:00:00")
    finding = _one(asset)
    assert finding.issue == "date_implausible"
    assert finding.confidence == 0.95
    assert finding.proposed is None
    assert f"{year}-01-01T00:00:00 is a clock-reset default" in finding.evidence


def test_clock_reset_default_allows_the_clock_to_have_run_a_while():
    finding = _one(_asset(date="1980-01-01T00:47:00"))
    assert finding.issue == "date_implausible"

    # ... but a real time of day on Jan 1 is somebody's actual photo.
    assert check_dates([_asset(date="1980-01-01T03:00:00")], now=NOW) == []


def test_clock_reset_default_proposes_the_file_name_datetime():
    asset = _asset(
        date="1970-01-01T00:00:00",
        filename="IMG_20110704_031209.jpg",
        tz_offset=-25200,
    )
    finding = _one(asset)
    assert finding.proposed == {"date": "2011-07-04T03:12:09-07:00"}
    assert finding.evidence.endswith("file name gives 2011-07-04T03:12:09")


def test_date_only_file_name_keeps_the_original_time_of_day():
    asset = _asset(date="1970-01-01T03:30:00", filename="2011-07-04.jpg")
    assert _one(asset).proposed == {"date": "2011-07-04T03:30:00"}


def test_date_before_1900():
    finding = _one(_asset(date="1899-05-01T12:00:00"))
    assert (finding.issue, finding.confidence) == ("date_implausible", 0.95)
    assert "before 1900" in finding.evidence


def test_date_in_the_future():
    finding = _one(_asset(date="2027-01-01T10:00:00"))
    assert (finding.issue, finding.confidence) == ("date_implausible", 0.95)
    assert "future" in finding.evidence


def test_slightly_ahead_is_not_the_future():
    assert check_dates([_asset(date="2026-12-01T23:59:00")], now=NOW) == []


def test_date_before_the_camera_existed():
    asset = _asset(make="Apple", model="iPhone 4S", date="2009-05-01T12:00:00")
    finding = _one(asset)
    assert (finding.issue, finding.confidence) == ("date_implausible", 0.9)
    assert "iPhone 4S" in finding.evidence and "2011" in finding.evidence

    same_camera_a_year_later = _asset(
        make="Apple", model="iPhone 4S", date="2011-06-01T12:00:00"
    )
    assert check_dates([same_camera_a_year_later], now=NOW) == []


def test_photo_from_an_unknown_camera_before_1995():
    asset = _asset(make="Canon", model="EOS Unknown", date="1993-08-04T10:00:00")
    finding = _one(asset)
    assert (finding.issue, finding.confidence) == ("date_implausible", 0.7)


def test_a_scan_of_a_1960_print_is_not_implausible():
    asset = _asset(
        filename="scan_0001.jpg",
        make="Epson",
        model="Perfection V600",
        date="1960-06-15T10:00:00",
        is_scan=True,
    )
    assert check_dates([asset], now=NOW) == []


def test_a_file_date_is_not_an_implausible_capture_date():
    # A modification time says nothing about the capture; rule 2 owns it.
    asset = _asset(date="1970-01-01T00:00:00", date_source="file")
    finding = _one(asset)
    assert finding.issue == "date_missing"


# --------------------------------------------------------------------------
# 2. date_missing
# --------------------------------------------------------------------------


def test_file_dated_photo_with_a_full_file_name():
    asset = _asset(filename="IMG_20110704_031209.jpg", date_source="file",
                   date="2019-02-03T04:05:06")
    finding = _one(asset)
    assert finding.issue == "date_missing"
    assert finding.confidence == 0.85
    assert finding.proposed == {"date": "2011-07-04T03:12:09"}
    assert "no capture date in metadata" in finding.evidence
    assert "modification time" in finding.evidence
    assert finding.evidence.endswith("file name says 2011-07-04T03:12:09")


def test_file_dated_photo_with_a_date_only_file_name():
    asset = _asset(filename="2011-07-04.jpg", date_source="file")
    finding = _one(asset)
    assert (finding.issue, finding.confidence) == ("date_missing", 0.75)
    assert finding.proposed == {"date": "2011-07-04T12:00:00"}


def test_asset_with_no_date_anywhere():
    asset = _asset(filename="IMG_1234.JPG", date=None, date_source="none")
    finding = _one(asset)
    assert (finding.issue, finding.confidence) == ("date_missing", 0.9)
    assert finding.proposed is None


def test_screenshot_date_is_low_confidence():
    asset = _asset(filename="Screenshot 2011-07-04 at 03.12.09.png",
                   date_source="file", is_screenshot=True)
    finding = _one(asset)
    assert (finding.issue, finding.confidence) == ("date_missing", 0.4)
    assert finding.proposed == {"date": "2011-07-04T03:12:09"}


def test_scan_date_is_low_confidence():
    asset = _asset(filename="Scan 2011-07-04 03.12.09.jpg", date_source="none",
                   date=None, is_scan=True)
    assert _one(asset).confidence == 0.4


def test_missing_date_proposed_carries_the_offset():
    asset = _asset(filename="IMG_20110704_031209.jpg", date_source="file",
                   tz_offset=-25200)
    assert _one(asset).proposed == {"date": "2011-07-04T03:12:09-07:00"}


# --------------------------------------------------------------------------
# 3. date_mismatch against the file name
# --------------------------------------------------------------------------


def test_file_name_time_disagrees():
    asset = _asset(filename="IMG_20110704_031209.jpg", date="2011-07-04T03:20:00")
    finding = _one(asset)
    assert finding.issue == "date_mismatch"
    assert finding.confidence == 0.8
    assert finding.proposed == {"date": "2011-07-04T03:12:09"}
    assert "file name says 2011-07-04T03:12:09" in finding.evidence


def test_file_name_off_by_whole_hours_is_probably_the_timezone():
    asset = _asset(filename="IMG_20110704_031209.jpg", date="2011-07-04T12:12:09")
    finding = _one(asset)
    assert (finding.issue, finding.confidence) == ("date_mismatch", 0.6)
    assert finding.proposed == {"date": "2011-07-04T03:12:09"}


def test_small_file_name_differences_are_noise():
    asset = _asset(filename="IMG_20110704_031209.jpg", date="2011-07-04T03:13:00")
    assert check_dates([asset], now=NOW) == []


def test_screenshots_are_checked_against_their_names_too():
    asset = _asset(
        filename="Screenshot 2011-07-04 at 03.12.09.png",
        date="2011-07-05T03:12:09",
        is_screenshot=True,
    )
    finding = _one(asset)
    assert (finding.issue, finding.confidence) == ("date_mismatch", 0.8)
    assert finding.proposed == {"date": "2011-07-04T03:12:09"}


def test_date_only_file_name_on_the_wrong_day():
    asset = _asset(filename="2011-07-06.jpg", date="2011-07-04T08:00:00")
    finding = _one(asset)
    assert (finding.issue, finding.confidence) == ("date_mismatch", 0.6)
    assert finding.proposed == {"date": "2011-07-06T08:00:00"}


def test_date_only_file_name_one_day_off_is_let_go():
    asset = _asset(filename="2011-07-05.jpg", date="2011-07-04T23:30:00")
    assert check_dates([asset], now=NOW) == []


def test_dumb_file_name_cannot_disagree():
    asset = _asset(filename="IMG_1234.JPG", date="2011-07-04T03:12:09")
    assert check_dates([asset], now=NOW) == []


# --------------------------------------------------------------------------
# 4. embedded EXIF versus what Photos shows
# --------------------------------------------------------------------------


def test_embedded_date_differs_from_the_shown_date():
    asset = _asset(date_source="photos", date="2011-07-04T03:12:09",
                   exif_date="2011-07-04T05:47:09", tz_offset=-25200)
    finding = _one(asset)
    assert (finding.issue, finding.confidence) == ("date_mismatch", 0.5)
    assert finding.proposed == {"date": "2011-07-04T05:47:09-07:00"}
    assert finding.evidence == (
        "embedded EXIF date 2011-07-04T05:47:09 differs from the date Photos "
        "shows 2011-07-04T03:12:09 (2h 35m apart); Photos may have been "
        "adjusted on purpose"
    )


def test_video_exif_date_is_the_conversion_date_not_the_capture():
    # Photos converted this AVI in 2014 and stamped that onto the file; the
    # shown date is still the holiday in 2009.
    asset = _asset(kind="video", filename="IMG_1234.MOV",
                   date_source="photos", date="2009-05-01T10:00:00",
                   exif_date="2014-02-11T18:30:00")
    assert check_dates([asset], now=NOW) == []


@pytest.mark.parametrize(
    "exif_date",
    [
        "2011-07-04T05:12:09",  # exactly 2h: a zone, not a moment
        "2011-07-03T13:11:09",  # -14h01m, a zone plus a minute
        "2011-07-04T03:26:09",  # 14m: within 120 s of a quarter-hour step
    ],
)
def test_timezone_shaped_exif_difference_is_not_a_mismatch(exif_date):
    asset = _asset(date_source="photos", date="2011-07-04T03:12:09",
                   exif_date=exif_date)
    assert check_dates([asset], now=NOW) == []


def test_a_zone_gap_of_up_to_twenty_six_hours_is_not_a_mismatch():
    """A real library: shot at +13:00, shown at -08:00, 21 h apart."""

    asset = _asset(filename="IMG_3921.HEIC", make="Apple", model="iPhone 11 Pro",
                   date_source="photos", date="2019-12-26T21:34:20",
                   exif_date="2019-12-27T18:34:20")
    assert check_dates([asset], now=NOW) == []


def test_a_gap_wider_than_any_two_timezones_is_a_mismatch():
    # +14:00 against -12:00 is the widest real zone gap, 26 h; 27 h is not a zone.
    asset = _asset(date_source="photos", date="2019-12-26T21:34:20",
                   exif_date="2019-12-28T00:34:20")
    finding = _one(asset)
    assert (finding.issue, finding.confidence) == ("date_mismatch", 0.5)
    assert "(27h apart)" in finding.evidence


def test_embedded_date_within_a_minute_is_agreement():
    asset = _asset(date_source="photos", date="2011-07-04T03:12:09",
                   exif_date="2011-07-04T03:12:59")
    assert check_dates([asset], now=NOW) == []


def test_exif_mode_does_not_compare_a_date_with_itself():
    asset = _asset(date_source="exif", date="2011-07-04T03:12:09",
                   exif_date="2011-07-04T05:12:09")
    assert check_dates([asset], now=NOW) == []


# --------------------------------------------------------------------------
# 5. GPS time versus local time
# --------------------------------------------------------------------------


def test_gps_time_disagrees_with_a_known_offset():
    asset = _asset(filename="IMG_1234.JPG", date="2011-07-04T03:12:09",
                   tz_offset=-25200, gps_utc="2011-07-04T19:12:09")
    finding = _one(asset)
    assert (finding.issue, finding.confidence) == ("date_mismatch", 0.75)
    assert finding.proposed == {"date": "2011-07-04T12:12:09-07:00"}
    assert finding.evidence == (
        "GPS time 2011-07-04T19:12:09Z implies 2011-07-04T12:12:09 local; "
        "photo says 2011-07-04T03:12:09"
    )


def test_gps_time_agrees_with_a_known_offset():
    asset = _asset(filename="IMG_1234.JPG", date="2011-07-04T03:12:09",
                   tz_offset=-25200, gps_utc="2011-07-04T10:12:09")
    assert check_dates([asset], now=NOW) == []


def test_whole_hour_apart_without_an_offset_is_only_a_timezone():
    asset = _asset(filename="IMG_1234.JPG", date="2011-07-04T03:12:09",
                   gps_utc="2011-07-03T20:12:09")  # exactly 7h behind
    assert check_dates([asset], now=NOW) == []


def test_gps_time_with_no_offset_and_a_strange_difference():
    asset = _asset(filename="IMG_1234.JPG", date="2011-07-04T03:12:09",
                   gps_utc="2011-07-03T18:05:09")  # 9h07m behind
    finding = _one(asset)
    assert (finding.issue, finding.confidence) == ("date_mismatch", 0.6)
    assert finding.proposed == {"date": "2011-07-04T03:05:09"}


def test_gps_time_further_apart_than_any_timezone():
    asset = _asset(filename="IMG_1234.JPG", date="2011-07-04T03:12:09",
                   gps_utc="2011-07-03T07:12:09")  # 20h behind, no offset known
    finding = _one(asset)
    assert (finding.issue, finding.confidence) == ("date_mismatch", 0.6)
    assert finding.proposed == {"date": "2011-07-03T21:12:09"}  # clamped to +14h


def test_videos_gps_time_is_not_trusted():
    asset = _asset(filename="VID_1234.mp4", kind="video", date_source="quicktime",
                   date="2011-07-04T03:12:09", tz_offset=-25200,
                   gps_utc="2011-07-04T19:12:09")
    assert check_dates([asset], now=NOW) == []


def test_screenshots_have_no_gps_to_trust():
    asset = _asset(filename="Screenshot 2011-07-04 at 03.12.09.png",
                   date="2011-07-04T03:12:09", is_screenshot=True,
                   gps_utc="2011-07-04T19:12:09")
    assert check_dates([asset], now=NOW) == []


# --------------------------------------------------------------------------
# ordering and wiring
# --------------------------------------------------------------------------


def test_only_the_first_matching_rule_reports():
    asset = _asset(
        date="1970-01-01T00:00:00",
        filename="IMG_20110704_031209.jpg",
        tz_offset=-25200,
        gps_utc="2011-07-04T19:12:09",  # also disagrees with the file name
    )
    findings = check_dates([asset], now=NOW)
    assert len(findings) == 1
    assert findings[0].issue == "date_implausible"


def test_file_name_beats_the_gps_for_the_same_asset():
    asset = _asset(filename="IMG_20110704_031209.jpg", date="2011-07-04T12:12:09",
                   gps_utc="2011-07-04T19:12:09")
    findings = check_dates([asset], now=NOW)
    assert len(findings) == 1
    assert "file name" in findings[0].evidence


def test_findings_carry_the_asset_and_current_values():
    asset = _asset(asset_id="sub/a.jpg", path="/pics/sub/a.jpg",
                   filename="IMG_20110704_031209.jpg", date="2011-07-04T12:12:09",
                   tz_offset=-25200, lat=37.0, lon=-122.0)
    finding = _one(asset)
    assert (finding.asset_id, finding.path) == ("sub/a.jpg", "/pics/sub/a.jpg")
    assert finding.category == "date"
    assert finding.current == {
        "date": "2011-07-04T12:12:09-07:00",
        "lat": 37.0,
        "lon": -122.0,
    }


def test_run_all_includes_the_date_checks():
    assets = [_asset(), _asset(asset_id="b.jpg", filename="IMG_1234.JPG",
                               date_source="none", date=None)]
    findings = run_all(assets)
    assert isinstance(findings, list)
    assert [f.asset_id for f in findings] == ["b.jpg"]
