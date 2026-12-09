"""Build a realistic synthetic photo folder with planted errors + manifest.

`build(root)` creates the folder under `root` and returns the manifest:
one entry per planted error, `{"asset_id", "issue", "proposed"}` where
`proposed` is `{"date": "YYYY-MM-DDTHH:MM:SS"}` (naive wall time),
`{"lat", "lon"}`, or null when no value can be inferred. `asset_id` is the
posix path relative to `root`, matching what folder-mode analyze produces.

Runnable:

    uv run python tests/demo_fixture.py OUTDIR

writes the images into OUTDIR and the manifest to OUTDIR/../manifest.json.

Scenes (see the task brief): trip/ iPhone + Canon, nikon/, gpsclock/,
misc/ one-offs, negatives/ that must produce no findings.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fixtures import make_image  # noqa: E402  (tests/ is not a package)

# Solid colours, cycled through, so every file looks different.
_COLORS = [
    "#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd",
    "#8c564b", "#e377c2", "#7f7f7f", "#bcbd22", "#17becf",
    "#aec7e8", "#ffbb78", "#98df8a", "#ff9896", "#c5b0d5",
    "#c49c94", "#f7b6d2", "#c7c7c7", "#dbdb8d", "#9edae5",
]


def _color(i: int) -> str:
    return _COLORS[i % len(_COLORS)]


def _manifest_entry(asset_id: str, issue: str, proposed) -> dict:
    return {"asset_id": asset_id, "issue": issue, "proposed": proposed}


def _scene_trip_iphone(root: Path, manifest: list[dict]) -> None:
    """20 iPhone photos in San Francisco, offset -07:00, GPS time correct.

    Planted: IMG_0105 no GPS (location_missing), IMG_0110 in Paris
    (location_outlier), IMG_0113 at 0,0 (location_invalid).
    """
    base = datetime(2015, 6, 1, 10, 0, 0)
    for i in range(20):
        dt = base + timedelta(minutes=5 * i)
        # deterministic jitter of up to ~0.0005 deg around San Francisco
        lat = 37.7749 + 0.0001 * ((i * 7) % 9 - 4)
        lon = -122.4194 + 0.0001 * ((i * 5) % 7 - 3)
        gps = (lat, lon)
        gps_utc = dt + timedelta(hours=7)  # local -07:00 -> UTC is local + 7 h
        if i == 5:
            gps = None
            gps_utc = None
        elif i == 10:
            gps = (48.8584, 2.2945)  # Paris
        elif i == 13:
            gps = (0.0, 0.0)  # null island
        make_image(root / "trip" / f"IMG_{100 + i:04d}.JPG",
                   date=dt, offset="-07:00", gps=gps, gps_utc=gps_utc,
                   make="Apple", model="iPhone 6", color=_color(i))
    sf = {"lat": 37.7749, "lon": -122.4194}
    manifest.append(_manifest_entry("trip/IMG_0105.JPG", "location_missing", sf))
    manifest.append(_manifest_entry("trip/IMG_0110.JPG", "location_outlier", sf))
    manifest.append(_manifest_entry("trip/IMG_0113.JPG", "location_invalid", sf))


def _scene_trip_canon(root: Path, manifest: list[dict]) -> None:
    """10 Canon PowerShot photos whose clock is 9 h behind the interleaved
    iPhones: date_shifted for each, proposed +9 h."""
    base = datetime(2015, 6, 1, 1, 2, 0)
    for i in range(10):
        dt = base + timedelta(minutes=9 * i)
        make_image(root / "trip" / f"IMG_{5001 + i}.JPG",
                   date=dt, make="Canon", model="Canon PowerShot S95",
                   color=_color(20 + i))
        manifest.append(_manifest_entry(
            f"trip/IMG_{5001 + i}.JPG", "date_shifted",
            {"date": (dt + timedelta(hours=9)).strftime("%Y-%m-%dT%H:%M:%S")}))


def _scene_nikon(root: Path, manifest: list[dict]) -> None:
    """21 NIKON D90 photos. DSC_0008..0010 are 5 h early (date_shifted,
    proposed +5 h); DSC_0015 has the 2000-01-01 firmware default
    (date_implausible, proposed by sequence interpolation)."""
    base = datetime(2016, 3, 10, 9, 0, 0)
    for i in range(21):
        num = 1 + i
        dt = base + timedelta(minutes=3 * i)
        if num in (8, 9, 10):
            dt -= timedelta(hours=5)
        if num == 15:
            dt = datetime(2000, 1, 1, 0, 0, 0)
        make_image(root / "nikon" / f"DSC_{num:04d}.JPG",
                   date=dt, make="NIKON CORPORATION", model="NIKON D90",
                   color=_color(30 + i))
        if num in (8, 9, 10):
            fixed = dt + timedelta(hours=5)
            manifest.append(_manifest_entry(
                f"nikon/DSC_{num:04d}.JPG", "date_shifted",
                {"date": fixed.strftime("%Y-%m-%dT%H:%M:%S")}))
        elif num == 15:
            # DSC_0014 is 09:39, DSC_0016 is 09:45; interpolation gives 09:42
            manifest.append(_manifest_entry(
                "nikon/DSC_0015.JPG", "date_implausible",
                {"date": "2016-03-10T09:42:00"}))


def _scene_gpsclock(root: Path, manifest: list[dict]) -> None:
    """4 Canon EOS 5D Mark II photos in Rome whose clock runs 3 h fast:
    date_shifted for each, proposed -3 h."""
    base = datetime(2017, 9, 2, 14, 0, 0)
    for i in range(4):
        dt = base + timedelta(minutes=10 * i)
        # local +02:00 wall time; GPS time is UTC = local - 2 h; the camera
        # clock is 3 h fast, so gps_utc = local - 5 h
        gps_utc = dt - timedelta(hours=5)
        make_image(root / "gpsclock" / f"IMG_{7001 + i}.JPG",
                   date=dt, offset="+02:00", gps=(41.9028, 12.4964),
                   gps_utc=gps_utc, make="Canon", model="Canon EOS 5D Mark II",
                   color=_color(i))
        manifest.append(_manifest_entry(
            f"gpsclock/IMG_{7001 + i}.JPG", "date_shifted",
            {"date": (dt - timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%S")}))


def _scene_misc(root: Path, manifest: list[dict]) -> None:
    misc = root / "misc"
    # no date tags at all; the file name says 2017-08-15 14:30:00
    make_image(misc / "IMG_20170815_143000.jpg",
               mtime=datetime(2020, 1, 5, 12, 0, 0), color="#4444aa")
    manifest.append(_manifest_entry(
        "misc/IMG_20170815_143000.jpg", "date_missing",
        {"date": "2017-08-15T14:30:00"}))
    # no date tags; nothing else to go on
    make_image(misc / "holiday.jpg",
               mtime=datetime(2019, 5, 5, 12, 0, 0), color="#aa4444")
    manifest.append(_manifest_entry("misc/holiday.jpg", "date_missing", None))
    # file name says 2018-01-01 12:00:00, EXIF says 2018-01-03 15:00:00
    make_image(misc / "IMG_20180101_120000.jpg",
               date=datetime(2018, 1, 3, 15, 0, 0), color="#44aa44")
    manifest.append(_manifest_entry(
        "misc/IMG_20180101_120000.jpg", "date_mismatch",
        {"date": "2018-01-01T12:00:00"}))
    # an "iPhone 6" photo dated 2012: before the model existed
    make_image(misc / "IMG_4001.JPG",
               date=datetime(2012, 5, 5, 10, 0, 0),
               make="Apple", model="iPhone 6", color="#aa44aa")
    manifest.append(_manifest_entry("misc/IMG_4001.JPG", "date_implausible", None))
    # an "iPhone 8" photo dated 2031: in the future
    make_image(misc / "IMG_4002.JPG",
               date=datetime(2031, 2, 2, 0, 0, 0),
               make="Apple", model="iPhone 8", color="#aaaa44")
    manifest.append(_manifest_entry("misc/IMG_4002.JPG", "date_implausible", None))
    # London, +01:00 offset, but the GPS time is 3.5 h behind the wall clock:
    # GPS 13:30 UTC should show as 14:30 local, not 18:00
    make_image(misc / "IMG_4003.JPG",
               date=datetime(2019, 7, 7, 18, 0, 0), offset="+01:00",
               gps=(51.5, -0.12), gps_utc=datetime(2019, 7, 7, 13, 30, 0),
               make="Apple", model="iPhone 8", color="#44aaaa")
    manifest.append(_manifest_entry(
        "misc/IMG_4003.JPG", "date_mismatch",
        {"date": "2019-07-07T14:30:00"}))


def _scene_negatives(root: Path) -> None:
    """Photos that must produce no findings at all."""
    neg = root / "negatives"
    # scans of prints: no date tags; the name marks them as scans
    make_image(neg / "scan0001.jpg", color="#888888")
    make_image(neg / "scan0002.jpg", color="#777788")
    # screenshot: name and EXIF date agree
    make_image(neg / "Screenshot 2019-03-03 at 10.00.00.png",
               date=datetime(2019, 3, 3, 10, 0, 0), color="#999999")
    # WhatsApp photo: file name is 1 day off the EXIF date, which is fine
    make_image(neg / "IMG-20190404-WA0001.jpg",
               date=datetime(2019, 4, 5, 9, 0, 0), color="#889999")
    # old camera run: consistent dates, no GPS, nothing located that day
    base = datetime(2003, 8, 8, 12, 0, 0)
    for i in range(10):
        make_image(neg / "old" / f"PICT{i + 1:04d}.JPG",
                   date=base + timedelta(minutes=7 * i),
                   make="OLYMPUS", model="C-2000Z", color=_color(i))
    # hike: walking north 3 km per 30-min step, GPS time consistent
    base = datetime(2019, 9, 9, 8, 0, 0)
    for i in range(6):
        dt = base + timedelta(minutes=30 * i)
        lat = 46.5 + 0.027 * i  # ~3 km north per step
        make_image(neg / "hike" / f"IMG_{9001 + i}.JPG",
                   date=dt, offset="+02:00", gps=(lat, 8.0),
                   gps_utc=dt - timedelta(hours=2),
                   make="Apple", model="iPhone 8", color=_color(10 + i))
    # flight: SFO in the morning (-07:00), CDG the next local morning (+02:00)
    make_image(neg / "flight" / "IMG_9101.JPG",
               date=datetime(2019, 10, 10, 8, 0, 0), offset="-07:00",
               gps=(37.62, -122.38), gps_utc=datetime(2019, 10, 10, 15, 0, 0),
               make="Apple", model="iPhone 8", color="#556677")
    make_image(neg / "flight" / "IMG_9102.JPG",
               date=datetime(2019, 10, 11, 7, 0, 0), offset="+02:00",
               gps=(49.0, 2.55), gps_utc=datetime(2019, 10, 11, 5, 0, 0),
               make="Apple", model="iPhone 8", color="#667755")


def build(root) -> list[dict]:
    """Create the fixture photo folder under `root`; return the manifest."""
    root = Path(root)
    if root.exists():
        for child in sorted(root.rglob("*"), reverse=True):
            if child.is_dir():
                child.rmdir()
            else:
                child.unlink()
    root.mkdir(parents=True, exist_ok=True)

    manifest: list[dict] = []
    _scene_trip_iphone(root, manifest)
    _scene_trip_canon(root, manifest)
    _scene_nikon(root, manifest)
    _scene_gpsclock(root, manifest)
    _scene_misc(root, manifest)
    _scene_negatives(root)
    return manifest


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(f"usage: python {sys.argv[0]} OUTDIR")
    outdir = Path(sys.argv[1]).resolve()
    entries = build(outdir)
    manifest_path = outdir.parent / "manifest.json"
    manifest_path.write_text(json.dumps(entries, indent=2) + "\n", encoding="utf-8")
    print(f"{sum(1 for _ in outdir.rglob('*') if _.is_file())} files in {outdir}")
    print(f"{len(entries)} planted errors in {manifest_path}")
