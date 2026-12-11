"""Library mode: read a Photos database snapshot, then exiftool on originals.

The database is only ever opened read-only. The live library keeps
``Photos.sqlite`` open in WAL mode, so even a snapshot copy cannot be opened
with a plain ``mode=ro`` URI - ``immutable=1`` is required as well.
"""

from __future__ import annotations

import concurrent.futures
import json
import os
import sqlite3
import subprocess
import sys
import urllib.parse
from datetime import datetime, timezone

from .asset import Asset
from .scan_folder import (
    BATCH_SIZE,
    _device_is_scanner,
    _index_records,
    _record_key,
    _stat_key,
    _text,
    is_scan_name,
    is_screenshot_name,
    normalize_date,
)

# Core Data stores seconds since 2001-01-01T00:00:00Z.
CORE_DATA_EPOCH = 978307200

NO_LOCATION = -180.0

# ZDATECREATEDSOURCE values meaning "the capture date came from the file".
METADATA_DATE_SOURCES = frozenset({1, 2})

DATABASE_NAME = "Photos.sqlite"

CACHE_NAME = "library_exif.json"

QUERY = """
SELECT a.ZUUID, a.ZDIRECTORY, a.ZFILENAME, a.ZDATECREATED, a.ZLATITUDE, a.ZLONGITUDE,
       a.ZKIND, a.ZKINDSUBTYPE, a.ZISDETECTEDSCREENSHOT, a.ZWIDTH, a.ZHEIGHT,
       b.ZORIGINALFILENAME, b.ZTIMEZONEOFFSET, b.ZEXIFTIMESTAMPSTRING, b.ZDATECREATEDSOURCE,
       e.ZCAMERAMAKE, e.ZCAMERAMODEL
FROM ZASSET a
JOIN ZADDITIONALASSETATTRIBUTES b ON b.ZASSET = a.Z_PK
LEFT JOIN ZEXTENDEDATTRIBUTES e ON e.ZASSET = a.Z_PK
WHERE a.ZTRASHEDSTATE = 0
ORDER BY a.ZDATECREATED
"""


# --------------------------------------------------------------------------
# snapshot
# --------------------------------------------------------------------------


def _read_only_uri(path: str, immutable: bool) -> str:
    quoted = urllib.parse.quote(os.path.abspath(path))
    uri = f"file:{quoted}?mode=ro"
    return f"{uri}&immutable=1" if immutable else uri


def database_path(library: str) -> str:
    return os.path.join(library, "database", DATABASE_NAME)


def take_snapshot(library: str, dest_dir: str) -> str:
    """Copy the library's Photos.sqlite into ``dest_dir`` with the backup API.

    The source is opened read-only; nothing here can write to the library.
    Returns the path of the copy.
    """

    library_abs = os.path.abspath(library)
    source = database_path(library_abs)
    if not os.path.isfile(source):
        raise ValueError(f"no Photos database in {library}: {source}")

    dest_dir_abs = os.path.abspath(dest_dir)
    if dest_dir_abs == library_abs or dest_dir_abs.startswith(
        library_abs + os.sep
    ):
        raise ValueError(f"refusing to write inside the library: {dest_dir_abs}")

    os.makedirs(dest_dir_abs, exist_ok=True)
    dest = os.path.join(dest_dir_abs, DATABASE_NAME)
    src_conn = sqlite3.connect(_read_only_uri(source, immutable=False), uri=True)
    try:
        dst_conn = sqlite3.connect(dest)
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
    finally:
        src_conn.close()
    return dest


# --------------------------------------------------------------------------
# mapping a row to an Asset
# --------------------------------------------------------------------------


def original_path(library: str, directory: object, filename: object) -> str:
    """``<library>/originals/<ZDIRECTORY>/<ZFILENAME>`` (empty parts skipped)."""

    parts = [os.path.join(os.path.abspath(library), "originals")]
    folder = str(directory or "").strip().strip("/")
    if folder:
        parts.append(folder)
    name = str(filename or "").strip()
    if name:
        parts.append(name)
    return os.path.join(*parts)


def core_data_date(value: object, tz_offset: int | None = None) -> str | None:
    """Core Data seconds -> the naive local string Photos shows."""

    if value is None or isinstance(value, bool):
        return None
    try:
        epoch = float(value)
    except (TypeError, ValueError):
        return None
    seconds = epoch + CORE_DATA_EPOCH + int(tz_offset or 0)
    try:
        return datetime.fromtimestamp(seconds, tz=timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%S"
        )
    except (OverflowError, OSError, ValueError):
        return None


def _to_int(value: object) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _to_float(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def location(lat: object, lon: object) -> tuple[float | None, float | None]:
    """Photos' -180/-180 sentinel means "no location"."""

    latitude = _to_float(lat)
    longitude = _to_float(lon)
    if latitude is None or longitude is None:
        return None, None
    if latitude == NO_LOCATION and longitude == NO_LOCATION:
        return None, None
    return latitude, longitude


def asset_from_row(row: sqlite3.Row, library: str) -> Asset:
    """Build the Asset the owner sees for one ZASSET row."""

    stored_name = _text(row["ZFILENAME"])
    filename = _text(row["ZORIGINALFILENAME"]) or stored_name or ""
    path = original_path(library, row["ZDIRECTORY"], stored_name)

    tz_offset = _to_int(row["ZTIMEZONEOFFSET"])
    date = core_data_date(row["ZDATECREATED"], tz_offset)
    source = _to_int(row["ZDATECREATEDSOURCE"])
    date_source = "photos" if source in METADATA_DATE_SOURCES else "file"

    make = _text(row["ZCAMERAMAKE"])
    model = _text(row["ZCAMERAMODEL"])
    lat, lon = location(row["ZLATITUDE"], row["ZLONGITUDE"])

    names = {filename, stored_name or ""}
    screenshot = (
        _to_int(row["ZISDETECTEDSCREENSHOT"]) == 1
        or _to_int(row["ZKINDSUBTYPE"]) == 10
        or any(is_screenshot_name(n) for n in names)
    )
    scan = any(is_scan_name(n) for n in names) or _device_is_scanner(make, model)

    return Asset(
        asset_id=str(row["ZUUID"] or ""),
        path=path,
        filename=filename,
        kind="video" if _to_int(row["ZKIND"]) == 1 else "photo",
        make=make,
        model=model,
        date=date,
        tz_offset=tz_offset,
        date_source=date_source,
        exif_date=normalize_date(row["ZEXIFTIMESTAMPSTRING"]),
        lat=lat,
        lon=lon,
        width=_to_int(row["ZWIDTH"]),
        height=_to_int(row["ZHEIGHT"]),
        is_screenshot=screenshot,
        is_scan=scan,
    )


def read_rows(db: str) -> list[sqlite3.Row]:
    """Run the asset query against a snapshot, opened read-only."""

    conn = sqlite3.connect(_read_only_uri(db, immutable=True), uri=True)
    try:
        conn.row_factory = sqlite3.Row
        return list(conn.execute(QUERY))
    finally:
        conn.close()


# --------------------------------------------------------------------------
# exiftool on the originals (read-only)
# --------------------------------------------------------------------------

EXIF_TAGS = ["-GPSDateTime", "-Make", "-Model"]


def run_library_exiftool(paths: list[str]) -> list[dict]:
    """Read GPS time and camera for one batch of originals in one call.

    The seam tests replace; nothing else here runs a subprocess. ``-fast2``
    keeps the external drive seeking as little as possible.
    """

    if not paths:
        return []
    cmd = ["exiftool", "-json", "-n", "-fast2", *EXIF_TAGS,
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
    """Write the cache atomically, so an interrupted scan stays resumable."""

    os.makedirs(cache_dir, exist_ok=True)
    target = _cache_path(cache_dir)
    tmp = f"{target}.tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(cache, handle, separators=(",", ":"))
    os.replace(tmp, target)


def _entry_is_fresh(entry: object, stat: tuple[int, float]) -> bool:
    if not isinstance(entry, dict):
        return False
    try:
        return int(entry["size"]) == stat[0] and abs(
            float(entry["mtime"]) - stat[1]
        ) < 1e-6
    except (KeyError, TypeError, ValueError):
        return False


def _apply_entry(asset: Asset, entry: dict) -> None:
    asset.gps_utc = entry.get("gps_utc") or None
    # The database usually knows the camera; only fill gaps from the file.
    if not asset.make:
        asset.make = entry.get("make") or None
    if not asset.model:
        asset.model = entry.get("model") or None


def enrich_with_exiftool(assets: list[Asset], cache_dir: str,
                         progress: bool = True) -> int:
    """Fill gps_utc / make / model from the originals. Returns missing count."""

    cache = load_cache(cache_dir)
    pending: list[tuple[Asset, tuple[int, float]]] = []
    missing = 0

    for asset in assets:
        if not asset.asset_id:
            continue
        stat = _stat_key(asset.path)
        if stat is None:
            # iCloud keeps some originals offline; there is nothing to read.
            missing += 1
            continue
        entry = cache.get(asset.asset_id)
        if _entry_is_fresh(entry, stat):
            _apply_entry(asset, entry)
            continue
        pending.append((asset, stat))

    batches = [pending[i : i + BATCH_SIZE] for i in range(0, len(pending), BATCH_SIZE)]
    total = len(pending)
    done = 0

    if batches:
        # One subprocess per batch, four at a time: the drive is the bottleneck.
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            futures = {
                pool.submit(
                    run_library_exiftool, [asset.path for asset, _ in batch]
                ): batch
                for batch in batches
            }
            for future in concurrent.futures.as_completed(futures):
                batch = futures[future]
                try:
                    records = _index_records(future.result())
                except Exception as exc:  # a failed batch is simply retried
                    print(f"exiftool batch failed: {exc}", file=sys.stderr)
                    records = {}
                for asset, stat in batch:
                    record = records.get(_record_key(asset.path))
                    if record is None:
                        continue
                    entry = {
                        "size": stat[0],
                        "mtime": stat[1],
                        "gps_utc": normalize_date(record.get("GPSDateTime")),
                        "make": _text(record.get("Make")),
                        "model": _text(record.get("Model")),
                    }
                    cache[asset.asset_id] = entry
                    _apply_entry(asset, entry)
                save_cache(cache_dir, cache)
                done += len(batch)
                if progress:
                    print(f"exiftool {done}/{total}", file=sys.stderr, flush=True)

    if missing:
        print(
            f"{missing} of {len(assets)} originals not on disk, skipped",
            file=sys.stderr,
        )
    return missing


def scan_library(
    library: str,
    db: str,
    cache_dir: str,
    use_exiftool: bool = True,
    progress: bool = True,
) -> list[Asset]:
    """One Asset per non-trashed Photos asset, in creation-date order."""

    assets = [asset_from_row(row, library) for row in read_rows(db)]
    if use_exiftool:
        enrich_with_exiftool(assets, cache_dir, progress=progress)
    return assets
