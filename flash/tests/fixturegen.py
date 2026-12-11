"""Build tiny synthetic photos for tests with magick + exiftool."""

from __future__ import annotations

import os
import subprocess
from datetime import datetime


def _exif_datetime(value: str) -> str:
    """``2011-07-04T03:12:09`` -> ``2011:07:04 03:12:09``."""

    date_part, _, time_part = value.replace(" ", "T").partition("T")
    return f"{date_part.replace('-', ':')} {time_part or '00:00:00'}"


def _epoch(value: str) -> float:
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%S").timestamp()


def make_photo(
    path: str,
    *,
    date: str | None = None,
    offset: str | None = None,
    gps: tuple[float, float] | None = None,
    gps_utc: str | None = None,
    make: str | None = "Canon",
    model: str | None = "Canon PowerShot S95",
    width: int = 64,
    height: int = 48,
    file_mtime: str | float | None = None,
) -> str:
    """Write a small JPEG at ``path`` with the requested metadata. Returns path."""

    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    subprocess.run(
        ["magick", "-size", f"{width}x{height}", "xc:gray", path], check=True,
        capture_output=True,
    )

    tags: list[str] = []
    if date:
        exif_date = _exif_datetime(date)
        tags += [f"-DateTimeOriginal={exif_date}", f"-CreateDate={exif_date}"]
    if offset:
        tags.append(f"-OffsetTimeOriginal={offset}")
    if gps:
        lat, lon = gps
        tags += [
            f"-GPSLatitude={abs(lat)}",
            f"-GPSLatitudeRef={'N' if lat >= 0 else 'S'}",
            f"-GPSLongitude={abs(lon)}",
            f"-GPSLongitudeRef={'E' if lon >= 0 else 'W'}",
        ]
    if gps_utc:
        date_part, _, time_part = gps_utc.replace(" ", "T").partition("T")
        tags += [
            f"-GPSDateStamp={date_part.replace('-', ':')}",
            f"-GPSTimeStamp={time_part or '00:00:00'}",
        ]
    if make is not None:
        tags.append(f"-Make={make}")
    if model is not None:
        tags.append(f"-Model={model}")

    if tags:
        subprocess.run(
            ["exiftool", "-overwrite_original", *tags, path], check=True,
            capture_output=True,
        )

    if file_mtime is not None:
        stamp = _epoch(file_mtime) if isinstance(file_mtime, str) else float(file_mtime)
        os.utime(path, (stamp, stamp))

    return path
