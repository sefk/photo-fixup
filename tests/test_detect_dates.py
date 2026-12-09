from datetime import datetime, timezone

from photofix.detect.dates import detect
from photofix.model import Asset

NOW = datetime(2026, 12, 8, 12, 0, 0)
IPHONE = {"make": "Apple", "model": "iPhone 7"}
CANON = {"make": "Canon", "model": "Canon PowerShot A400"}   # not in the release table
FUJI = {"make": "FUJIFILM", "model": "FinePix A370"}
IPHONE4S = {"make": "Apple", "model": "iPhone 4S"}


def mk(filename, date, **kw):
    kw.setdefault("date_from_metadata", True)
    return Asset(asset_id=filename, path=f"/p/{filename}", filename=filename, date=date, **kw)


def run(assets):
    return detect(assets, NOW)


def one(assets, issue=None):
    fs = run(assets)
    assert len(fs) == 1, [f.to_dict() for f in fs]
    if issue:
        assert fs[0].issue == issue
    return fs[0]


def utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


# ---- clean data stays silent ----

def test_clean_assets_are_silent():
    assets = [
        mk("IMG_0001.JPG", datetime(2017, 7, 4, 10, 0, 0), **IPHONE),
        mk("IMG_0002.JPG", datetime(2017, 7, 4, 10, 5, 0), **IPHONE),
        mk("IMG_20170704_101500.jpg", datetime(2017, 7, 4, 10, 15, 1), **IPHONE),
        mk("DSC_0100.JPG", datetime(2012, 3, 3, 9, 0, 0), make="NIKON", model="NIKON D5000"),
        mk("clip.mov", datetime(2018, 1, 1, 8, 0, 0), kind="video"),
    ]
    assert run(assets) == []


def test_phone_photo_with_correct_gps_and_offset_is_silent():
    a = mk("IMG_0001.JPG", datetime(2019, 6, 1, 14, 30, 5), tz_offset=-7 * 3600,
           gps_datetime=utc(2019, 6, 1, 21, 30, 2), **IPHONE)
    assert run([a]) == []


def test_phone_photo_with_gps_and_unknown_offset_is_silent_for_whole_hours():
    a = mk("IMG_0001.JPG", datetime(2019, 6, 1, 14, 30, 5),
           gps_datetime=utc(2019, 6, 1, 21, 30, 2), **IPHONE)
    assert run([a]) == []
    half = mk("IMG_0002.JPG", datetime(2019, 6, 1, 3, 0, 0),
              gps_datetime=utc(2019, 5, 31, 21, 30, 0), **IPHONE)   # +5:30
    assert run([half]) == []


def test_one_finding_per_asset_and_stable_ids():
    a = mk("IMG_20170704_101500.jpg", datetime(1970, 1, 1, 0, 0, 5), exif_date=datetime(2020, 1, 1),
           gps_datetime=utc(2000, 1, 1))
    f1, f2 = run([a]), run([a])
    assert len(f1) == 1
    assert f1[0].id == f2[0].id
    assert f1[0].category == "date"


# ---- implausible ----

def test_epoch_date_with_filename_date():
    f = one([mk("IMG_20170704_101500.jpg", datetime(1970, 1, 1, 0, 0, 3))], "date_implausible")
    assert f.proposed == {"date": "2017-07-04T10:15:00"}
    assert f.confidence == 0.85
    assert "1970-01-01 00:00:03" in f.evidence and "2017-07-04 10:15:00" in f.evidence
    assert f.current["date"] == "1970-01-01T00:00:03"


def test_filename_date_proposal_uses_known_offset():
    a = mk("IMG_20170704_101500.jpg", datetime(1980, 1, 1), tz_offset=-7 * 3600)
    assert one([a]).proposed == {"date": "2017-07-04T10:15:00-07:00"}


def test_day_precision_filename_gets_noon_and_lower_confidence():
    f = one([mk("IMG-20170704-WA0001.jpg", datetime(1970, 1, 1))], "date_implausible")
    assert f.proposed == {"date": "2017-07-04T12:00:00"}
    assert f.confidence == 0.6


def test_year_before_1990_without_hints_proposes_null():
    f = one([mk("IMG_0001.JPG", datetime(1985, 5, 5, 5, 5, 5), **IPHONE)], "date_implausible")
    assert f.proposed is None
    assert f.confidence == 0.9
    assert "1985-05-05 05:05:05" in f.evidence


def test_firmware_default_with_distant_neighbours():
    bad = mk("DSC_0001.JPG", datetime(2005, 1, 1, 0, 3, 0), **CANON)
    good = mk("DSC_0900.JPG", datetime(2011, 8, 1, 12, 0, 0), **CANON)
    fs = run([bad, good])
    assert [f.asset_id for f in fs] == ["DSC_0001.JPG"]
    assert fs[0].issue == "date_implausible"
    assert "2005-01-01" in fs[0].evidence


def test_default_date_spared_when_camera_has_photos_that_year():
    bad = mk("DSC_0001.JPG", datetime(2005, 1, 1, 0, 3, 0), **CANON)
    near = mk("DSC_0002.JPG", datetime(2005, 3, 1, 12, 0, 0), **CANON)
    assert run([bad, near]) == []


def test_default_date_is_judged_per_camera():
    bad = mk("DSC_0001.JPG", datetime(2005, 1, 1, 0, 3, 0), **CANON)
    other = mk("IMG_0001.JPG", datetime(2005, 3, 1, 12, 0, 0), **FUJI)
    assert [f.asset_id for f in run([bad, other])] == ["DSC_0001.JPG"]


def test_2010_default_needs_midnight_minutes():
    a = mk("DSC_0001.JPG", datetime(2010, 1, 1, 15, 30, 0), **CANON)
    assert run([a]) == []
    b = mk("DSC_0002.JPG", datetime(2010, 1, 1, 0, 4, 0), **CANON)
    assert one([b], "date_implausible")


def test_default_run_gets_group():
    a = mk("DSC_0001.JPG", datetime(2000, 1, 1, 0, 1, 0), **CANON)
    b = mk("DSC_0002.JPG", datetime(2000, 1, 1, 0, 9, 0), **CANON)
    c = mk("DSC_0003.JPG", datetime(2012, 6, 1, 9, 0, 0), **CANON)
    d = mk("IMG_0001.JPG", datetime(2000, 1, 1, 0, 2, 0), **FUJI)
    by_id = {f.asset_id: f for f in run([a, b, c, d])}
    assert set(by_id) == {"DSC_0001.JPG", "DSC_0002.JPG", "IMG_0001.JPG"}
    assert by_id["DSC_0001.JPG"].group == "implausible-Canon Canon PowerShot A400-2000-01-01"
    assert by_id["DSC_0002.JPG"].group == by_id["DSC_0001.JPG"].group
    assert by_id["IMG_0001.JPG"].group is None     # alone in its camera/date


def test_future_date():
    f = one([mk("IMG_0001.JPG", datetime(2031, 1, 1, 0, 0, 0), **IPHONE)], "date_implausible")
    assert "after the current time" in f.evidence
    assert f.group is None
    # within a day of now is fine
    assert run([mk("IMG_0002.JPG", datetime(2026, 12, 9, 6, 0, 0), **IPHONE)]) == []


def test_date_before_camera_existed():
    f = one([mk("IMG_0001.JPG", datetime(2008, 5, 5, 10, 0, 0), make="Apple", model="iPhone 4")],
            "date_implausible")
    assert "2010" in f.evidence and "iPhone 4" in f.evidence
    # the year before release is tolerated
    ok = mk("IMG_0002.JPG", datetime(2009, 6, 5, 10, 0, 0), make="Apple", model="iPhone 4")
    assert run([ok]) == []


def test_filename_date_ignored_when_itself_impossible_for_camera():
    a = mk("IMG_20050704_101500.jpg", datetime(1970, 1, 1), make="Apple", model="iPhone 7")
    f = one([a])
    assert f.proposed is None


def test_interpolates_between_numbered_neighbours():
    cam = IPHONE4S
    assets = [
        mk("IMG_0099.JPG", datetime(2012, 5, 1, 10, 0, 0), **cam),
        mk("IMG_0100.JPG", datetime(1970, 1, 1, 0, 0, 7), **cam),
        mk("IMG_0103.JPG", datetime(2012, 5, 1, 10, 4, 0), **cam),
    ]
    fs = run(assets)
    assert len(fs) == 1
    f = fs[0]
    assert f.asset_id == "IMG_0100.JPG"
    assert f.proposed == {"date": "2012-05-01T10:01:00"}
    assert f.confidence == 0.6
    assert "IMG_0099.JPG" in f.evidence and "IMG_0103.JPG" in f.evidence


def test_interpolation_refuses_distant_or_unlike_neighbours():
    cam = IPHONE4S
    base = [mk("IMG_0100.JPG", datetime(1970, 1, 1, 0, 0, 7), **cam)]
    # neighbour more than 20 numbers away
    far = base + [mk("IMG_0070.JPG", datetime(2012, 5, 1, 10, 0, 0), **cam),
                  mk("IMG_0101.JPG", datetime(2012, 5, 1, 10, 4, 0), **cam)]
    assert run(far)[0].proposed is None
    # neighbours days apart
    apart = base + [mk("IMG_0099.JPG", datetime(2012, 5, 1, 10, 0, 0), **cam),
                    mk("IMG_0101.JPG", datetime(2012, 5, 6, 10, 0, 0), **cam)]
    assert run(apart)[0].proposed is None
    # only one side
    one_side = base + [mk("IMG_0099.JPG", datetime(2012, 5, 1, 10, 0, 0), **cam)]
    assert run(one_side)[0].proposed is None
    # different camera
    other = base + [mk("IMG_0099.JPG", datetime(2012, 5, 1, 10, 0, 0), make="Apple", model="iPhone 5"),
                    mk("IMG_0101.JPG", datetime(2012, 5, 1, 10, 4, 0), make="Apple", model="iPhone 5")]
    assert run(other)[0].proposed is None
    # different prefix
    prefix = base + [mk("DSC_0099.JPG", datetime(2012, 5, 1, 10, 0, 0), **cam),
                     mk("DSC_0101.JPG", datetime(2012, 5, 1, 10, 4, 0), **cam)]
    assert run(prefix)[0].proposed is None


def test_filename_beats_interpolation():
    cam = IPHONE4S
    assets = [
        mk("IMG_0099.JPG", datetime(2012, 5, 1, 10, 0, 0), **cam),
        mk("IMG_20120501_100100_0100.JPG", datetime(1970, 1, 1), **cam),
    ]
    assert run(assets)[0].confidence == 0.85


# ---- mismatch ----

def test_filename_second_precision_mismatch():
    a = mk("IMG_20170704_101500.jpg", datetime(2017, 7, 4, 10, 20, 0), **IPHONE)
    f = one([a], "date_mismatch")
    assert f.proposed == {"date": "2017-07-04T10:15:00"}
    assert f.confidence == 0.8
    assert "2017-07-04 10:15:00" in f.evidence and "2017-07-04 10:20:00" in f.evidence


def test_filename_second_precision_small_difference_ok():
    a = mk("IMG_20170704_101500.jpg", datetime(2017, 7, 4, 10, 16, 30), **IPHONE)
    assert run([a]) == []


def test_filename_whole_hour_difference_is_a_timezone_not_a_mismatch():
    a = mk("IMG_20170704_101500.jpg", datetime(2017, 7, 4, 13, 15, 0), **IPHONE)
    assert run([a]) == []
    # but a 3 h 07 m gap is not
    b = mk("IMG_20170704_101500.jpg", datetime(2017, 7, 4, 13, 22, 0), **IPHONE)
    one([b], "date_mismatch")
    # and 15 hours is too many to be a zone
    c = mk("IMG_20170704_101500.jpg", datetime(2017, 7, 5, 1, 15, 0), **IPHONE)
    one([c], "date_mismatch")


def test_filename_day_precision_mismatch():
    a = mk("IMG-20170704-WA0001.jpg", datetime(2017, 7, 9, 18, 30, 0))
    f = one([a], "date_mismatch")
    assert f.proposed == {"date": "2017-07-04T18:30:00"}
    assert f.confidence == 0.6
    assert run([mk("IMG-20170704-WA0001.jpg", datetime(2017, 7, 5, 18, 30, 0))]) == []


def test_gps_mismatch_with_offset_proposes_gps_local_time():
    a = mk("IMG_0001.JPG", datetime(2019, 6, 1, 22, 30, 0), tz_offset=-7 * 3600,
           gps_datetime=utc(2019, 6, 1, 21, 30, 2), **IPHONE)
    f = one([a], "date_mismatch")
    assert f.proposed == {"date": "2019-06-01T14:30:02-07:00"}
    assert f.confidence == 0.75
    assert "21:30:02" in f.evidence and "22:30:00" in f.evidence
    assert f.current["date"] == "2019-06-01T22:30:00-07:00"


def test_gps_close_within_three_minutes_ok_and_far_gps_is_junk():
    ok = mk("IMG_0001.JPG", datetime(2019, 6, 1, 14, 32, 30), tz_offset=-7 * 3600,
            gps_datetime=utc(2019, 6, 1, 21, 30, 2), **IPHONE)
    assert run([ok]) == []
    junk = mk("IMG_0002.JPG", datetime(2019, 6, 1, 14, 30, 0), tz_offset=-7 * 3600,
              gps_datetime=utc(2019, 6, 20, 21, 30, 2), **IPHONE)
    assert run([junk]) == []


def test_gps_mismatch_unknown_offset_proposes_null():
    a = mk("IMG_0001.JPG", datetime(2019, 6, 1, 14, 37, 0),
           gps_datetime=utc(2019, 6, 1, 21, 30, 0), **IPHONE)   # 7 h 7 min off
    f = one([a], "date_mismatch")
    assert f.proposed is None
    assert f.confidence == 0.5


def test_gps_ignored_when_date_not_from_metadata():
    a = mk("IMG_0001.JPG", datetime(2019, 6, 3, 14, 37, 0), date_from_metadata=False,
           gps_datetime=utc(2019, 6, 1, 21, 30, 0), **IPHONE)
    assert one([a], "date_missing").proposed is None   # missing, not a GPS mismatch


def test_exif_date_differs_from_shown_date():
    a = mk("IMG_0001.JPG", datetime(2015, 3, 3, 9, 0, 0), exif_date=datetime(2014, 12, 25, 8, 0, 0),
           **IPHONE)
    f = one([a], "date_mismatch")
    assert f.proposed == {"date": "2014-12-25T08:00:00"}
    assert f.confidence == 0.5
    assert "edited deliberately" in f.evidence
    close = mk("IMG_0002.JPG", datetime(2015, 3, 3, 9, 0, 0), exif_date=datetime(2015, 3, 3, 9, 0, 40),
               **IPHONE)
    assert run([close]) == []


def test_mismatch_takes_most_confident_candidate():
    a = mk("IMG_20170704_101500.jpg", datetime(2017, 7, 4, 10, 20, 0),
           exif_date=datetime(2017, 7, 4, 10, 25, 0), **IPHONE)
    assert one([a]).confidence == 0.8


def test_implausible_takes_precedence_over_mismatch():
    a = mk("IMG_20170704_101500.jpg", datetime(1970, 1, 1), exif_date=datetime(2017, 7, 4, 11, 0, 0))
    assert one([a]).issue == "date_implausible"


# ---- missing ----

def test_missing_with_second_filename_date():
    a = mk("IMG_20170704_101500.jpg", datetime(2021, 2, 2, 8, 0, 0), date_from_metadata=False)
    f = one([a], "date_missing")
    assert f.proposed == {"date": "2017-07-04T10:15:00"}
    assert f.confidence == 0.85


def test_missing_with_day_filename_date():
    a = mk("IMG-20170704-WA0001.jpg", datetime(2021, 2, 2, 8, 0, 0), date_from_metadata=False)
    f = one([a], "date_missing")
    assert f.proposed == {"date": "2017-07-04T12:00:00"}
    assert f.confidence == 0.6


def test_missing_with_gps_and_offset():
    a = mk("IMG_0001.JPG", datetime(2021, 2, 2, 8, 0, 0), date_from_metadata=False,
           tz_offset=3600, gps_datetime=utc(2017, 7, 4, 9, 15, 0), **IPHONE)
    f = one([a], "date_missing")
    assert f.proposed == {"date": "2017-07-04T10:15:00+01:00"}
    assert f.confidence == 0.7


def test_missing_without_any_hint():
    a = mk("IMG_0001.JPG", datetime(2021, 2, 2, 8, 0, 0), date_from_metadata=False)
    f = one([a], "date_missing")
    assert f.proposed is None
    assert f.confidence == 0.7
    assert "2021-02-02 08:00:00" in f.evidence


def test_missing_video_and_no_date_at_all():
    v = mk("MVI_0001.MOV", datetime(2021, 2, 2, 8, 0, 0), date_from_metadata=False, kind="video")
    assert one([v], "date_missing")
    n = mk("IMG_0002.JPG", None, date_from_metadata=False)
    assert one([n], "date_missing").current["date"] is None


def test_mismatch_beats_missing_only_for_metadata_dates():
    a = mk("IMG_20170704_101500.jpg", datetime(2021, 2, 2, 8, 0, 0), date_from_metadata=False)
    assert one([a]).issue == "date_missing"


# ---- screenshots and scans ----

def test_screenshot_named_by_date_is_silent():
    s = mk("Screenshot 2019-03-02 at 10.11.12.png", datetime(2019, 3, 2, 10, 11, 12),
           date_from_metadata=False, is_screenshot=True)
    assert run([s]) == []
    near = mk("Screenshot 2019-03-02 at 10.11.12.png", datetime(2019, 3, 3, 23, 0, 0),
              date_from_metadata=False, is_screenshot=True)
    assert run([near]) == []


def test_screenshot_never_missing():
    s = mk("Screenshot.png", datetime(2019, 3, 2, 10, 11, 12), date_from_metadata=False,
           is_screenshot=True)
    assert run([s]) == []


def test_screenshot_with_filename_date_far_from_date_is_mismatch():
    s = mk("Screenshot 2019-03-02 at 10.11.12.png", datetime(2020, 8, 1, 9, 0, 0),
           date_from_metadata=False, is_screenshot=True)
    f = one([s], "date_mismatch")
    assert f.proposed == {"date": "2019-03-02T10:11:12"}


def test_screenshot_ignores_gps_and_exif_differences():
    s = mk("Screenshot.png", datetime(2019, 3, 2, 10, 11, 12), is_screenshot=True,
           exif_date=datetime(2010, 1, 1), gps_datetime=utc(2019, 3, 5, 1, 0, 0))
    assert run([s]) == []


def test_screenshot_with_epoch_date_is_still_implausible():
    s = mk("Screenshot.png", datetime(1970, 1, 1), date_from_metadata=False, is_screenshot=True)
    one([s], "date_implausible")


def test_scan_skipped_except_future():
    scan = mk("scan_0001.jpg", datetime(2021, 2, 2, 8, 0, 0), date_from_metadata=False, is_scan=True)
    assert run([scan]) == []
    named = mk("IMG_20170704_101500.jpg", datetime(2021, 2, 2, 8, 0, 0), is_scan=True)
    assert run([named]) == []
    old = mk("scan_0002.jpg", datetime(1970, 1, 1), is_scan=True)
    assert run([old]) == []
    future = mk("scan_0003.jpg", datetime(2035, 1, 1), is_scan=True)
    one([future], "date_implausible")
