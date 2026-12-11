"""Helpers to build synthetic photos with magick + exiftool.

Not a test module: pytest collects test_*.py files only.
"""
from __future__ import annotations

import os
import subprocess
from datetime import datetime
from pathlib import Path


def _run(cmd: list[str]) -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)} failed: {proc.stderr}")


def make_image(
    path,
    *,
    date: datetime | None = None,
    offset: str | None = None,
    gps: tuple[float, float] | None = None,
    gps_utc: datetime | None = None,
    make: str | None = None,
    model: str | None = None,
    description: str | None = None,
    mtime: datetime | None = None,
    color: str = "gray",
) -> Path:
    """Create a 64x48 JPEG (or PNG for .png suffix) with the given metadata.

    Only the tags that are given are set; exiftool is skipped entirely when
    nothing is set. Returns the Path.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    _run(["magick", "-size", "64x48", f"xc:{color}", str(path)])

    args: list[str] = []
    if date is not None:
        dt = date.strftime("%Y:%m:%d %H:%M:%S")
        args += ["-DateTimeOriginal=" + dt, "-CreateDate=" + dt]
    if offset is not None:
        args += ["-OffsetTimeOriginal=" + offset]
    if gps is not None:
        lat, lon = gps
        lat_ref = "S" if lat < 0 else "N"
        lon_ref = "W" if lon < 0 else "E"
        args += [
            "-GPSLatitude=" + str(abs(lat)),
            "-GPSLatitudeRef=" + lat_ref,
            "-GPSLongitude=" + str(abs(lon)),
            "-GPSLongitudeRef=" + lon_ref,
        ]
    if gps_utc is not None:
        args += [
            "-GPSDateStamp=" + gps_utc.strftime("%Y:%m:%d"),
            "-GPSTimeStamp=" + gps_utc.strftime("%H:%M:%S"),
        ]
    if make is not None:
        args += ["-Make=" + make]
    if model is not None:
        args += ["-Model=" + model]
    if description is not None:
        args += ["-ImageDescription=" + description]

    if args:
        _run(["exiftool", "-overwrite_original", "-q", *args, str(path)])

    if mtime is not None:
        ts = mtime.timestamp()
        os.utime(path, (ts, ts))

    return path