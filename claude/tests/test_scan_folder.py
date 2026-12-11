import os
import shutil
import subprocess
from datetime import datetime, timezone

import pytest

from photofix import exiftool, scan_folder as sf
from photofix.scan_folder import tags_to_asset

ROOT = "/data/pics"


def T(**kw):
    d = {"SourceFile": f"{ROOT}/sub/IMG_0001.jpg", "File:FileName": "IMG_0001.jpg",
         "File:MIMEType": "image/jpeg",
         "File:FileModifyDate": "2024:05:06 07:08:09-07:00"}
    d.update(kw)
    return d


def test_basic_exif_date_and_ids():
    a = tags_to_asset(T(**{"EXIF:DateTimeOriginal": "2020:01:02 03:04:05",
                           "EXIF:OffsetTimeOriginal": "+09:00",
                           "EXIF:Make": "Canon", "EXIF:Model": "EOS",
                           "EXIF:SubSecTimeOriginal": 12,
                           "EXIF:Software": "Firmware 1",
                           "File:ImageWidth": 100, "File:ImageHeight": 50}), ROOT)
    assert a.asset_id == "sub/IMG_0001.jpg"
    assert a.path == f"{ROOT}/sub/IMG_0001.jpg"
    assert a.filename == "IMG_0001.jpg"
    assert a.date == datetime(2020, 1, 2, 3, 4, 5)
    assert a.exif_date == a.date and a.date_from_metadata
    assert a.tz_offset == 32400
    assert a.file_date == datetime(2024, 5, 6, 7, 8, 9)
    assert a.camera == "Canon EOS"
    assert (a.width, a.height) == (100, 50)
    assert a.extra["Software"] == "Firmware 1" and a.extra["SubSecTimeOriginal"] == "12"
    assert a.kind == "photo"


def test_createdate_fallback_and_offsettime():
    a = tags_to_asset(T(**{"EXIF:CreateDate": "2019:12:31 23:59:59",
                           "EXIF:OffsetTime": "-05:30"}), ROOT)
    assert a.date == datetime(2019, 12, 31, 23, 59, 59)
    assert a.tz_offset == -(5 * 3600 + 1800)
    assert a.date_from_metadata


def test_datetimeoriginal_beats_createdate():
    a = tags_to_asset(T(**{"EXIF:DateTimeOriginal": "2020:01:01 00:00:00",
                           "EXIF:CreateDate": "2021:01:01 00:00:00"}), ROOT)
    assert a.date.year == 2020


@pytest.mark.parametrize("bad", ["0000:00:00 00:00:00", "", "   ", None, "garbage",
                                 "2020:13:45 00:00:00"])
def test_absent_dates_fall_back_to_file_date(bad):
    a = tags_to_asset(T(**{"EXIF:DateTimeOriginal": bad, "EXIF:CreateDate": bad}), ROOT)
    assert a.date == datetime(2024, 5, 6, 7, 8, 9)
    assert a.date == a.file_date
    assert a.date_from_metadata is False
    assert a.exif_date is None
    assert a.tz_offset is None


def test_zero_datetimeoriginal_uses_createdate():
    a = tags_to_asset(T(**{"EXIF:DateTimeOriginal": "0000:00:00 00:00:00",
                           "EXIF:CreateDate": "2018:03:04 05:06:07"}), ROOT)
    assert a.date == datetime(2018, 3, 4, 5, 6, 7) and a.date_from_metadata


def test_no_dates_at_all():
    a = tags_to_asset({"SourceFile": f"{ROOT}/x.jpg"}, ROOT)
    assert a.date is None and a.file_date is None and not a.date_from_metadata
    assert a.filename == "x.jpg" and a.asset_id == "x.jpg"


def video(**kw):
    return T(**{"SourceFile": f"{ROOT}/clip.mov", "File:FileName": "clip.mov",
                "File:MIMEType": "video/quicktime", **kw})


def test_video_quicktime_creationdate_with_offset():
    a = tags_to_asset(video(**{"QuickTime:CreationDate": "2022:07:08 09:10:11+02:00",
                               "QuickTime:CreateDate": "2022:07:08 07:10:11"}), ROOT)
    assert a.kind == "video"
    assert a.date == datetime(2022, 7, 8, 9, 10, 11)
    assert a.tz_offset == 7200 and a.date_from_metadata


def test_video_createdate_utc_with_known_offset_is_converted():
    a = tags_to_asset(video(**{"QuickTime:CreateDate": "2022:07:08 07:10:11",
                               "EXIF:OffsetTime": "+02:00"}), ROOT)
    assert a.date == datetime(2022, 7, 8, 9, 10, 11) and a.tz_offset == 7200


def test_video_createdate_utc_unknown_offset_kept_as_utc():
    a = tags_to_asset(video(**{"QuickTime:CreateDate": "2022:07:08 07:10:11"}), ROOT)
    assert a.date == datetime(2022, 7, 8, 7, 10, 11)
    assert a.tz_offset == 0 and a.date_from_metadata and a.exif_date == a.date


def test_video_zero_quicktime_dates_fall_back():
    a = tags_to_asset(video(**{"QuickTime:CreateDate": "0000:00:00 00:00:00"}), ROOT)
    assert not a.date_from_metadata and a.date == a.file_date


def test_quicktime_createdate_not_used_for_photo():
    a = tags_to_asset(T(**{"QuickTime:CreateDate": "2022:07:08 07:10:11"}), ROOT)
    assert not a.date_from_metadata


def test_exif_createdate_not_confused_with_quicktime_in_video():
    a = tags_to_asset(video(**{"QuickTime:CreateDate": "2000:01:01 00:00:00",
                               "EXIF:CreateDate": "2021:02:03 04:05:06"}), ROOT)
    assert a.date == datetime(2021, 2, 3, 4, 5, 6)


def test_video_by_extension_when_mime_missing():
    a = tags_to_asset({"SourceFile": f"{ROOT}/a.MP4"}, ROOT)
    assert a.kind == "video"


def test_gps_values_and_datetime():
    a = tags_to_asset(T(**{"Composite:GPSLatitude": -35.5, "Composite:GPSLongitude": -139.7,
                           "EXIF:GPSLatitude": 35.5, "EXIF:GPSLongitude": 139.7,
                           "Composite:GPSDateTime": "2020:01:01 18:04:05Z"}), ROOT)
    assert (a.lat, a.lon) == (-35.5, -139.7) and a.has_location
    assert a.gps_datetime == datetime(2020, 1, 1, 18, 4, 5, tzinfo=timezone.utc)


def test_gps_junk_kept():
    assert (tags_to_asset(T(**{"Composite:GPSLatitude": 0, "Composite:GPSLongitude": 0}),
                          ROOT).lat) == 0.0
    a = tags_to_asset(T(**{"EXIF:GPSLatitude": 95, "EXIF:GPSLongitude": 200}), ROOT)
    assert (a.lat, a.lon) == (95.0, 200.0)


def test_gps_datetime_from_stamps():
    a = tags_to_asset(T(**{"EXIF:GPSDateStamp": "2020:01:01",
                           "EXIF:GPSTimeStamp": "18:04:05.5"}), ROOT)
    assert a.gps_datetime == datetime(2020, 1, 1, 18, 4, 5, tzinfo=timezone.utc)
    assert tags_to_asset(T(**{"EXIF:GPSDateStamp": "2020:01:01"}), ROOT).gps_datetime is None


def test_no_gps():
    a = tags_to_asset(T(), ROOT)
    assert a.lat is None and a.lon is None and a.gps_datetime is None


def test_screenshot_detection():
    def shot(fn, **kw):
        return tags_to_asset(T(**{"SourceFile": f"{ROOT}/{fn}", "File:FileName": fn, **kw}), ROOT)
    assert shot("Screenshot 2020-01-01.png").is_screenshot
    assert shot("IMG_1.PNG", **{"EXIF:UserComment": "Screenshot"}).is_screenshot
    assert shot("my screen shot.png").is_screenshot
    assert shot("Screenshot_1.jpg").is_screenshot            # no make, name prefix
    assert not shot("screenshot.png", **{"EXIF:Make": "Apple"}).is_screenshot
    assert not shot("holiday.png").is_screenshot
    assert not shot("holiday_screenshot.jpg").is_screenshot  # not png, not prefix


def test_scan_detection():
    def scan(fn="a.jpg", **kw):
        return tags_to_asset(T(**{"SourceFile": f"{ROOT}/{fn}", "File:FileName": fn, **kw}), ROOT)
    assert scan(**{"EXIF:Make": "EPSON", "EXIF:Model": "Perfection V600"}).is_scan
    assert scan(**{"EXIF:Model": "CanoScan LiDE"}).is_scan
    assert scan(**{"EXIF:Software": "VueScan 9"}).is_scan
    assert scan(**{"EXIF:ImageDescription": "ScanSnap Manager"}).is_scan
    assert scan(**{"EXIF:Software": "Photomyne"}).is_scan
    assert scan("old_scan_001.jpg").is_scan
    assert not scan(**{"EXIF:Make": "Canon", "EXIF:Model": "EOS 5D"}).is_scan


def test_unicode_and_relative_posix_id():
    fn = "é ü.jpg"
    a = tags_to_asset({"SourceFile": f"{ROOT}/dir one/{fn}"}, ROOT)
    assert a.asset_id == f"dir one/{fn}" and a.filename == fn


def test_flat_ungrouped_keys_also_work():
    a = tags_to_asset({"SourceFile": f"{ROOT}/a.jpg", "DateTimeOriginal": "2020:01:02 03:04:05"}, ROOT)
    assert a.date_from_metadata


# ------------------------------------------------------------ integration

needs_tools = pytest.mark.skipif(
    not (shutil.which("exiftool") and shutil.which("magick")),
    reason="exiftool and magick required")


def _mk(p, *tagargs):
    subprocess.run(["magick", "-size", "16x16", "xc:gray", str(p)], check=True)
    if tagargs:
        subprocess.run(["exiftool", "-q", "-overwrite_original", *tagargs, str(p)], check=True)


@needs_tools
def test_scan_folder_integration_and_cache(tmp_path, monkeypatch):
    root = tmp_path / "pics"
    (root / "sub").mkdir(parents=True)
    (root / ".hidden").mkdir()
    _mk(root / "a.jpg", "-DateTimeOriginal=2020:01:02 03:04:05", "-OffsetTimeOriginal=+09:00",
        "-Make=Canon", "-Model=EOS", "-GPSLatitude=35.5", "-GPSLatitudeRef=S",
        "-GPSLongitude=139.7", "-GPSLongitudeRef=W",
        "-GPSDateStamp=2020:01:01", "-GPSTimeStamp=18:04:05")
    _mk(root / "sub" / "é ü.jpg", "-CreateDate=2019:05:06 07:08:09")
    _mk(root / "sub" / "plain.jpg")
    _mk(root / ".hidden" / "skip.jpg")
    _mk(root / ".dotfile.jpg")
    (root / "sub" / "._plain.jpg").write_bytes(b"appledouble")
    (root / "notes.txt").write_text("x")
    out = tmp_path / "out"

    seen = []
    assets = sf.scan_folder(str(root), str(out), progress=lambda d, t: seen.append((d, t)))
    by = {a.asset_id: a for a in assets}
    assert sorted(by) == ["a.jpg", "sub/plain.jpg", "sub/é ü.jpg"]
    a = by["a.jpg"]
    assert a.date == datetime(2020, 1, 2, 3, 4, 5) and a.tz_offset == 32400
    assert a.camera == "Canon EOS"
    assert (a.lat, a.lon) == (-35.5, -139.7)
    assert a.gps_datetime == datetime(2020, 1, 1, 18, 4, 5, tzinfo=timezone.utc)
    assert (a.width, a.height) == (16, 16) and a.path == str(root / "a.jpg")
    assert by["sub/é ü.jpg"].date == datetime(2019, 5, 6, 7, 8, 9)
    p = by["sub/plain.jpg"]
    assert not p.date_from_metadata and p.date == p.file_date and p.date is not None
    assert seen[-1] == (3, 3)
    assert (out / "cache.sqlite").exists()

    # Second run: everything is cached, exiftool must not be invoked.
    def boom(*a, **k):
        raise AssertionError("exiftool called on a cached rerun")
    monkeypatch.setattr(exiftool, "_run", boom)
    seen.clear()
    again = sf.scan_folder(str(root), str(out), progress=lambda d, t: seen.append((d, t)))
    assert again == assets
    assert seen[-1] == (3, 3)


@needs_tools
def test_cache_invalidated_when_file_changes(tmp_path):
    f = tmp_path / "a.jpg"
    _mk(f, "-DateTimeOriginal=2020:01:02 03:04:05")
    cache = exiftool.TagCache(str(tmp_path / "c.sqlite"))
    r1 = exiftool.cached_read([str(f)], cache)
    assert r1[str(f)]["EXIF:DateTimeOriginal"] == "2020:01:02 03:04:05"
    subprocess.run(["exiftool", "-q", "-overwrite_original",
                    "-DateTimeOriginal=2021:01:02 03:04:05", str(f)], check=True)
    r2 = exiftool.cached_read([str(f)], cache)
    assert r2[str(f)]["EXIF:DateTimeOriginal"] == "2021:01:02 03:04:05"
    cache.close()


@needs_tools
def test_read_tags_skips_missing_and_batches(tmp_path):
    a, b = tmp_path / "a.jpg", tmp_path / "b.jpg"
    _mk(a)
    _mk(b)
    rows = exiftool.read_tags([str(a), str(tmp_path / "nope.jpg"), str(b)], batch=2)
    assert sorted(r["SourceFile"] for r in rows) == [str(a), str(b)]


@needs_tools
def test_corrupt_file_still_becomes_asset(tmp_path):
    root = tmp_path / "pics"
    root.mkdir()
    (root / "bad.jpg").write_bytes(b"not a jpeg")
    assets = sf.scan_folder(str(root), str(tmp_path / "out"))
    assert [a.asset_id for a in assets] == ["bad.jpg"]
    assert assets[0].file_date is not None
