"""Folder-mode scanner: a directory tree of photos/videos -> list[Asset]."""
from __future__ import annotations

import os
import re
from datetime import datetime, timedelta, timezone
from typing import Callable

from . import exiftool
from .model import Asset

EXTENSIONS = {
    "jpg", "jpeg", "heic", "heif", "png", "tif", "tiff", "dng", "cr2", "nef",
    "arw", "raf", "orf", "gif", "webp", "mov", "mp4", "m4v", "avi", "3gp",
}
VIDEO_EXTENSIONS = {"mov", "mp4", "m4v", "avi", "3gp"}
SCAN_WORDS = ("scan", "epson", "perfection", "photomyne")

_DT_RE = re.compile(
    r"^\s*(\d{4})[:\-](\d{2})[:\-](\d{2})[ T](\d{2}):(\d{2}):(\d{2})(?:\.\d+)?\s*"
    r"(Z|[+-]\d{2}:?\d{2})?\s*$")
_OFF_RE = re.compile(r"^\s*(Z|[+-])(\d{2})?:?(\d{2})?\s*$")


# ---------------------------------------------------------------- tag access

def _split(key: str) -> tuple[str, str]:
    g, _, n = key.rpartition(":")
    return g, n


def _find(tags: dict, name: str, groups: tuple[str, ...] | None = None,
          exclude: tuple[str, ...] = ()):
    """Value of tag `name`. `groups` restricts to / orders those groups
    (first match wins); ungrouped keys count as group ""."""
    found = {}
    for k, v in tags.items():
        g, n = _split(k)
        if n != name or g in exclude:
            continue
        found.setdefault(g, v)
    if groups is not None:
        for g in groups:
            if g in found:
                return found[g]
        return None
    for g in ("", "EXIF", "Composite", "XMP", "QuickTime"):
        if g in found:
            return found[g]
    return next(iter(found.values()), None)


def _str(v) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    return s or None


def parse_offset(s) -> int | None:
    """"+09:00" -> 32400; "Z" -> 0; junk -> None."""
    s = _str(s)
    if not s:
        return None
    m = _OFF_RE.match(s)
    if not m:
        return None
    if m.group(1) == "Z":
        return 0
    sign = 1 if m.group(1) == "+" else -1
    if m.group(2) is None:
        return None
    return sign * (int(m.group(2)) * 3600 + int(m.group(3) or 0) * 60)


def parse_dt(s) -> tuple[datetime, int | None] | None:
    """Parse "YYYY:MM:DD HH:MM:SS[.f][offset]" -> (naive wall clock, offset s).
    Zero dates, empty strings and impossible dates give None."""
    s = _str(s)
    if not s:
        return None
    m = _DT_RE.match(s)
    if not m:
        return None
    y, mo, d, h, mi, se = (int(x) for x in m.groups()[:6])
    if y == 0 or mo == 0 or d == 0:
        return None
    try:
        dt = datetime(y, mo, d, h, mi, se)
    except ValueError:
        return None
    return dt, (parse_offset(m.group(7)) if m.group(7) else None)


def _num(v) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _int(v) -> int | None:
    n = _num(v)
    return int(n) if n is not None else None


def _gps_datetime(tags: dict) -> datetime | None:
    p = parse_dt(_find(tags, "GPSDateTime"))
    if p is None:
        date = _str(_find(tags, "GPSDateStamp"))
        ts = _str(_find(tags, "GPSTimeStamp"))
        if date and ts:
            p = parse_dt(f"{date.replace('/', ':')} {ts}")
    if p is None:
        return None
    return p[0].replace(tzinfo=timezone.utc)


# ---------------------------------------------------------------- asset build

def _capture_date(tags: dict, is_video: bool):
    """-> (naive date, tz_offset, source) or None."""
    qt = ("QuickTime",)
    non_qt = ("QuickTime", "Track1", "Track2", "Media1", "Media2")
    off = parse_offset(_find(tags, "OffsetTimeOriginal"))
    if off is None:
        off = parse_offset(_find(tags, "OffsetTime"))
    for name in ("DateTimeOriginal", "CreateDate"):
        p = parse_dt(_find(tags, name, exclude=non_qt))
        if p:
            return p[0], (p[1] if p[1] is not None else off), name
    if is_video:
        p = parse_dt(_find(tags, "CreationDate", groups=qt))
        if p:
            return p[0], (p[1] if p[1] is not None else off), "QuickTime:CreationDate"
        p = parse_dt(_find(tags, "CreateDate", groups=qt))
        if p:
            utc, o = p[0], (p[1] if p[1] is not None else off)
            if o is None:
                return utc, 0, "QuickTime:CreateDate"
            return utc + timedelta(seconds=o), o, "QuickTime:CreateDate"
    return None


def _is_scan(tags: dict, filename: str) -> bool:
    fields = [_str(_find(tags, n)) for n in ("Make", "Model", "Software", "ImageDescription")]
    text = " ".join(f for f in fields if f).lower()
    if any(w in text for w in SCAN_WORDS):
        return True
    return "scan" in filename.lower()


def _is_screenshot(tags: dict, filename: str, make: str | None) -> bool:
    if make:
        return False
    low = filename.lower()
    is_png = low.endswith(".png") or _str(_find(tags, "MIMEType")) == "image/png"
    if is_png:
        comment = _str(_find(tags, "UserComment"))
        if "screenshot" in low or "screen shot" in low or comment == "Screenshot":
            return True
    return low.startswith("screenshot")


def tags_to_asset(tags: dict, root: str) -> Asset:
    """Pure conversion of one exiftool -G0 dict into an Asset."""
    src = tags["SourceFile"]
    path = src if os.path.isabs(src) else os.path.abspath(os.path.join(root, src))
    rel = os.path.relpath(path, os.path.abspath(root)).replace(os.sep, "/")
    filename = _str(_find(tags, "FileName", groups=("File", ""))) or os.path.basename(path)

    mime = _str(_find(tags, "MIMEType")) or ""
    ext = os.path.splitext(filename)[1].lstrip(".").lower()
    is_video = mime.startswith("video/") or (not mime and ext in VIDEO_EXTENSIONS)

    make = _str(_find(tags, "Make"))
    model = _str(_find(tags, "Model"))

    fm = parse_dt(_find(tags, "FileModifyDate"))
    file_date = fm[0] if fm else None

    cap = _capture_date(tags, is_video)
    if cap:
        date, tz_offset, source = cap
        exif_date, from_meta = date, True
    else:
        date, tz_offset, source = file_date, None, "file"
        exif_date, from_meta = None, False

    lat = _num(_find(tags, "GPSLatitude", groups=("Composite", "", "EXIF", "QuickTime", "XMP")))
    lon = _num(_find(tags, "GPSLongitude", groups=("Composite", "", "EXIF", "QuickTime", "XMP")))

    extra = {"date_source": source}
    software = _str(_find(tags, "Software"))
    if software:
        extra["Software"] = software
    subsec = _str(_find(tags, "SubSecTimeOriginal"))
    if subsec:
        extra["SubSecTimeOriginal"] = subsec

    return Asset(
        asset_id=rel, path=path, filename=filename,
        kind="video" if is_video else "photo",
        make=make, model=model,
        date=date, tz_offset=tz_offset, date_from_metadata=from_meta,
        exif_date=exif_date, gps_datetime=_gps_datetime(tags),
        lat=lat, lon=lon, file_date=file_date,
        is_screenshot=_is_screenshot(tags, filename, make),
        is_scan=_is_scan(tags, filename),
        width=_int(_find(tags, "ImageWidth")), height=_int(_find(tags, "ImageHeight")),
        extra=extra,
    )


# ---------------------------------------------------------------- scanning

def find_files(root: str) -> list[str]:
    """Absolute paths of media files under root, sorted, hidden/AppleDouble skipped."""
    root = os.path.abspath(root)
    out: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for fn in sorted(filenames):
            if fn.startswith("."):
                continue
            if os.path.splitext(fn)[1].lstrip(".").lower() in EXTENSIONS:
                out.append(os.path.join(dirpath, fn))
    return out


def _stat_fallback(path: str) -> dict:
    """Minimal tags for a file exiftool could not read: file date only."""
    d = {"SourceFile": path, "File:FileName": os.path.basename(path)}
    try:
        mt = datetime.fromtimestamp(os.stat(path).st_mtime)
        d["File:FileModifyDate"] = mt.strftime("%Y:%m:%d %H:%M:%S")
    except OSError:
        pass
    return d


def scan_folder(root: str, out_dir: str,
                progress: Callable[[int, int], None] | None = None) -> list[Asset]:
    root = os.path.abspath(root)
    os.makedirs(out_dir, exist_ok=True)
    paths = find_files(root)
    cache = exiftool.TagCache(os.path.join(out_dir, "cache.sqlite"))
    try:
        tag_map = exiftool.cached_read(paths, cache, progress=progress)
    finally:
        cache.close()
    return [tags_to_asset(tag_map.get(p) or _stat_fallback(p), root) for p in paths]
