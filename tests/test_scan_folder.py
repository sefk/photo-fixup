from datetime import datetime
import os
import time

import pytest

from fixturegen import make_photo
from photofix import scan_folder as sf


def _scan(root, tmp_path):
    return sf.scan_folder(str(root), str(tmp_path / "cache"), progress=False)


def test_photo_with_full_metadata(tmp_path):
    root = tmp_path / "pics"
    make_photo(
        str(root / "sub" / "IMG_0001.jpg"),
        date="2011-07-04T03:12:09",
        offset="-07:00",
        gps=(37.123, -122.456),
        gps_utc="2011-07-04T10:12:09",
    )
    make_photo(str(root / "IMG_0002.jpg"), date="2011-07-04T03:13:00")
    # Not media, or hidden: must be ignored.
    (root / "notes.txt").write_text("nope")
    (root / ".hidden.jpg").write_bytes(b"x")
    (root / ".spot" ).mkdir()
    make_photo(str(root / ".spot" / "IMG_0000.jpg"))

    assets = _scan(root, tmp_path)

    assert [a.asset_id for a in assets] == ["IMG_0002.jpg", "sub/IMG_0001.jpg"]
    first, second = assets

    assert first.date == "2011-07-04T03:13:00"
    assert first.exif_date == "2011-07-04T03:13:00"
    assert first.date_source == "exif"

    assert second.path == str(root / "sub" / "IMG_0001.jpg")
    assert second.filename == "IMG_0001.jpg"
    assert second.kind == "photo"
    assert second.date == "2011-07-04T03:12:09"
    assert second.date_source == "exif"
    assert second.tz_offset == -7 * 3600
    assert second.lat == pytest.approx(37.123)
    assert second.lon == pytest.approx(-122.456)
    assert second.gps_utc == "2011-07-04T10:12:09"
    assert second.make == "Canon"
    assert second.model == "Canon PowerShot S95"
    assert (second.width, second.height) == (64, 48)
    assert second.is_screenshot is False
    assert second.is_scan is False
    assert second.file_mtime is not None


def test_photo_without_date_falls_back_to_file_mtime(tmp_path):
    root = tmp_path / "pics"
    stamp = "2019-04-05T08:09:10"
    path = make_photo(str(root / "plain.jpg"), date=None, file_mtime=stamp)

    (asset,) = _scan(root, tmp_path)

    mtime = os.stat(path).st_mtime
    assert asset.date_source == "file"
    assert asset.exif_date is None
    assert asset.tz_offset is None
    assert asset.date == datetime.fromtimestamp(mtime).strftime("%Y-%m-%dT%H:%M:%S")
    assert asset.file_mtime == asset.date


def test_screenshot_and_scan_detection(tmp_path):
    root = tmp_path / "pics"
    make_photo(str(root / "Screenshot 2020-01-02 at 9.14.11 AM.jpg"))
    make_photo(str(root / "Screen Shot 2020.png"), width=8, height=8)
    make_photo(str(root / "IMG_0009.jpg"), make="Epson", model="Epson Perfection V600")
    make_photo(str(root / "scan0001.tif"), width=8, height=8, make=None, model=None)

    assets = {a.asset_id: a for a in _scan(root, tmp_path)}

    assert assets["Screenshot 2020-01-02 at 9.14.11 AM.jpg"].is_screenshot is True
    assert assets["Screen Shot 2020.png"].is_screenshot is True
    assert assets["IMG_0009.jpg"].is_scan is True
    assert assets["scan0001.tif"].is_scan is True
    assert assets["IMG_0009.jpg"].is_screenshot is False


def test_video_record_maps_to_quicktime_source():
    # Unit-level: no external tools needed for the mapping itself.
    asset = sf.asset_from_record(
        {
            "SourceFile": "/x/clip.MOV",
            "MIMEType": "video/quicktime",
            "CreateDate": "2015:03:01 12:00:00",
            "FileModifyDate": "2020:01:01 00:00:00-08:00",
        },
        "/x",
        "/x/clip.MOV",
    )
    assert asset.kind == "video"
    assert asset.date_source == "quicktime"
    assert asset.date == "2015-03-01T12:00:00"


def test_zero_and_subsecond_dates_are_normalized_or_dropped():
    assert sf.normalize_date("2011:07:04 03:12:09.500") == "2011-07-04T03:12:09"
    assert sf.normalize_date("2011:07:04 03:12:09-07:00") == "2011-07-04T03:12:09"
    assert sf.normalize_date("2011:07:04 10:12:09Z") == "2011-07-04T10:12:09"
    assert sf.normalize_date("0000:00:00 00:00:00") is None
    assert sf.normalize_date("") is None
    assert sf.normalize_date(None) is None
    assert sf.parse_offset("-07:00") == -25200
    assert sf.parse_offset("+09:00") == 9 * 3600
    assert sf.parse_offset(None) is None


def test_second_scan_uses_the_cache(tmp_path, monkeypatch):
    root = tmp_path / "pics"
    make_photo(str(root / "a.jpg"), date="2011-07-04T03:12:09", offset="-07:00")
    make_photo(str(root / "b.jpg"), date="2012-08-05T04:13:09")

    first = _scan(root, tmp_path)
    assert (tmp_path / "cache" / "folder_scan.json").exists()

    def boom(paths):  # pragma: no cover - must not run
        raise AssertionError(f"exiftool should not run, asked for {len(paths)} files")

    monkeypatch.setattr(sf, "run_exiftool", boom)

    assert _scan(root, tmp_path) == first

    # Touching one file invalidates just that entry.
    monkeypatch.undo()
    future = time.time() + 10
    os.utime(str(root / "b.jpg"), (future, future))
    calls: list[list[str]] = []
    real = sf.run_exiftool

    def spy(paths):
        calls.append(list(paths))
        return real(paths)

    monkeypatch.setattr(sf, "run_exiftool", spy)
    third = _scan(root, tmp_path)
    assert [p.rsplit("/", 1)[1] for p in calls[0]] == ["b.jpg"]
    assert [a.asset_id for a in third] == ["a.jpg", "b.jpg"]
