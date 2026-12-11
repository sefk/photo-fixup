import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS))

import make_fixture  # noqa: E402

needs_tools = pytest.mark.skipif(
    not (shutil.which("exiftool") and shutil.which("magick")),
    reason="exiftool and ImageMagick are required",
)


def exif(path: Path, *tags: str) -> dict:
    args = [f"-{t}" for t in tags]
    out = subprocess.run(["exiftool", "-json", *args, str(path)],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)[0]


def test_plan_counts_without_tools():
    photos = make_fixture.plan()
    assert len(photos) == 137
    planted = [(p.relpath, issue) for p in photos for issue, _ in p.planted]
    assert len(planted) == 54
    assert len({rel for rel, _ in planted}) == 54
    assert len({p.relpath for p in photos}) == len(photos)


@pytest.mark.slow
@needs_tools
def test_build_fixture(tmp_path):
    outdir = tmp_path / "fx"
    truth = make_fixture.build(outdir)
    files = [p for p in outdir.rglob("*") if p.is_file()]
    assert len(files) == truth["files"] == 137
    assert truth["clean_count"] == 83
    on_disk = json.loads((tmp_path / "fx.truth.json").read_text())
    assert on_disk == truth
    assert not (outdir / "fx.truth.json").exists()

    # GPS-less trip Canon photo with a located iPhone neighbour is planted.
    canon_entry = next(e for e in truth["planted"] if e["asset_id"] == "trip/IMG_1001.jpg")
    assert canon_entry["issue"] == "location_missing"
    assert canon_entry["note"] == "gps-less camera"
    assert "GPSLatitude" not in exif(outdir / "trip/IMG_1001.jpg", "GPSLatitude")
    # Party Canon photos are not planted for location (shifted clock hides nearness).
    assert not any(e["asset_id"].startswith("party/IMG_2") and e["issue"] == "location_missing"
                   for e in truth["planted"])

    # Planted value: misc/IMG_0555.jpg, GPS clock 5h37m off; proposed date
    # is GPS UTC minus 7 h.
    t = exif(outdir / "misc/IMG_0555.jpg", "DateTimeOriginal", "OffsetTimeOriginal",
             "GPSDateStamp", "GPSTimeStamp")
    assert t["DateTimeOriginal"] == "2015:06:13 12:00:00"
    assert t["OffsetTimeOriginal"] == "-07:00"
    assert t["GPSDateStamp"] == "2015:06:14"
    assert t["GPSTimeStamp"] == "00:37:00"

    # Planted location: trip/IMG_0010.jpg has no GPS.
    loc = exif(outdir / "trip/IMG_0010.jpg", "GPSLatitude", "GPSLongitude")
    assert "GPSLatitude" not in loc

    # Planted date shift: Canon party photo runs 9 h fast.
    canon = exif(outdir / "party/IMG_2001.jpg", "DateTimeOriginal")
    truth_entry = next(e for e in truth["planted"] if e["asset_id"] == "party/IMG_2001.jpg")
    assert truth_entry["issue"] == "date_shifted"
    assert truth_entry["proposed"] == {"date": "2016-09-10T14:00:40"}
    assert canon["DateTimeOriginal"] == "2016:09:10 23:00:40"


@pytest.mark.slow
@needs_tools
def test_build_refuses_nonempty_dir(tmp_path):
    outdir = tmp_path / "fx"
    outdir.mkdir()
    (outdir / "keep.txt").write_text("x")
    with pytest.raises(FileExistsError):
        make_fixture.build(outdir)
