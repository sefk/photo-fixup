"""Tests for the date detectors: date_missing, date_implausible, date_mismatch."""
from __future__ import annotations

import time
from datetime import datetime, timedelta

from photofix import detect_dates
from photofix.detect_dates import detect, find_shifted, infer_from_sequence, is_implausible_date
from photofix.model import Asset

NOW = datetime(2015, 6, 1, 12, 0, 0)
NOW_LATER = datetime(2022, 6, 1, 12, 0, 0)


def mk(name="IMG_0001.jpg", asset_id=None, date=None, tz_offset=None,
       date_source="exif", exif_date=None, gps_utc=None, lat=None, lon=None,
       make=None, model=None, is_scan=False, is_screenshot=False,
       file_mtime=None, kind="photo") -> Asset:
    asset_id = asset_id if asset_id is not None else name
    return Asset(
        asset_id=asset_id,
        path=f"/fake/{asset_id}",
        kind=kind,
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


def test_mismatch_exif_vs_shown_whole_hours_known_offset():
    # A 3 h difference is a whole number of hours: a time-zone interpretation,
    # not a wrong date, even with a known offset (T10 rule 4).
    a = mk(date=datetime(2015, 6, 1, 12, 0, 0), date_source="photos",
           exif_date=datetime(2015, 6, 1, 9, 0, 0), tz_offset=-25200)
    assert detect([a], NOW) == []


def test_mismatch_exif_rule4_video_is_skipped():
    # Videos' EXIF-timestamp string is often the import date: never a finding.
    a = mk(date=datetime(2015, 6, 1, 12, 0, 0), date_source="photos",
           exif_date=datetime(2015, 6, 1, 12, 7, 0), tz_offset=-25200,
           kind="video")
    assert detect([a], NOW) == []


def test_mismatch_exif_rule4_two_days_seven_minutes_is_a_finding():
    a = mk(date=datetime(2015, 6, 1, 12, 0, 0), date_source="photos",
           exif_date=datetime(2015, 5, 30, 12, 7, 0), tz_offset=-25200)
    findings = detect([a], NOW)
    assert len(findings) == 1
    f = findings[0]
    assert f.issue == "date_mismatch"
    assert f.confidence == 0.5
    assert f.proposed["date"] == "2015-05-30T12:07:00-07:00"


def test_mismatch_exif_vs_shown_ignores_unknown_offset_whole_hours():
    # No offset: Photos' date is UTC, EXIF is local; 7 h apart is expected.
    a = mk(date=datetime(2015, 6, 1, 16, 0, 0), date_source="photos",
           exif_date=datetime(2015, 6, 1, 9, 0, 0))
    assert detect([a], NOW) == []


def test_implausible_asset_gets_no_mismatch_finding():
    # Default 2000-01-01 date AND a conflicting file name: only one finding.
    a = mk(name="IMG_20110704_031209.jpg", date=datetime(2000, 1, 1, 0, 0, 0))
    findings = detect([a], NOW)
    assert len(findings) == 1
    assert findings[0].issue == "date_implausible"


def test_find_shifted_stub():
    assert find_shifted([], [], NOW) == []


def _library_run(count=5, base=datetime(2015, 5, 3, 12, 0, 0), date_source="photos"):
    """`count` photos whose shown date equals their EXIF date, offset -25200,
    and whose UTC time is 3 h after their GPS time."""
    out = []
    for i in range(count):
        d = base + timedelta(minutes=i)
        out.append(mk(name=f"IMG_0{i}.jpg", date=d, tz_offset=-25200,
                      date_source=date_source, exif_date=d,
                      # utc = d + 7 h, so GPS is 3 h before the shown UTC
                      gps_utc=d + timedelta(hours=4),
                      make="Canon", model="Canon PowerShot S95"))
    return out


def test_gps_library_photos_whole_hour_tz_error_no_finding():
    # date_source "photos", exif_date == date, offset -25200, GPS 3 h off a
    # whole hour: only Photos' offset label is wrong, the wall time is not.
    assert detect(_library_run(5), NOW) == []


def test_gps_folder_photos_same_numbers_still_date_shifted():
    findings = detect(_library_run(5, date_source="exif"), NOW)
    assert len(findings) == 5
    assert {f.issue for f in findings} == {"date_shifted"}


def test_gps_err_exactly_24h_is_the_gps_date_stamp_bug():
    # err = 24 h exactly: a non-zero whole number of days, not a wrong date.
    d = datetime(2015, 5, 3, 12, 0, 0)
    a = mk(date=d, tz_offset=-25200, date_source="photos", exif_date=d,
           gps_utc=d - timedelta(hours=17),  # utc = d + 7 h, err = 24 h
           make="Canon", model="Canon PowerShot S95")
    assert detect([a], NOW) == []


def test_model_ship_year_matches_only_on_word_boundaries():
    assert detect_dates._model_ship_year(mk(model="1.3 Megapixel")) is None
    assert detect_dates._model_ship_year(mk(model="Pixel 3")) == 2018
    assert detect_dates._model_ship_year(mk(model="iPhone 4S")) == 2011


# --------------------------------------------------------------------------
# date_shifted: signal A, GPS clock runs
# --------------------------------------------------------------------------

def _gps_run(count, base=datetime(2015, 5, 3, 12, 0, 0), err=3 * 3600,
             make="Canon", model="Canon PowerShot S95", prefix="IMG_000"):
    """`count` photos of one device, a minute apart, whose local clock (offset
    +02:00) is `err` s ahead of their GPS time."""
    out = []
    for i in range(count):
        d = base + timedelta(minutes=i)
        out.append(mk(name=f"{prefix}{i}.jpg", date=d, tz_offset=7200,
                      gps_utc=d - timedelta(seconds=7200 + err),
                      make=make, model=model))
    return out


def test_shifted_gps_run_of_four():
    run = _gps_run(4)
    findings = detect(run, NOW)
    assert len(findings) == 4
    assert {f.group for f in findings} == {"shift-gps-Canon PowerShot S95-20150503"}
    for i, f in enumerate(findings):
        assert f.issue == "date_shifted"
        assert f.confidence == 0.85
        assert f.asset_id == run[i].asset_id
        # 3 h earlier, the asset's own +02:00 offset kept
        assert f.proposed["date"] == f"2015-05-03T09:{i:02d}:00+02:00"
    assert findings[0].evidence == (
        "4 photos from Canon PowerShot S95 have clocks 3h 00m ahead of their GPS time")


def test_shifted_gps_run_of_two_is_left_for_mismatch():
    findings = detect(_gps_run(2), NOW)
    assert len(findings) == 2
    assert all(f.issue == "date_mismatch" for f in findings)
    assert all(f.group is None for f in findings)


def test_shifted_gps_runs_split_by_clock_change():
    # 3 photos 3 h ahead, then 3 more 9 h ahead: two runs, two groups.
    late = datetime(2015, 5, 4, 12, 0, 0)
    findings = detect(_gps_run(3) + _gps_run(3, base=late, err=9 * 3600), NOW)
    assert len(findings) == 6
    assert {f.group for f in findings} == {
        "shift-gps-Canon PowerShot S95-20150503",
        "shift-gps-Canon PowerShot S95-20150504",
    }


def test_shifted_gps_other_devices_are_separate_runs():
    nikon = _gps_run(3, make="NIKON", model="NIKON D750", prefix="NIK_0")
    findings = detect(_gps_run(2) + nikon, NOW)
    # only the NIKON run is long enough; the two Canon photos fall back to
    # find_mismatch rule 3
    assert {f.issue for f in findings} == {"date_shifted", "date_mismatch"}
    assert {f.group for f in findings if f.issue == "date_shifted"} == \
        {"shift-gps-NIKON D750-20150503"}


def test_shifted_gps_small_errors_are_ignored():
    # 90 s ahead of GPS is within tolerance: no run, nothing flagged.
    assert detect(_gps_run(4, err=90), NOW) == []


def test_shifted_accepts_a_prebuilt_sequence_index():
    assets = _gps_run(3)
    index = detect_dates.build_sequence_index(assets, NOW)
    assert find_shifted(assets, assets, NOW, index) != []
    assert index == detect_dates.build_sequence_index(assets, NOW)
    assert infer_from_sequence(assets[1], assets, index) == infer_from_sequence(assets[1], assets)


# --------------------------------------------------------------------------
# date_shifted: signal B, interleaving with a trusted device
# --------------------------------------------------------------------------

def _interleave(count=8, first=datetime(2015, 6, 1, 1, 5, 0), step=20 * 60,
                make="Canon", model="Canon PowerShot S95", prefix="IMG_000"):
    """`count` photos of `make`, `step` apart from `first`."""
    return [mk(name=f"{prefix}{i}.jpg", date=first + timedelta(seconds=i * step),
               make=make, model=model) for i in range(count)]


def _iphones(count=10, first=datetime(2015, 6, 1, 10, 0, 0), step=10 * 60):
    return [mk(name=f"iPhone {i}.jpg", date=first + timedelta(seconds=i * step),
               make="Apple", model="iPhone 4") for i in range(count)]


def test_shifted_interleaving_run_is_shifted_back():
    # 9 Canon photos, one every 10 min, 9 h behind the 10 iPhone photos:
    # interleaved once shifted. (8 Canon photos 20 min apart cannot work: the
    # 20-minute tolerance makes +8 h and +9 h tie, and the tie fails the
    # "second-best is much worse" condition, so nothing is flagged.)
    canon = _interleave(count=9, step=10 * 60)
    findings = detect(canon + _iphones(), NOW)
    assert len(findings) == 9
    assert {f.group for f in findings} == {"shift-interleave-Canon PowerShot S95-20150601"}
    for i, f in enumerate(findings):
        assert f.issue == "date_shifted"
        assert f.confidence == 0.7
        assert f.asset_id == canon[i].asset_id
        assert f.proposed["date"] == (datetime(2015, 6, 1, 10, 5)
                                      + timedelta(minutes=10 * i)).isoformat()
    assert findings[0].evidence == (
        "9 photos from Canon PowerShot S95 are 9h 00m behind: shifted 9h they "
        "interleave with 9 photos from Apple iPhone 4 (trusted clock)")


def test_shifted_unshifted_photos_are_not_flagged():
    # the Canon photos sit on the iPhone times already: nothing to shift
    assert detect(_interleave(first=datetime(2015, 6, 1, 10, 0), step=10 * 60)
                  + _iphones(), NOW) == []


def test_shifted_unknown_device_interleaving_is_not_flagged():
    # the same case as the positive one above, but the camera has no
    # make/model: "unknown" lumps different cameras together
    canon = [mk(name=f"IMG_000{i}.jpg",
                date=datetime(2015, 6, 1, 1, 5, 0) + timedelta(seconds=i * 600),
                make=None, model=None) for i in range(9)]
    assert detect(canon + _iphones(), NOW) == []


def test_shifted_isolated_day_is_not_flagged():
    # 8 Canon photos on a day with no trusted photos at all
    other_day = _interleave(first=datetime(2015, 6, 2, 1, 5, 0))
    assert detect(other_day + _iphones(), NOW) == []


def test_shifted_interleave_home_many_matching_shifts_is_not_flagged():
    # Phone photos every 15 min all day, a camera run at night: many hour
    # shifts land the camera run inside the phone's day, so no single shift
    # stands out -- that is a run at home, not a clock error.
    phones = [mk(name=f"iPhone {i}.jpg",
                 date=datetime(2015, 6, 1, 8, 0, 0) + timedelta(minutes=15 * i),
                 make="Apple", model="iPhone 4") for i in range(57)]
    canon = _interleave(count=8, first=datetime(2015, 6, 1, 1, 0, 0), step=600)
    assert detect(canon + phones, NOW_LATER) == []


def test_shifted_dense_burst_next_to_a_few_phone_photos_is_not_flagged():
    # 100 Canon photos 6 min apart (10 h) on one day; 8 iPhone photos spread
    # across the same span once the camera run is shifted +5 h. The dense
    # burst matches many run photos at that shift, but there are only 8
    # distinct partner photos, and interleaving needs many: nothing flagged.
    canon = _interleave(count=100, first=datetime(2015, 6, 1, 0, 0), step=6 * 60)
    phones = [mk(name=f"iPhone {i}.jpg",
                 date=datetime(2015, 6, 1, 5, 0, 0) + timedelta(seconds=i * 84 * 60),
                 make="Apple", model="iPhone 4") for i in range(8)]
    assert detect(canon + phones, NOW_LATER) == []


def test_shifted_burst_with_too_few_distinct_partners_is_not_flagged():
    # 20 Canon photos 3 min apart, 5 h behind 4 iPhone photos 15 min apart:
    # at +5 h every Canon photo is within 20 min of a phone photo (best_n 20),
    # but only 4 distinct phone photos are matched (< 5): nothing flagged.
    canon = _interleave(count=20, first=datetime(2015, 6, 1, 5, 0), step=3 * 60)
    phones = [mk(name=f"iPhone {i}.jpg",
                 date=datetime(2015, 6, 1, 10, 10) + timedelta(minutes=15 * i),
                 make="Apple", model="iPhone 4") for i in range(4)]
    assert detect(canon + phones, NOW_LATER) == []


def _two_phone_days():
    return (_iphones(first=datetime(2015, 6, 1, 10, 0, 0))
            + _iphones(first=datetime(2015, 6, 11, 10, 0, 0)))


def test_shifted_interleave_contradicting_shifts_of_one_device_are_dropped():
    # Two camera runs 10 days apart: one 9 h behind the phone runs, one 3 h
    # behind. A real clock error does not jump around like that: both dropped.
    run9 = _interleave(count=9, first=datetime(2015, 6, 1, 1, 5, 0), step=600,
                       prefix="IMG_1")
    run3 = _interleave(count=9, first=datetime(2015, 6, 11, 7, 5, 0), step=600,
                       prefix="IMG_2")
    findings = detect(run9 + run3 + _two_phone_days(), NOW_LATER)
    assert not [f for f in findings if f.issue == "date_shifted"]


def test_shifted_interleave_agreeing_shifts_of_one_device_are_kept():
    # Two camera runs 10 days apart, both 9 h behind the phone runs: a single
    # clock error, so both kept.
    run9 = _interleave(count=9, first=datetime(2015, 6, 1, 1, 5, 0), step=600,
                       prefix="IMG_1")
    run9b = _interleave(count=9, first=datetime(2015, 6, 11, 1, 5, 0), step=600,
                        prefix="IMG_2")
    findings = detect(run9 + run9b + _two_phone_days(), NOW_LATER)
    shifted = [f for f in findings if f.issue == "date_shifted"]
    assert len(shifted) == 18
    assert {f.group for f in shifted} == {
        "shift-interleave-Canon PowerShot S95-20150601",
        "shift-interleave-Canon PowerShot S95-20150611",
    }


def test_detect_20k_assets_is_fast():
    assets = []
    for i in range(20000):
        dated = i % 2 == 0
        assets.append(mk(
            name=f"IMG_{i:07d}.jpg",
            date=datetime(2015, 5, 1) + timedelta(minutes=i) if dated else None,
            date_source="exif" if dated else "file",
            make="Canon", model="Canon PowerShot S95",
        ))
    start = time.monotonic()
    findings = detect(assets, NOW)
    assert time.monotonic() - start < 10
    assert findings


# --------------------------------------------------------------------------
# date_shifted: signal C, sequence-number blocks
# --------------------------------------------------------------------------

def _seq_photos(count=20, base=datetime(2015, 5, 3, 10, 0, 0), early=(),
                exif_delta=timedelta(0), make="Canon", model="Canon PowerShot S95"):
    """IMG_0001..IMG_00NN of one camera, one minute apart from `base`, except
    the numbers in `early`, whose clock is 9 h slow."""
    out = []
    for i in range(count):
        n = i + 1
        d = base + timedelta(minutes=i)
        if n in early:
            d = d - timedelta(hours=9)
        out.append(mk(name=f"IMG_{n:04d}.jpg", date=d, make=make, model=model,
                      exif_date=d + exif_delta))
    return out


def test_shifted_sequence_block_is_shifted():
    findings = find_shifted(_seq_photos(early=(11, 12, 13)),
                            _seq_photos(early=(11, 12, 13)), NOW)
    assert len(findings) == 3
    assert {f.group for f in findings} == \
        {"shift-seq-Canon PowerShot S95-IMG_11"}
    for i, f in enumerate(findings):
        assert f.issue == "date_shifted"
        assert f.confidence == 0.7
        assert f.proposed["date"] == \
            (datetime(2015, 5, 3, 10, 10 + i)).isoformat()
    assert findings[0].evidence == (
        "IMG_0011.jpg..IMG_0013.jpg jump 9h 00m back from IMG_0010.jpg and "
        "forward again at IMG_0014.jpg")


def test_shifted_sequence_block_on_a_phone_is_ignored():
    # Signal C skips phone makes: the phone's IMG_ counter is reused by saved
    # or imported images, so a block looks like a clock shift but is not one.
    photos = _seq_photos(early=(11, 12, 13), make="Apple", model="iPhone 4S")
    assert [f for f in detect(photos, NOW) if f.issue == "date_shifted"] == []


def test_shifted_sequence_block_on_a_camera_is_still_flagged():
    # the same case with make="Canon": still a clock shift
    photos = _seq_photos(early=(11, 12, 13), make="Canon",
                         model="Canon PowerShot S95")
    findings = detect(photos, NOW)
    assert len([f for f in findings if f.issue == "date_shifted"]) == 3


def test_shifted_sequence_block_of_60_photos_is_not_a_block():
    # 60 consecutive shifted photos out of 130: too big for a clock shift.
    photos = _seq_photos(count=130, early=set(range(11, 71)))
    assert find_shifted(photos, photos, NOW) == []


def test_shifted_sequence_block_with_outer_neighbours_3_days_apart():
    # 0005..0008 look like a shifted block (the bounding gaps cancel), but the
    # photos just outside it are 3 days apart, so it is not one.
    base = datetime(2015, 5, 3, 10, 0, 0)
    span = timedelta(days=3)
    dates = [
        base,                                          # 0001
        base + timedelta(minutes=1),                     # 0002
        base + timedelta(minutes=2),                     # 0003
        base + timedelta(minutes=3),                     # 0004
        base - timedelta(hours=9),                       # 0005 back 9 h
        base - timedelta(hours=9) + span,                # 0006
        base - timedelta(hours=9) + span + timedelta(minutes=1),  # 0007
        base - timedelta(hours=9) + span + timedelta(minutes=2),  # 0008
        base + span + timedelta(minutes=2),              # 0009 back up 9 h
        base + span + timedelta(minutes=3),              # 0010
    ]
    photos = [mk(name=f"IMG_{n:04d}.jpg", date=d, make="Canon",
                 model="Canon PowerShot S95")
              for n, d in enumerate(dates, start=1)]
    assert find_shifted(photos, photos, NOW) == []


def test_shifted_sequence_single_jump_is_not_a_block():
    # the camera simply carried on into the next day: one jump, no way back
    photos = _seq_photos()
    for i in range(10, 20):
        photos[i] = mk(name=f"IMG_{i + 1:04d}.jpg",
                       date=datetime(2015, 5, 4, 10, 0) + timedelta(minutes=i - 10),
                       make="Canon", model="Canon PowerShot S95")
    assert find_shifted(photos, photos, NOW) == []


def test_shifted_sequence_assets_get_no_mismatch():
    # every photo's embedded EXIF date is an hour off the shown date, so all 20
    # would trip find_mismatch rule 4; the 3 shifted ones must not.
    findings = detect(_seq_photos(early=(11, 12, 13), exif_delta=timedelta(hours=1)), NOW)
    shifted = {f.asset_id for f in findings if f.issue == "date_shifted"}
    assert len(shifted) == 3
    assert not ({f.asset_id for f in findings if f.issue == "date_mismatch"} & shifted)


def test_detect_20k_assets_across_three_devices_is_fast():
    devices = (("Canon", "Canon PowerShot S95", "IMG_"),
               ("NIKON", "NIKON D750", "NIK_"),
               ("Sony", "ILCE-7M3", "SLV_"))
    assets = []
    for i in range(20000):
        make, model, prefix = devices[i % 3]
        assets.append(mk(name=f"{prefix}{i // 3:07d}.jpg",
                         date=datetime(2015, 5, 1) + timedelta(minutes=i),
                         make=make, model=model))
    start = time.monotonic()
    findings = detect(assets, NOW)
    assert time.monotonic() - start < 10


def test_library_phone_gps_disagreement_is_not_a_finding():
    # Library phone photos: a stale GPS stamp, not a wrong clock.
    base = datetime(2014, 6, 1, 10, 0, 0)
    assets = [mk(name=f"IMG_{i:04d}.JPG", date=base + timedelta(minutes=i),
                 tz_offset=-25200, date_source="photos",
                 exif_date=base + timedelta(minutes=i), make="Apple",
                 model="iPhone 5",
                 gps_utc=base + timedelta(minutes=i, hours=7) - timedelta(hours=3, minutes=48),
                 lat=37.4, lon=-122.1)
              for i in range(5)]
    assert [f for f in detect(assets, NOW_LATER) if f.category == "date"] == []
