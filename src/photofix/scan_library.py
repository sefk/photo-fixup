"""Scan a Photos library snapshot into Asset objects.

Read-only: the snapshot database is opened with mode=ro&immutable=1, exiftool
is only ever run for reading. Nothing is written under the library path.
"""
from __future__ import annotations

import sqlite3
import subprocess
import sys
import urllib.parse
from datetime import datetime, timedelta
from pathlib import Path

from photofix.exif import read_metadata
from photofix.filenames import looks_like_scan, looks_like_screenshot
from photofix.model import Asset, parse_exif_datetime, parse_gps_utc, parse_offset
from photofix.scan_folder import VIDEO_EXT, _SCAN_WORDS

# Photos stores dates as float seconds since 2001-01-01T00:00:00 UTC.
_APPLE_EPOCH = datetime(2001, 1, 1)

_QUERY = """
SELECT a.ZUUID, a.ZKIND, a.ZDATECREATED, a.ZLATITUDE, a.ZLONGITUDE,
       a.ZDIRECTORY, a.ZFILENAME, a.ZISDETECTEDSCREENSHOT, a.ZCLOUDLOCALSTATE,
       aa.ZTIMEZONEOFFSET, aa.ZEXIFTIMESTAMPSTRING, aa.ZORIGINALFILENAME,
       e.ZCAMERAMAKE, e.ZCAMERAMODEL
FROM ZASSET a
LEFT JOIN ZADDITIONALASSETATTRIBUTES aa ON aa.ZASSET = a.Z_PK
LEFT JOIN ZEXTENDEDATTRIBUTES e ON e.ZASSET = a.Z_PK
WHERE COALESCE(a.ZTRASHEDSTATE, 0) = 0
"""


def _ro_uri(path) -> str:
    return "file:" + urllib.parse.quote(str(Path(path).resolve()))


def open_snapshot(db_path) -> sqlite3.Connection:
    """Open a Photos.sqlite snapshot read-only (immutable: WAL mode)."""
    return sqlite3.connect(_ro_uri(db_path) + "?mode=ro&immutable=1", uri=True)


def make_snapshot(library, out_dir) -> str:
    """Copy <library>/database/Photos.sqlite into <out_dir>/snapshot/ via
    the sqlite3 CLI backup command. The source is only read. Returns dest."""
    library = Path(library).resolve()
    src = library / "database" / "Photos.sqlite"
    dest_dir = Path(out_dir) / "snapshot"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / "Photos.sqlite"
    # The dot-command and its argument must be a single argv entry: the CLI
    # would otherwise treat two positional args as two database files.
    subprocess.run(
        ["sqlite3", _ro_uri(src) + "?mode=ro", f".backup '{dest}'"],
        check=True,
    )
    return str(dest)


def _coord(value) -> float | None:
    """Photos uses -180.0 for 'no location'."""
    if value is None:
        return None
    value = float(value)
    return None if value == -180.0 else value


def _is_scan_name(filename: str, make, model) -> bool:
    if looks_like_scan(filename):
        return True
    for value in (make, model):
        if value and any(w in value.lower() for w in _SCAN_WORDS):
            return True
    return False


def _asset_from_row(row, library: Path) -> Asset:
    (zuuid, zkind, zdatecreated, zlat, zlon, zdirectory, zfilename,
     zshot, zlocal, tz_offset, exif_ts, orig_name, make, model) = row

    # Date: ZDATECREATED is UTC; `date` is the naive local wall time.
    date = None
    if zdatecreated is not None:
        utc = _APPLE_EPOCH + timedelta(seconds=float(zdatecreated))
        if tz_offset is not None:
            date = utc + timedelta(seconds=int(tz_offset))
        else:
            date = utc

    filename = orig_name or zfilename or ""
    kind = "video" if zkind == 1 else "photo"
    original = library / "originals" / (zdirectory or "") / (zfilename or "")
    local = bool(zlocal)

    return Asset(
        asset_id=zuuid,
        path=str(original),
        kind=kind,
        filename=filename,
        date=date,
        tz_offset=tz_offset,
        date_source="photos" if exif_ts else "file",
        exif_date=parse_exif_datetime(exif_ts),
        gps_utc=None,
        lat=_coord(zlat),
        lon=_coord(zlon),
        make=make,
        model=model,
        is_screenshot=bool(zshot == 1 or looks_like_screenshot(filename)),
        is_scan=_is_scan_name(filename, make, model),
        extra={"local": local},
    )


def _enrich_exif(assets: list[Asset], out_dir: Path, progress: bool) -> None:
    """Read the local originals with exiftool; set gps_utc and extra offsets."""
    local = [a for a in assets if a.extra.get("local")]
    if not local:
        return
    paths = [a.path for a in local]
    metas = read_metadata(paths, out_dir / "cache.sqlite", progress=progress)
    for asset in local:
        meta = metas.get(asset.path)
        if meta is None:
            continue  # exiftool could not read it: leave unenriched
        gps_date = meta.get("GPSDateStamp")
        gps_time = meta.get("GPSTimeStamp")
        asset.gps_utc = parse_gps_utc(gps_date, gps_time)
        if asset.tz_offset is None:
            for key in ("OffsetTimeOriginal", "OffsetTime"):
                offset = parse_offset(meta.get(key))
                if offset is not None:
                    asset.extra["exif_offset"] = offset
                    break


def scan_library(library, db, out_dir, exif: bool = True,
                 progress: bool = True) -> list[Asset]:
    """Read assets from a Photos database snapshot and enrich with exiftool.

    `library` is the .photoslibrary path (only used to locate originals);
    `db` is a Photos.sqlite snapshot opened read-only.
    """
    library = Path(library).resolve()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    conn = open_snapshot(db)
    try:
        rows = conn.execute(_QUERY).fetchall()
    finally:
        conn.close()

    assets = [_asset_from_row(row, library) for row in rows]

    if exif:
        _enrich_exif(assets, out_dir, progress)

    assets.sort(key=lambda a: a.asset_id)
    if progress:
        print(f"scan: {len(assets)} library assets", file=sys.stderr)
    return assets