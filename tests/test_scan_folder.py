from datetime import datetime

import pytest

import photofix.exif
from photofix.model import Asset
from photofix.scan_folder import asset_from_meta, list_media, scan_folder

from fixtures import make_image


@pytest.fixture()
def tree(tmp_path):
    root = tmp_path / "photos"
    out = tmp_path / "out"
    make_image(root / "IMG_20110704_031209.jpg",
               date=datetime(2011, 7, 4, 3, 12, 9), offset="+02:00",
               gps=(37.5, -122.25), gps_utc=datetime(2011, 7, 4, 3, 12, 9),
               make="Canon", model="Canon PowerShot S95")
    make_image(root / "nodate.jpg", mtime=datetime(2005, 1, 2, 3, 4, 5))
    make_image(root / "zero.jpg", gps=(0.0, 0.0))
    make_image(root / "Screenshot 2011-07-04 at 03.12.09.png", color="white")
    make_image(root / "sub" / "x.jpg", date=datetime(2020, 1, 2, 3, 4, 5))
    make_image(root / ".hidden.jpg", date=datetime(2020, 1, 2, 3, 4, 5))
    return root, out


def test_list_media_skips_hidden(tree):
    root, out = tree
    paths = list_media(root)
    names = [p.rsplit("/", 1)[-1] for p in paths]
    assert ".hidden.jpg" not in names
    assert sorted(names) == [
        "IMG_20110704_031209.jpg", "Screenshot 2011-07-04 at 03.12.09.png",
        "nodate.jpg", "x.jpg", "zero.jpg",
    ]


def test_asset_with_full_metadata(tree):
    root, _ = tree
    assets = scan_folder(root, tmp_path_out(tree), progress=False)
    by_id = {a.asset_id: a for a in assets}
    a = by_id["IMG_20110704_031209.jpg"]
    assert a.kind == "photo"
    assert a.date == datetime(2011, 7, 4, 3, 12, 9)
    assert a.tz_offset == 7200
    assert a.date_source == "exif"
    assert a.exif_date == datetime(2011, 7, 4, 3, 12, 9)
    assert a.gps_utc == datetime(2011, 7, 4, 3, 12, 9)
    assert a.lat == pytest.approx(37.5)
    assert a.lon == pytest.approx(-122.25)
    assert a.make == "Canon"
    assert a.model == "Canon PowerShot S95"
    assert a.file_mtime is not None


def test_asset_without_date_falls_back_to_mtime(tree):
    root, _ = tree
    assets = scan_folder(root, tmp_path_out(tree), progress=False)
    a = next(a for a in assets if a.asset_id == "nodate.jpg")
    assert a.date_source == "file"
    assert a.exif_date is None
    assert a.date is not None
    assert a.date.year == 2005


def test_zero_gps_kept(tree):
    root, _ = tree
    assets = scan_folder(root, tmp_path_out(tree), progress=False)
    a = next(a for a in assets if a.asset_id == "zero.jpg")
    assert a.lat == 0.0
    assert a.lon == 0.0


def test_screenshot_by_name(tree):
    root, _ = tree
    assets = scan_folder(root, tmp_path_out(tree), progress=False)
    shots = [a for a in assets if a.is_screenshot]
    assert len(shots) == 1
    assert shots[0].asset_id.startswith("Screenshot")


def test_nested_asset_id(tree):
    root, _ = tree
    assets = scan_folder(root, tmp_path_out(tree), progress=False)
    assert "sub/x.jpg" in {a.asset_id for a in assets}


def test_cache_used_on_second_run(tree, monkeypatch):
    root, out = tree
    first = scan_folder(root, out, progress=False)
    assert len(first) == 5

    def boom(paths):
        raise AssertionError("exiftool ran on cached second scan")

    monkeypatch.setattr(photofix.exif, "run_exiftool", boom)
    second = scan_folder(root, out, progress=False)
    assert len(second) == 5


def test_touched_file_reread(tree, monkeypatch):
    root, out = tree
    scan_folder(root, out, progress=False)

    calls = []
    real = photofix.exif.run_exiftool

    def counting(paths):
        calls.append(list(paths))
        return real(paths)

    monkeypatch.setattr(photofix.exif, "run_exiftool", counting)
    import time as _time
    p = root / "nodate.jpg"
    st = p.stat()
    import os
    os.utime(p, (st.st_atime, st.st_mtime + 10))
    scan_folder(root, out, progress=False)
    assert len(calls) == 1
    assert any("nodate.jpg" in p for c in calls for p in c)


def tmp_path_out(tree):
    return tree[1]