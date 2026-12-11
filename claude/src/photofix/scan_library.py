"""Library-mode scanner: read a Photos.sqlite snapshot into a list of Assets.

Read-only with respect to the Photos library. `take_snapshot` only ever reads
the library database (mode=ro) and writes a backup at `dest`, which must not
live inside the library.
"""
from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable
from urllib.parse import quote

from photofix.model import Asset, iso

APPLE_EPOCH_OFFSET = 978307200  # seconds from 1970-01-01 to 2001-01-01 UTC
_EPOCH = datetime(2001, 1, 1)
NO_LOCATION = -180.0
PROGRESS_EVERY = 5000
SCAN_WORDS = ("scan", "epson", "perfection", "canoscan", "scansnap", "photomyne")

QUERY = """
SELECT a.Z_PK, a.ZUUID, a.ZDIRECTORY, a.ZFILENAME, a.ZDATECREATED,
       a.ZLATITUDE, a.ZLONGITUDE, a.ZKIND, a.ZISDETECTEDSCREENSHOT,
       a.ZADDEDDATE, a.ZWIDTH, a.ZHEIGHT, a.ZHIDDEN,
       aa.ZORIGINALFILENAME, aa.ZTIMEZONEOFFSET, aa.ZDATECREATEDSOURCE,
       aa.ZEXIFTIMESTAMPSTRING, aa.ZGPSHORIZONTALACCURACY,
       ea.ZCAMERAMAKE, ea.ZCAMERAMODEL, ea.ZDATECREATED AS EA_DATECREATED
FROM ZASSET a
LEFT JOIN ZADDITIONALASSETATTRIBUTES aa ON aa.ZASSET = a.Z_PK
LEFT JOIN ZEXTENDEDATTRIBUTES ea ON ea.ZASSET = a.Z_PK
WHERE COALESCE(a.ZTRASHEDSTATE, 0) != 1
ORDER BY a.Z_PK
"""


def _ro_uri(path: str, immutable: bool = False) -> str:
    q = "mode=ro&immutable=1" if immutable else "mode=ro"
    return f"file:{quote(str(path), safe='/')}?{q}"


def _under(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def take_snapshot(library: str, dest: str) -> str:
    """Back up `<library>/database/Photos.sqlite` to `dest` without writing to the library."""
    lib = Path(library).expanduser().resolve()
    out = Path(dest).expanduser().resolve()
    if _under(out, lib):
        raise ValueError(f"snapshot destination is inside the library: {out}")
    src_db = lib / "database" / "Photos.sqlite"
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp")
    if tmp.exists():
        tmp.unlink()
    src = sqlite3.connect(_ro_uri(src_db), uri=True)
    try:
        dst = sqlite3.connect(str(tmp))
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    os.replace(tmp, out)
    return str(out)


def _apple_date(secs) -> datetime | None:
    if secs is None:
        return None
    return _EPOCH + timedelta(seconds=float(secs))


def _local(utc: datetime | None, tz_offset: int | None) -> datetime | None:
    if utc is None:
        return None
    if tz_offset is None:
        return utc
    return utc + timedelta(seconds=tz_offset)


def _parse_exif(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.strptime(s.strip(), "%Y:%m:%d %H:%M:%S")
    except ValueError:
        return None


def _coord(v) -> float | None:
    if v is None or float(v) == NO_LOCATION:
        return None
    return float(v)


def _is_scan(make: str | None, model: str | None, filename: str) -> bool:
    hay = f"{make or ''} {model or ''} {filename}".lower()
    return any(w in hay for w in SCAN_WORDS)


def _is_screenshot(flag, filename: str) -> bool:
    return bool(flag) or "screenshot" in filename.lower()


def row_to_asset(row, library: str) -> Asset:
    (_pk, uuid, directory, fname, created, lat, lon, kind, screenshot_flag,
     added, width, height, hidden, orig_name, tz_offset, date_source,
     exif_str, gps_acc, make, model, ea_created) = row
    filename = orig_name or fname or ""
    utc = _apple_date(created)
    if tz_offset is None:
        date = utc
    else:
        date = _local(utc, int(tz_offset))
    from_meta = date_source in (1, 2)
    path = str(Path(library) / "originals" / (directory or "") / (fname or ""))
    ext_date = _apple_date(ea_created)
    return Asset(
        asset_id=uuid,
        path=path,
        filename=filename,
        kind="video" if kind == 1 else "photo",
        make=make,
        model=model,
        date=date,
        tz_offset=None if tz_offset is None else int(tz_offset),
        date_from_metadata=from_meta,
        exif_date=_parse_exif(exif_str),
        gps_datetime=None,
        lat=_coord(lat),
        lon=_coord(lon),
        file_date=_local(_apple_date(added), None if tz_offset is None else int(tz_offset)),
        is_screenshot=_is_screenshot(screenshot_flag, filename),
        is_scan=_is_scan(make, model, filename),
        width=width,
        height=height,
        extra={
            "hidden": bool(hidden),
            "gps_accuracy": None if gps_acc is None else float(gps_acc),
            "extended_date": iso(ext_date, None),
        },
    )


def scan_library(
    library: str,
    db: str | None,
    out_dir: str,
    progress: Callable[[int], None] | None = None,
) -> list[Asset]:
    """Read every non-trashed asset from the Photos database into Assets.

    With `db` None a snapshot is taken into `out_dir/Photos.sqlite` first.
    """
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    if db is None:
        db = take_snapshot(library, str(out / "Photos.sqlite"))
    conn = sqlite3.connect(_ro_uri(os.path.abspath(db), immutable=True), uri=True)
    try:
        assets: list[Asset] = []
        for row in conn.execute(QUERY):
            assets.append(row_to_asset(row, library))
            if progress is not None and len(assets) % PROGRESS_EVERY == 0:
                progress(len(assets))
        if progress is not None:
            progress(len(assets))
        return assets
    finally:
        conn.close()
