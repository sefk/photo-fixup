"""Build a synthetic photo folder with planted metadata errors.

`python tests/make_fixture.py OUTDIR` writes the photos under OUTDIR and the
ground truth to the sibling file `OUTDIR.truth.json` (outside OUTDIR, so the
scanner never sees it).

Uses ImageMagick (`magick`) to create the images and one batched `exiftool`
call per folder (an argument file with `-execute` separators) to write tags.
Stdlib only. Deterministic: the same code always produces the same tree.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

SEED = 20260101
LIBRARY_PREFIX = "/Volumes/ext1"  # never build anywhere near the real library

TRIP_START = datetime(2015, 6, 13, 8, 0, 0)
PARTY_START = datetime(2016, 9, 10, 14, 0, 0)
NIKON_DAYS = [datetime(2011, 7, 16), datetime(2011, 7, 17), datetime(2011, 7, 18)]
SCAN_DATE = datetime(2018, 8, 14, 10, 0, 0)
SCREENSHOT_DAY = datetime(2019, 3, 2)
PT_OFFSET = "-07:00"
CANON_CLOCK_SKEW = timedelta(hours=9)

PALETTE = [
    "red", "green", "blue", "orange", "purple", "yellow", "teal", "gray",
    "navy", "maroon", "olive", "pink", "cyan", "brown", "silver", "gold",
]


@dataclass
class Photo:
    relpath: str                      # relative to OUTDIR, forward slashes
    kind: str = "jpg"                 # "jpg" | "png"
    color: str = "gray"
    tags: dict[str, str] = field(default_factory=dict)   # exiftool tag -> value
    mtime: datetime | None = None     # file modification time, naive local
    # Planted errors: list of (issue, proposed) pairs. Empty for clean files.
    planted: list[tuple[str, dict | None]] = field(default_factory=list)
    note: str | None = None           # optional extra key copied into the truth entry

    @property
    def group(self) -> str:
        return self.relpath.split("/", 1)[0]


# --- value formatting -------------------------------------------------------

def exif_dt(d: datetime) -> str:
    return d.strftime("%Y:%m:%d %H:%M:%S")


def iso(d: datetime, offset: str | None = None) -> str:
    """ISO 8601 as photofix writes it: naive, or with a fixed UTC offset."""
    if offset is None:
        return d.replace(microsecond=0).isoformat()
    sign = -1 if offset.startswith("-") else 1
    hh, mm = offset[1:].split(":")
    tz = timezone(sign * timedelta(hours=int(hh), minutes=int(mm)))
    return d.replace(microsecond=0, tzinfo=tz).isoformat()


def gps_tags(lat: float, lon: float, utc: datetime | None = None) -> dict[str, str]:
    tags = {
        "GPSLatitude": repr(abs(lat)),
        "GPSLatitudeRef": "N" if lat >= 0 else "S",
        "GPSLongitude": repr(abs(lon)),
        "GPSLongitudeRef": "E" if lon >= 0 else "W",
    }
    if utc is not None:
        tags["GPSDateStamp"] = utc.strftime("%Y:%m:%d")
        tags["GPSTimeStamp"] = utc.strftime("%H:%M:%S")
    return tags


def camera_tags(make: str, model: str) -> dict[str, str]:
    return {"Make": make, "Model": model}


IPHONE = camera_tags("Apple", "iPhone 6")
CANON = camera_tags("Canon", "Canon PowerShot S95")
NIKON = camera_tags("NIKON CORPORATION", "NIKON D5000")
EPSON = camera_tags("EPSON", "Perfection V600")


# --- trajectories -----------------------------------------------------------

def yosemite_fix(i: int) -> tuple[float, float]:
    """Smooth track around Yosemite: neighbours within ~0.0015 deg, total
    drift under ~1 km."""
    return (round(37.74 + 0.004 * math.sin(i * 0.3), 6),
            round(-119.59 + 0.004 * math.cos(i * 0.3), 6))


def berkeley_fix(i: int) -> tuple[float, float]:
    return (round(37.87 + 0.003 * math.sin(i * 0.4), 6),
            round(-122.27 + 0.003 * math.cos(i * 0.4), 6))


# --- the plan ---------------------------------------------------------------

def trip_schedule(rng: random.Random) -> list[datetime]:
    """30 iPhone times from 08:00. Gaps are 14-20 min, with the spec's
    overrides: IMG_0010 3 min after IMG_0009, IMG_0020 8 min after IMG_0019,
    and IMG_0015 10 min either side of its neighbours."""
    gaps = [rng.randint(14, 20) for _ in range(29)]
    gaps[8] = 3
    gaps[18] = 8
    gaps[13] = 10
    gaps[14] = 10
    times = [TRIP_START]
    for g in gaps:
        times.append(times[-1] + timedelta(minutes=g))
    return times


def plan_trip(rng: random.Random) -> list[Photo]:
    times = trip_schedule(rng)
    photos: list[Photo] = []
    missing_gps = {9, 19}           # IMG_0010, IMG_0020 (planted)
    invalid_lat = 16                # IMG_0017 (planted, lat 95.5)
    outlier = 14                    # IMG_0015 (planted, Paris)

    for i, t in enumerate(times):
        name = f"trip/IMG_{i + 1:04d}.jpg"
        tags = dict(IPHONE)
        tags["DateTimeOriginal"] = exif_dt(t)
        tags["OffsetTimeOriginal"] = PT_OFFSET
        tags["GPSDateStamp"] = (t + timedelta(hours=7)).strftime("%Y:%m:%d")
        tags["GPSTimeStamp"] = (t + timedelta(hours=7)).strftime("%H:%M:%S")
        lat, lon = yosemite_fix(i)
        photo = Photo(name, color=rng.choice(PALETTE), tags=tags, mtime=t)
        if i in missing_gps:
            for k in ("GPSLatitude", "GPSLongitude", "GPSDateStamp", "GPSTimeStamp"):
                tags.pop(k, None)
            photo.planted.append(("location_missing", {"lat": lat, "lon": lon}))
        elif i == invalid_lat:
            tags.update(gps_tags(95.5, lon))
            photo.planted.append(("location_invalid", {"lat": lat, "lon": lon}))
        elif i == outlier:
            tags.update(gps_tags(48.85, 2.35, t + timedelta(hours=7)))
            photo.planted.append(("location_outlier", {"lat": lat, "lon": lon}))
        else:
            tags.update(gps_tags(lat, lon, t + timedelta(hours=7)))
        photos.append(photo)

    # Canon S95 with the correct clock, interleaved (+2 min) with the iPhone.
    # It has no GPS, but a located iPhone shot within 15 min makes it
    # location_missing by the spec (same event, neighbour has a location).
    # Neighbours with planted GPS errors (missing, invalid, outlier) don't count.
    excluded = missing_gps | {invalid_lat, outlier}
    located = [(t, i) for i, t in enumerate(times) if i not in excluded]
    canon_n = 1001
    for i, t in enumerate(times):
        if i % 6 == 5:
            continue
        ct = t + timedelta(minutes=2)
        photo = Photo(
            f"trip/IMG_{canon_n:04d}.jpg", color=rng.choice(PALETTE),
            tags={**CANON, "DateTimeOriginal": exif_dt(ct)}, mtime=ct)
        nb = nearest_located(ct, located)
        if nb is not None:
            lat, lon = yosemite_fix(nb)
            photo.planted.append(("location_missing", {"lat": lat, "lon": lon}))
            photo.note = "gps-less camera"
        photos.append(photo)
        canon_n += 1
    return photos


def nearest_located(t: datetime, located: list[tuple[datetime, int]],
                    window: timedelta = timedelta(minutes=15)) -> int | None:
    """Index of the located photo closest in time to t, if within `window`."""
    if not located:
        return None
    tt, idx = min(located, key=lambda v: abs(v[0] - t))
    return idx if abs(tt - t) <= window else None


def plan_old(rng: random.Random) -> list[Photo]:
    """Nikon D5000, 30 frames DSC_0120..0149 over three days, no GPS.
    DSC_0145 and DSC_0146 carry the 2000-01-01 implausible date."""
    photos = []
    for i in range(30):
        seq = 120 + i
        day = NIKON_DAYS[i // 10]
        t = day.replace(hour=10) + timedelta(minutes=20 * (i % 10))
        photo = Photo(f"old/DSC_{seq:04d}.jpg", color=rng.choice(PALETTE),
                      tags={**NIKON, "DateTimeOriginal": exif_dt(t)}, mtime=t)
        if seq in (145, 146):
            bad = datetime(2000, 1, 1, 0, 0, seq - 140)
            photo.tags["DateTimeOriginal"] = exif_dt(bad)
            photo.planted.append(("date_implausible", None))
        photos.append(photo)
    return photos


def plan_screens(rng: random.Random) -> list[Photo]:
    names = ["10.11.12", "10.15.40", "12.00.01", "18.30.00", "21.05.59"]
    photos = []
    for hms in names:
        h, m, s = (int(x) for x in hms.split("."))
        t = SCREENSHOT_DAY.replace(hour=h, minute=m, second=s)
        photos.append(Photo(f"screens/Screenshot 2019-03-02 at {hms}.png",
                            kind="png", color=rng.choice(PALETTE), mtime=t))
    return photos


def plan_scans(rng: random.Random) -> list[Photo]:
    photos = []
    for k in range(1, 5):
        t = SCAN_DATE + timedelta(minutes=2 * k)
        photos.append(Photo(f"scans/scan_{k:04d}.jpg", color=rng.choice(PALETTE),
                            tags={**EPSON, "DateTimeOriginal": exif_dt(t)}, mtime=t))
    return photos


def plan_party(rng: random.Random) -> list[Photo]:
    """iPhone 6 (correct clock, GPS) plus a Canon S95 whose clock runs 9 h
    fast, shooting at the same moments (40 s after an iPhone shot)."""
    photos = []
    iphone_times = []
    for i in range(20):
        t = PARTY_START + timedelta(minutes=18 * i)
        iphone_times.append(t)
        lat, lon = berkeley_fix(i)
        tags = {**IPHONE, "DateTimeOriginal": exif_dt(t),
                "OffsetTimeOriginal": PT_OFFSET}
        tags.update(gps_tags(lat, lon, t + timedelta(hours=7)))
        photos.append(Photo(f"party/IMG_{201 + i:04d}.jpg", color=rng.choice(PALETTE),
                            tags=tags, mtime=t))

    canon_n = 2001
    for i, t in enumerate(iphone_times):
        if i % 4 == 3:
            continue
        true_t = t + timedelta(seconds=40)
        shown = true_t + CANON_CLOCK_SKEW
        photo = Photo(f"party/IMG_{canon_n:04d}.jpg", color=rng.choice(PALETTE),
                      tags={**CANON, "DateTimeOriginal": exif_dt(shown)}, mtime=shown)
        photo.planted.append(("date_shifted", {"date": iso(true_t)}))
        photos.append(photo)
        canon_n += 1
    return photos


def plan_misc(rng: random.Random) -> list[Photo]:
    c = rng.choice
    return [
        Photo("misc/IMG_20170704_101500.jpg", color=c(PALETTE),
              mtime=datetime(2017, 7, 4, 10, 15, 0),
              planted=[("date_missing", {"date": "2017-07-04T10:15:00"})]),
        Photo("misc/PXL_20190812_154501123.jpg", color=c(PALETTE),
              mtime=datetime(2019, 8, 12, 15, 45, 1),
              planted=[("date_missing", {"date": "2019-08-12T15:45:01"})]),
        Photo("misc/DSC_5555.jpg", color=c(PALETTE),
              mtime=datetime(2020, 1, 5, 12, 0, 0),
              planted=[("date_missing", None)]),
        Photo("misc/IMG_0999.jpg", color=c(PALETTE),
              tags={**IPHONE, "DateTimeOriginal": exif_dt(datetime(2009, 2, 1, 12, 0))},
              mtime=datetime(2014, 6, 1, 12, 0),
              planted=[("date_implausible", None)]),
        Photo("misc/IMG_7777.jpg", color=c(PALETTE),
              tags={**IPHONE, "DateTimeOriginal": exif_dt(datetime(2031, 5, 5, 12, 0))},
              mtime=datetime(2015, 6, 13, 12, 0),
              planted=[("date_implausible", None)]),
        Photo("misc/IMG_20160302_120000.jpg", color=c(PALETTE),
              tags={"DateTimeOriginal": exif_dt(datetime(2014, 11, 20, 9, 0, 0))},
              mtime=datetime(2016, 3, 2, 12, 0, 0),
              planted=[("date_mismatch", {"date": "2016-03-02T12:00:00"})]),
        _misc_gps_mismatch(),
        Photo("misc/IMG_0001_null.jpg", color=c(PALETTE),
              tags={**IPHONE, "DateTimeOriginal": exif_dt(datetime(2016, 5, 5, 10, 0)),
                    **gps_tags(0.0, 0.0)},
              mtime=datetime(2016, 5, 5, 10, 0),
              planted=[("location_invalid", None)]),
    ]


def _misc_gps_mismatch() -> Photo:
    """Local 12:00 PDT, but the GPS clock is 5h37m later than local+7h.
    The proposed date is the GPS UTC time minus 7 h, with the offset."""
    local = datetime(2015, 6, 13, 12, 0, 0)
    gps_utc = local + timedelta(hours=7, minutes=37 + 5 * 60)
    proposed_local = gps_utc - timedelta(hours=7)
    lat, lon = yosemite_fix(0)
    tags = {**IPHONE, "DateTimeOriginal": exif_dt(local),
            "OffsetTimeOriginal": PT_OFFSET, **gps_tags(lat, lon, gps_utc)}
    return Photo("misc/IMG_0555.jpg", color="silver", tags=tags, mtime=local,
                 planted=[("date_mismatch", {"date": iso(proposed_local, PT_OFFSET)})])


def plan(seed: int = SEED) -> list[Photo]:
    """All photos, in a fixed order. Pure: no I/O."""
    rng = random.Random(seed)
    photos: list[Photo] = []
    photos += plan_trip(rng)
    photos += plan_old(rng)
    photos += plan_screens(rng)
    photos += plan_scans(rng)
    photos += plan_party(rng)
    photos += plan_misc(rng)
    return photos


# --- writing ---------------------------------------------------------------

def check_outdir(outdir: Path) -> None:
    resolved = str(outdir.resolve())
    if resolved == LIBRARY_PREFIX or resolved.startswith(LIBRARY_PREFIX + "/"):
        raise ValueError(f"refusing to build a fixture under {LIBRARY_PREFIX}")
    if outdir.exists() and any(outdir.iterdir()):
        raise FileExistsError(f"{outdir} exists and is not empty; remove it first")


def magick_args(photo: Photo, path: Path) -> list[str]:
    if photo.kind == "png":
        size = "320x240"
        extra = ["-define", "png:exclude-chunks=date,time"]
    else:
        size = "32x24"
        extra = []
    return ["magick", "-size", size, f"xc:{photo.color}", *extra, "-strip", str(path)]


def write_images(outdir: Path, photos: list[Photo]) -> None:
    for p in photos:
        path = outdir / p.relpath
        path.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(magick_args(p, path), check=True, capture_output=True)


def exiftool_argfile(photos: list[Photo], outdir: Path) -> str:
    """One argument file for a group: each photo's tags then -execute."""
    lines: list[str] = []
    for p in photos:
        if not p.tags:
            continue
        lines.append("-overwrite_original")
        for tag, value in p.tags.items():
            lines.append(f"-{tag}={value}")
        lines.append(str(outdir / p.relpath))
        lines.append("-execute")
    return "\n".join(lines) + "\n"


def write_tags(outdir: Path, photos: list[Photo]) -> None:
    groups: dict[str, list[Photo]] = {}
    for p in photos:
        groups.setdefault(p.group, []).append(p)
    for group_photos in groups.values():
        text = exiftool_argfile(group_photos, outdir)
        if not text.strip():
            continue
        with tempfile.NamedTemporaryFile("w", suffix=".args", delete=False) as fh:
            fh.write(text)
            argfile = fh.name
        try:
            res = subprocess.run(["exiftool", "-charset", "filename=UTF8", "-@", argfile],
                                 capture_output=True, text=True)
        finally:
            os.unlink(argfile)
        if res.returncode != 0 or "Error" in res.stderr:
            raise RuntimeError(f"exiftool failed: {res.stderr or res.stdout}")


def set_mtimes(outdir: Path, photos: list[Photo]) -> None:
    for p in photos:
        if p.mtime is not None:
            ts = p.mtime.timestamp()
            os.utime(outdir / p.relpath, (ts, ts))


def truth_for(photos: list[Photo]) -> dict:
    planted = []
    for p in photos:
        for issue, proposed in p.planted:
            entry = {"asset_id": p.relpath, "issue": issue, "proposed": proposed}
            if p.note:
                entry["note"] = p.note
            planted.append(entry)
    planted_ids = {e["asset_id"] for e in planted}
    total = len(photos)
    return {"planted": planted, "clean_count": total - len(planted_ids), "files": total}


def build(outdir) -> dict:
    """Create the fixture under `outdir`, write the truth file beside it, and
    return the truth dict."""
    outdir = Path(outdir)
    check_outdir(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    photos = plan()
    write_images(outdir, photos)
    write_tags(outdir, photos)
    set_mtimes(outdir, photos)
    truth = truth_for(photos)
    truth_path = outdir.with_name(outdir.name + ".truth.json")
    truth_path.write_text(json.dumps(truth, indent=1, sort_keys=True) + "\n")
    return truth


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("outdir", type=Path, help="directory to create (must not exist or be empty)")
    args = ap.parse_args(argv)
    truth = build(args.outdir)
    print(f"wrote {truth['files']} files to {args.outdir}; "
          f"{len(truth['planted'])} planted errors; clean_count={truth['clean_count']}; "
          f"truth in {args.outdir.name}.truth.json", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
