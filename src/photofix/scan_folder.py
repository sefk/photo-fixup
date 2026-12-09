"""Folder mode: walk a directory tree and read metadata with exiftool.

Nothing here knows about the Photos database. ``asset_id`` is the path
relative to the scanned folder, with "/" separators.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import unicodedata
from datetime import datetime

from .asset import Asset

EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".heic",
    ".png",
    ".tif",
    ".tiff",
    ".gif",
    ".mov",
    ".mp4",
    ".m4v",
    ".dng",
    ".cr2",
    ".nef",
    ".arw",
}

VIDEO_EXTENSIONS = {".mov", ".mp4", ".m4v"}

BATCH_SIZE = 200

CACHE_NAME = "folder_scan.json"

# exiftool tags to read, in one batched call.
TAGS = [
    "-DateTimeOriginal",
    "-CreateDate",
    "-OffsetTimeOriginal",
    "-OffsetTime",
    "-GPSDateTime",
    "-GPSLatitude",
    "-GPSLongitude",
    "-Make",
    "-Model",
    "-Software",
    "-ImageWidth",
    "-ImageHeight",
    "-FileModifyDate",
    "-MIMEType",
    "-UserComment",
]

SCAN_DATE_FORMAT = "%Y-%m-%dT%H:%M:%S"

_SCAN_TS = re.compile(
    r"^\s*(\d{4})[-:](\d{1,2})[-:](\d{1,2})[T ](\d{1,2}):(\d{1,2})(?::(\d{1,2}))?"
)

_OFFSET_RE = re.compile(r"^([+-])(\d{1,2}):?(\d{2})$")

_SCREENSHOT_WORDS = ("screenshot", "screen shot")
_SCAN_WORDS = ("scan", "epson perfection", "canoscan", "fujitsu", "scansnap")


# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------


def normalize_date(value: object) -> str | None:
    """Normalize any exiftool date-ish value to ``YYYY-MM-DDTHH:MM:SS``.

    Sub-seconds and trailing UTC offsets are dropped, since the naive local
    part is what the owner sees. Unset/invalid dates (``0000:00:00 00:00:00``,
    empty strings) come back as ``None``.
    """

    if value is None:
        return None
    if isinstance(value, datetime):
        return value.strftime(SCAN_DATE_FORMAT)
    text = str(value).strip()
    if not text:
        return None
    m = _SCAN_TS.match(text)
    if not m:
        return None
    year, month, day, hour, minute = (int(m.group(i)) for i in (1, 2, 3, 4, 5))
    second = int(m.group(6) or 0)
    if month < 1 or month > 12 or day < 1 or day > 31:
        return None
    if hour > 23 or minute > 59 or second > 59:
        return None
    return f"{year:04d}-{month:02d}-{day:02d}T{hour:02d}:{minute:02d}:{second:02d}"


def parse_offset(value: object) -> int | None:
    """Seconds east of UTC from an offset like ``-07:00`` (None if unknown)."""

    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    text = str(value).strip()
    if not text or text.upper() == "Z":
        return 0 if text else None
    m = _OFFSET_RE.match(text.replace(" ", ""))
    if not m:
        return None
    sign, hours, minutes = m.group(1), int(m.group(2)), int(m.group(3))
    total = hours * 3600 + minutes * 60
    return -total if sign == "-" else total


def _to_float(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _to_int(value: object) -> int | None:
    number = _to_float(value)
    return None if number is None else int(number)


def _text(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def local_naive(epoch_seconds: float) -> str:
    return datetime.fromtimestamp(epoch_seconds).strftime(SCAN_DATE_FORMAT)


# --------------------------------------------------------------------------
# walking
# --------------------------------------------------------------------------


def list_media_files(root: str) -> list[tuple[str, str]]:
    """Return ``(asset_id, absolute path)`` for every candidate file, sorted."""

    found: list[tuple[str, str]] = []
    root_abs = os.path.abspath(root)
    for dirpath, dirnames, filenames in os.walk(root_abs):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for name in filenames:
            if name.startswith("."):
                continue
            if os.path.splitext(name)[1].lower() not in EXTENSIONS:
                continue
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, root_abs).replace(os.sep, "/")
            found.append((rel, path))
    found.sort(key=lambda item: item[0])
    return found


# --------------------------------------------------------------------------
# exiftool
# --------------------------------------------------------------------------


def run_exiftool(paths: list[str]) -> list[dict]:
    """Read metadata for ``paths`` in one batched exiftool call.

    Split out as the seam tests replace; nothing else here talks to
    subprocess. Returns the parsed JSON records (unreadable files simply have
    no record).
    """

    if not paths:
        return []
    cmd = ["exiftool", "-json", "-n", "-api", "QuickTimeUTC", *TAGS,
           "-d", "%Y-%m-%dT%H:%M:%S", *paths]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    out = proc.stdout.strip()
    if not out:
        return []
    try:
        records = json.loads(out)
    except json.JSONDecodeError:
        return []
    if isinstance(records, dict):
        records = [records]
    return [r for r in records if isinstance(r, dict)]


def _record_key(path_or_name: object) -> str:
    text = str(path_or_name or "")
    return unicodedata.normalize("NFC", os.path.abspath(text))


def _index_records(records: list[dict]) -> dict[str, dict]:
    indexed: dict[str, dict] = {}
    for record in records:
        key = _record_key(record.get("SourceFile"))
        indexed.setdefault(key, record)
    return indexed


# --------------------------------------------------------------------------
# mapping
# --------------------------------------------------------------------------


def kind_for(path: str, mime_type: object = None) -> str:
    mime = str(mime_type or "")
    if mime.startswith("video/"):
        return "video"
    if mime.startswith("image/"):
        return "photo"
    ext = os.path.splitext(path)[1].lower()
    return "video" if ext in VIDEO_EXTENSIONS else "photo"


def is_screenshot_name(name: str) -> bool:
    lowered = name.lower().replace("-", " ")
    return any(word in lowered for word in _SCREENSHOT_WORDS)


def is_scan_name(name: str) -> bool:
    return "scan" in name.lower()


def _device_is_scanner(*values: object) -> bool:
    for value in values:
        text = str(value or "").lower()
        if not text:
            continue
        if any(word in text for word in _SCAN_WORDS):
            return True
    return False


def asset_from_record(record: dict, root: str, path: str) -> Asset:
    """Build an Asset from one exiftool record."""

    root_abs = os.path.abspath(root)
    rel = os.path.relpath(path, root_abs).replace(os.sep, "/")
    filename = os.path.basename(path)

    kind = kind_for(path, record.get("MIMEType"))
    exif_date = normalize_date(record.get("DateTimeOriginal")) or normalize_date(
        record.get("CreateDate")
    )
    file_mtime = normalize_date(record.get("FileModifyDate"))

    if exif_date:
        date, date_source = exif_date, "quicktime" if kind == "video" else "exif"
    elif file_mtime:
        date, date_source = file_mtime, "file"
    else:
        date, date_source = None, "none"

    tz_offset = parse_offset(record.get("OffsetTimeOriginal"))
    if tz_offset is None:
        tz_offset = parse_offset(record.get("OffsetTime"))

    make = _text(record.get("Make"))
    model = _text(record.get("Model"))
    user_comment = str(record.get("UserComment") or "").strip().lower()

    screenshot = is_screenshot_name(filename) or user_comment == "screenshot"
    scan = is_scan_name(filename) or _device_is_scanner(make, model)

    return Asset(
        asset_id=rel,
        path=path,
        filename=filename,
        kind=kind,
        make=make,
        model=model,
        software=_text(record.get("Software")),
        date=date,
        tz_offset=tz_offset,
        date_source=date_source,
        exif_date=exif_date,
        gps_utc=normalize_date(record.get("GPSDateTime")),
        lat=_to_float(record.get("GPSLatitude")),
        lon=_to_float(record.get("GPSLongitude")),
        width=_to_int(record.get("ImageWidth")),
        height=_to_int(record.get("ImageHeight")),
        is_screenshot=screenshot,
        is_scan=scan,
        file_mtime=file_mtime,
    )


def fallback_asset(path: str, root: str) -> Asset:
    """An asset for a file exiftool could not read, dated by the filesystem."""

    root_abs = os.path.abspath(root)
    rel = os.path.relpath(path, root_abs).replace(os.sep, "/")
    filename = os.path.basename(path)
    mtime: str | None = None
    try:
        mtime = local_naive(os.stat(path).st_mtime)
    except OSError:
        pass
    return Asset(
        asset_id=rel,
        path=path,
        filename=filename,
        kind=kind_for(path),
        date=mtime,
        date_source="file" if mtime else "none",
        file_mtime=mtime,
        is_screenshot=is_screenshot_name(filename),
        is_scan=is_scan_name(filename),
    )


# --------------------------------------------------------------------------
# cache
# --------------------------------------------------------------------------


def _cache_path(cache_dir: str) -> str:
    return os.path.join(cache_dir, CACHE_NAME)


def load_cache(cache_dir: str) -> dict:
    try:
        with open(_cache_path(cache_dir), encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_cache(cache_dir: str, cache: dict) -> None:
    os.makedirs(cache_dir, exist_ok=True)
    target = _cache_path(cache_dir)
    tmp = f"{target}.tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(cache, handle, separators=(",", ":"))
    os.replace(tmp, target)


def _stat_key(path: str) -> tuple[int, float] | None:
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_size, st.st_mtime


# --------------------------------------------------------------------------
# scan
# --------------------------------------------------------------------------


def scan_folder(root: str, cache_dir: str, progress: bool = True) -> list[Asset]:
    """Scan ``root`` and return one Asset per media file, sorted by asset_id."""

    root_abs = os.path.abspath(root)
    files = list_media_files(root_abs)
    total = len(files)

    cache = load_cache(cache_dir)
    assets: dict[str, Asset] = {}
    pending: list[tuple[str, str]] = []

    for rel, path in files:
        stat = _stat_key(path)
        entry = cache.get(rel)
        if stat is not None and isinstance(entry, dict) and entry.get("asset"):
            cached_stat = entry.get("size"), entry.get("mtime")
            try:
                fresh = (
                    int(cached_stat[0]) == stat[0]
                    and abs(float(cached_stat[1]) - stat[1]) < 1e-6
                )
            except (TypeError, ValueError):
                fresh = False
            if fresh:
                assets[rel] = Asset.from_dict(entry["asset"])
                continue
        pending.append((rel, path))

    done = len(assets)
    for start in range(0, len(pending), BATCH_SIZE):
        batch = pending[start : start + BATCH_SIZE]
        records = _index_records(run_exiftool([path for _, path in batch]))
        for rel, path in batch:
            record = records.get(_record_key(path))
            stat = _stat_key(path)
            if record is None:
                # Unreadable file: report it from the filesystem, but do not
                # cache it so a later run gets another try.
                asset = fallback_asset(path, root_abs)
                cache.pop(rel, None)
            else:
                asset = asset_from_record(record, root_abs, path)
                if stat is None:
                    cache.pop(rel, None)
                else:
                    cache[rel] = {
                        "size": stat[0],
                        "mtime": stat[1],
                        "asset": asset.to_dict(),
                    }
            assets[rel] = asset
        save_cache(cache_dir, cache)
        done += len(batch)
        if progress:
            print(
                f"scanned {min(done, total)}/{total} files",
                file=sys.stderr,
                flush=True,
            )

    # Every change to the cache was already saved with its batch, so a fully
    # cached scan does not rewrite it.
    return [assets[rel] for rel, _ in files if rel in assets]
