"""Scan a directory tree into Asset objects, using the exif cache."""
from __future__ import annotations

import os
import sys
from datetime import datetime
from pathlib import Path

from photofix.exif import read_metadata
from photofix.filenames import looks_like_scan, looks_like_screenshot
from photofix.model import Asset, parse_exif_datetime, parse_offset

MEDIA_EXT = {
    "jpg", "jpeg", "heic", "heif", "png", "tif", "tiff", "gif", "webp",
    "dng", "cr2", "cr3", "nef", "arw", "raf", "orf", "rw2",
    "mov", "mp4", "m4v", "avi", "3gp", "mts",
}

VIDEO_EXT = {"mov", "mp4", "m4v", "avi", "3gp", "mts"}

_SCAN_WORDS = ("scan", "perfection", "canoscan", "scansnap")


def _is_media(path: Path) -> bool:
    return path.suffix.lower().lstrip(".") in MEDIA_EXT


def list_media(root: str | os.PathLike, out_dir: str | os.PathLike | None = None) -> list[str]:
    """Sorted absolute paths of media files under root.

    Skips hidden files and directories (leading "."), and the out dir when it
    sits inside root.
    """
    root = Path(root).resolve()
    out_resolved = Path(out_dir).resolve() if out_dir else None
    found: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        here = Path(dirpath)
        if out_resolved is not None:
            try:
                if here == out_resolved:
                    dirnames[:] = []
                    continue
            except OSError:
                pass
        for name in filenames:
            if name.startswith("."):
                continue
            path = here / name
            if _is_media(path):
                found.append(str(path.resolve()))
    found.sort()
    return found


def _str_or_none(meta: dict, key: str) -> str | None:
    value = meta.get(key)
    if value is None:
        return None
    value = str(value).strip()
    return value or None


def _video_date(meta: dict) -> tuple[datetime | None, int | None]:
    """Wall time and offset for a video's CreationDate, else None."""
    creation = _str_or_none(meta, "CreationDate")
    if creation:
        # QuickTime carries its own offset, e.g. 2011:11:16 15:50:35-08:00
        wall = parse_exif_datetime(creation)
        if wall is not None:
            offset = parse_offset(creation[19:].strip()) if len(creation) > 19 else None
            return wall, offset
    qt = parse_exif_datetime(_str_or_none(meta, "CreateDate"))
    if qt is not None:
        return qt, 0
    return None, None


def asset_from_meta(root: str | os.PathLike, abs_path: str, meta: dict) -> Asset:
    """Build an Asset from exiftool metadata for one file."""
    root = Path(root).resolve()
    path = Path(abs_path)
    rel = path.relative_to(root).as_posix()
    filename = path.name
    kind = "video" if path.suffix.lower().lstrip(".") in VIDEO_EXT else "photo"

    # GPS: keep junk values (0,0, 999, ...) as-is; missing -> None
    lat = meta.get("GPSLatitude")
    lon = meta.get("GPSLongitude")
    lat = float(lat) if isinstance(lat, (int, float)) else None
    lon = float(lon) if isinstance(lon, (int, float)) else None

    gps_utc = None
    gps_date = _str_or_none(meta, "GPSDateStamp")
    gps_time = _str_or_none(meta, "GPSTimeStamp")
    if gps_date and gps_time:
        gps_utc = parse_exif_datetime(f"{gps_date} {gps_time}")

    make = _str_or_none(meta, "Make")
    model = _str_or_none(meta, "Model")

    # Date handling
    embedded = None
    # Videos: QuickTime CreateDate is UTC, so it must not be read as local
    # wall time here; _video_date handles CreationDate / CreateDate.
    date_keys = ("DateTimeOriginal",) if kind == "video" else ("DateTimeOriginal", "CreateDate")
    for key in date_keys:
        embedded = parse_exif_datetime(_str_or_none(meta, key))
        if embedded is not None:
            break
    offset = None
    for key in ("OffsetTimeOriginal", "OffsetTime"):
        offset = parse_offset(_str_or_none(meta, key))
        if offset is not None:
            break

    if embedded is not None:
        date = embedded
        tz_offset = offset
        date_source = "exif"
        exif_date = embedded
    elif kind == "video":
        vdate, voffset = _video_date(meta)
        if vdate is not None:
            date, tz_offset = vdate, voffset
            date_source = "quicktime"
            exif_date = vdate
        else:
            date, tz_offset, date_source, exif_date = None, None, "file", None
    else:
        date = None
        tz_offset = None
        date_source = "file"
        exif_date = None

    if date is None:
        fmd_raw = _str_or_none(meta, "FileModifyDate")
        fmdt = parse_exif_datetime(fmd_raw)
        if fmdt is not None:
            date = fmdt
            tz_offset = parse_offset(fmd_raw[19:].strip()) if fmd_raw and len(fmd_raw) > 19 else None
            date_source = "file"

    # Screenshot / scan heuristics
    is_screenshot = looks_like_screenshot(filename)
    for key in ("ImageDescription", "Software"):
        value = _str_or_none(meta, key) or ""
        if "screenshot" in value.lower():
            is_screenshot = True

    is_scan = looks_like_scan(filename)
    if not is_scan:
        for value in (make, model):
            if value and any(w in value.lower() for w in _SCAN_WORDS):
                is_scan = True
                break

    file_mtime = None
    try:
        file_mtime = datetime.fromtimestamp(os.stat(abs_path).st_mtime)
    except OSError:
        pass

    return Asset(
        asset_id=rel,
        path=str(path.resolve()),
        kind=kind,
        filename=filename,
        date=date,
        tz_offset=tz_offset,
        date_source=date_source,
        exif_date=exif_date,
        gps_utc=gps_utc,
        lat=lat,
        lon=lon,
        make=make,
        model=model,
        is_screenshot=is_screenshot,
        is_scan=is_scan,
        file_mtime=file_mtime,
    )


def scan_folder(root, out_dir, progress: bool = True) -> list[Asset]:
    """Scan a folder tree: returns Assets sorted by asset_id."""
    root = Path(root).resolve()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_path = out_dir / "cache.sqlite"

    paths = list_media(root, out_dir)
    metas = read_metadata(paths, cache_path, progress=progress)

    assets = []
    for p in paths:
        meta = metas.get(p)
        if meta is None:
            continue
        assets.append(asset_from_meta(root, p, meta))
    assets.sort(key=lambda a: a.asset_id)
    if progress:
        print(f"scan: {len(assets)} media files", file=sys.stderr)
    return assets