"""Tests for the date detectors: date_missing, date_implausible, date_mismatch."""
from __future__ import annotations

from datetime import datetime

from photofix import detect_dates
from photofix.detect_dates import detect, find_shifted, infer_from_sequence, is_implausible_date
from photofix.model import Asset

NOW = datetime(2015, 6, 1, 12, 0, 0)
NOW_LATER = datetime(2022, 6, 1, 12, 0, 0)


def mk(name="IMG_0001.jpg", asset_id=None, date=None, tz_offset=None,
       date_source="exif", exif_date=None, gps_utc=None, lat=None, lon=None,
       make=None, model=None, is_scan=False, is_screenshot=False,
       file_mtime=None) -> Asset:
    asset_id = asset_id if asset_id is not None else name
    return Asset(
        asset_id=asset_id,
        path=f"/fake/{asset_id}",
        kind="photo",
        filename=name,
        date=date,
        tz_offset=tz_offset,
        date_source=date_source,
        exif_date=exif_date,
        gps_utc=gps_utc,
        lat=lat,
        lon=lon,
        make=make,
        model=model,
        is_screenshot=is_screenshot,
        is_scan=is_scan,
        file_mtime=file_mtime,
    )


# --------------------------------------------------------------------------
# date_implausible
# --------------------------------------------------------------------------

def test_epoch_default_is_implausible():
    a = mk(date=datetime(1970, 1, 1, 0, 0, 0))
    findings = detect([a], NOW)
    assert len(findings) == 1
    assert findings[0].issue == "date_implausible"


def test_firmware_default_2000_is_implausible():
    a = mk(date=datetime(2000, 1, 1, 13, 22, 0))
    findings = detect([a], NOW)
    assert len(findings) == 1
    assert findings[0].issue == "date_implausible"


def test_future_date_is_implausible():
    a = mk(date=datetime(2016, 6, 1, 0, 0, 0))
    findings = detect([a], NOW)
    assert len(findings) == 1
    assert findings[0].issue == "date_implausible"


def test_model_year_rule():
    a = mk(date=datetime(2012, 6, 1, 10, 0, 0), model="iPhone 6")
    findings = detect([a], NOW)
    assert len(findings) == 1
    assert findings[0].issue == "date_implausible"
    assert "2014" in findings[0].evidence


def test_iphone_4s_in_2011_is_fine():
    # "iPhone 4S" shipped 2011: longest-key-first must not match "iPhone 4".
    a = mk(date=datetime(2011, 6, 1, 10, 0, 0), model="iPhone 4S")
    assert detect([a], NOW) == []
    assert is_implausible_date(a, NOW) is None


def test_iphone_xs_in_2018_is_fine():
    # "iPhone X" must not match "iPhone XS"/"iPhone XR".
    a = mk(date=datetime(2018, 6, 1, 10, 0, 0), model="iPhone XS")
    assert detect([a], NOW_LATER) == []


def test_normal_2015_photo_is_fine():
    a = mk(date=datetime(2015, 5, 3, 10, 0, 0), make="Canon", model="Canon PowerShot S95")
    assert detect([a], NOW) == []


def test_scan_dated_1965_is_not_flagged():
    a = mk(date=datetime(1965, 6, 1, 10, 0, 0), is_scan=True)
    assert detect([a], NOW) == []


def test_implausible_proposal_from_filename():
    a = mk(name="IMG_20110704_031209.jpg", date=datetime(2000, 1, 1, 0, 0, 0))
    findings = detect([a], NOW)
    assert len(findings) == 1
    assert findings[0].issue == "date_implausible"
    assert findings[0].proposed["date"] == "2011-07-04T03:12:09"


def test_implausible_proposal_from_sequence_neighbours():
    seq = [
        mk(name="IMG_0100.jpg", date=datetime(2015, 6, 1, 10, 0, 0)),
        mk(name="IMG_0101.jpg", date=datetime(2000, 1, 1, 0, 0, 0)),
        mk(name="IMG_0102.jpg", date=datetime(2015, 6, 1, 10, 2, 0)),
    ]
    findings = detect(seq, NOW)
    assert len(findings) == 1
    assert findings[0].asset_id == "IMG_0101.jpg"
    assert findings[0].issue == "date_implausible"
    assert findings[0].proposed["date"] == "2015-06-01T10:01:00"


def test_infer_from_sequence_none_when_neighbours_far_apart():
    seq = [
        mk(name="IMG_0100.jpg", date=datetime(2015, 6, 1, 10, 0, 0)),
        mk(name="IMG_0101.jpg", date=datetime(2000, 1, 1, 0, 0, 0)),
        mk(name="IMG_0102.jpg", date=datetime(2014, 6, 1, 10, 2, 0)),
    ]
    assert infer_from_sequence(seq[1], seq) is None


# --------------------------------------------------------------------------
# date_missing
# --------------------------------------------------------------------------

def test_missing_with_filename_time():
    a = mk(name="IMG_20110704_031209.jpg", date=datetime(2020, 1, 1, 8, 0, 0),
           date_source="file")
    findings = detect([a], NOW)
    assert len(findings) == 1
    f = findings[0]
    assert f.issue == "date_missing"
    assert f.proposed["date"] == "2011-07-04T03:12:09"
    assert f.confidence == 0.85
    assert "IMG_20110704_031209.jpg" in f.evidence


def test_missing_with_date_only_filename():
    a = mk(name="IMG_20110704.jpg", date=datetime(2020, 1, 1, 8, 0, 0),
           date_source="file")
    findings = detect([a], NOW)
    assert len(findings) == 1
    assert findings[0].issue == "date_missing"
    assert findings[0].proposed["date"] == "2011-07-04T12:00:00"
    assert findings[0].confidence == 0.7


def test_missing_with_sequence_neighbours():
    seq = [
        mk(name="IMG_0100.jpg", date=datetime(2015, 6, 1, 10, 0, 0)),
        mk(name="IMG_0101.jpg", date=None, date_source="file"),
        mk(name="IMG_0102.jpg", date=datetime(2015, 6, 1, 10, 2, 0)),
    ]
    findings = detect(seq, NOW)
    assert len(findings) == 1
    f = findings[0]
    assert f.issue == "date_missing"
    assert f.proposed["date"] == "2015-06-01T10:01:00"
    assert f.confidence == 0.7
    assert "IMG_0100.jpg" in f.evidence and "IMG_0102.jpg" in f.evidence


def test_missing_with_nothing_proposed_none():
    a = mk(name="nodate.jpg", date=datetime(2011, 7, 5, 8, 0, 0), date_source="file")
    findings = detect([a], NOW)
    assert len(findings) == 1
    f = findings[0]
    assert f.issue == "date_missing"
    assert f.proposed is None
    assert f.confidence == 0.6
    assert "file modification time" in f.evidence


def test_screenshot_counts_like_any_asset():
    a = mk(name="Screenshot 2011-07-04 at 03.12.09.png",
           date=datetime(2020, 1, 1, 8, 0, 0), date_source="file",
           is_screenshot=True)
    findings = detect([a], NOW)
    assert len(findings) == 1
    assert findings[0].issue == "date_missing"


# --------------------------------------------------------------------------
# date_mismatch
# --------------------------------------------------------------------------

def test_mismatch_filename_time_whole_hours_mentions_timezone():
    a = mk(name="IMG_20110704_031209.jpg", date=datetime(2011, 7, 4, 6, 12, 9))
    findings = detect([a], NOW)
    assert len(findings) == 1
    f = findings[0]
    assert f.issue == "date_mismatch"
    assert f.proposed["date"] == "2011-07-04T03:12:09"
    assert f.confidence == 0.8
    assert "time-zone" in f.evidence


def test_mismatch_filename_off_by_30s_no_finding():
    a = mk(name="IMG_20110704_031209.jpg", date=datetime(2011, 7, 4, 3, 12, 39))
    assert detect([a], NOW) == []


def test_mismatch_whatsapp_name_one_day_off_no_finding():
    a = mk(name="IMG-20210301-WA0001.jpg", date=datetime(2021, 3, 2, 10, 30, 0))
    assert detect([a], NOW_LATER) == []


def test_mismatch_whatsapp_name_ten_days_off_finding():
    a = mk(name="IMG-20210301-WA0001.jpg", date=datetime(2021, 3, 11, 10, 30, 0))
    findings = detect([a], NOW_LATER)
    assert len(findings) == 1
    f = findings[0]
    assert f.issue == "date_mismatch"
    assert f.proposed["date"] == "2021-03-01T10:30:00"
    assert f.confidence == 0.6


def test_mismatch_gps_known_offset_two_hours_off():
    a = mk(date=datetime(2015, 6, 1, 12, 0, 0), tz_offset=7200,
           gps_utc=datetime(2015, 6, 1, 8, 0, 0))
    findings = detect([a], NOW)
    assert len(findings) == 1
    f = findings[0]
    assert f.issue == "date_mismatch"
    assert f.confidence == 0.7
    assert f.proposed["date"] == "2015-06-01T10:00:00+02:00"


def test_mismatch_gps_unknown_offset_consistent_no_finding():
    # delta = 2 h: a multiple of 15 min, under 14 h, no longitude -> consistent.
    a = mk(date=datetime(2015, 6, 1, 12, 0, 0), tz_offset=None,
           gps_utc=datetime(2015, 6, 1, 10, 0, 0))
    assert detect([a], NOW) == []


def test_mismatch_gps_unknown_offset_7h23m_finding():
    a = mk(date=datetime(2015, 6, 1, 12, 0, 0), tz_offset=None,
           gps_utc=datetime(2015, 6, 1, 4, 37, 0))
    findings = detect([a], NOW)
    assert len(findings) == 1
    f = findings[0]
    assert f.issue == "date_mismatch"
    assert f.confidence == 0.55
    # nearest 15-min multiple of 7 h 23 min is 7 h 30 min
    assert f.proposed["date"] == "2015-06-01T12:07:00"


def test_mismatch_gps_before_2000_skipped():
    a = mk(date=datetime(2015, 6, 1, 12, 0, 0), tz_offset=None,
           gps_utc=datetime(1999, 1, 1, 4, 37, 0))
    assert detect([a], NOW) == []


def test_mismatch_exif_vs_shown():
    a = mk(date=datetime(2015, 6, 1, 12, 0, 0), date_source="photos",
           exif_date=datetime(2015, 6, 1, 9, 0, 0))
    findings = detect([a], NOW)
    assert len(findings) == 1
    f = findings[0]
    assert f.issue == "date_mismatch"
    assert f.confidence == 0.5
    assert f.proposed["date"] == "2015-06-01T09:00:00"


def test_implausible_asset_gets_no_mismatch_finding():
    # Default 2000-01-01 date AND a conflicting file name: only one finding.
    a = mk(name="IMG_20110704_031209.jpg", date=datetime(2000, 1, 1, 0, 0, 0))
    findings = detect([a], NOW)
    assert len(findings) == 1
    assert findings[0].issue == "date_implausible"


def test_find_shifted_stub():
    assert find_shifted([], [], NOW) == []