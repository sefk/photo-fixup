"""Run exiftool in batches, with a SQLite cache of results."""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TAGS = [
    "DateTimeOriginal",
    "CreateDate",
    "ModifyDate",
    "OffsetTimeOriginal",
    "OffsetTime",
    "CreationDate",
    "GPSLatitude",
    "GPSLongitude",
    "GPSDateStamp",
    "GPSTimeStamp",
    "Make",
    "Model",
    "Software",
    "ImageDescription",
    "FileModifyDate",
    "FileSize",
    "MIMEType",
]


def run_exiftool(paths: list[str]) -> list[dict]:
    """Read metadata for `paths` with one exiftool call. Read-only."""
    if not paths:
        return []
    tag_args = [f"-{tag}" for tag in TAGS]
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as fh:
        for p in paths:
            fh.write(p + "\n")
        argfile = fh.name
    try:
        proc = subprocess.run(
            ["exiftool", "-json", "-n", "-q", "-q", "-charset", "filename=utf8",
             "-@", argfile, *tag_args],
            capture_output=True,
            text=True,
        )
    finally:
        os.unlink(argfile)
    out = proc.stdout.strip()
    if not out:
        return []
    return json.loads(out)


def _fresh(conn: sqlite3.Connection, path: str) -> dict | None:
    try:
        st = os.stat(path)
    except OSError:
        return None
    row = conn.execute(
        "SELECT size, mtime, json FROM exif WHERE path = ?", (path,)
    ).fetchone()
    if row is not None and row[0] == st.st_size and row[1] == st.st_mtime:
        return json.loads(row[2])
    return None


def read_metadata(
    paths,
    cache_path: str | os.PathLike,
    workers: int = 4,
    batch: int = 200,
    progress: bool = True,
) -> dict[str, dict]:
    """Return {abs_path: metadata_dict}, using a SQLite cache at cache_path.

    Stale paths (missing from the cache, or with a different size or mtime)
    are re-read with exiftool in batches across `workers` threads; each batch
    is cached as it finishes so an interrupted run resumes.
    """
    paths = [str(p) for p in paths]
    result: dict[str, dict] = {}
    stale: list[str] = []
    cached = 0

    conn = sqlite3.connect(str(cache_path))
    conn.execute(
        "CREATE TABLE IF NOT EXISTS exif (path TEXT PRIMARY KEY, size INT, mtime REAL, json TEXT)"
    )
    conn.commit()

    for p in paths:
        meta = _fresh(conn, p)
        if meta is None:
            stale.append(p)
        else:
            result[p] = meta
            cached += 1

    def cache_batch(batch_paths: list[str]) -> dict:
        # Each worker uses its own connection (sqlite connections are not
        # shareable across threads).
        metas = run_exiftool(batch_paths)
        by_path = {m.get("SourceFile"): m for m in metas}
        rows = []
        found = {}
        for p in batch_paths:
            meta = by_path.get(p)
            if meta is None:
                continue
            try:
                st = os.stat(p)
            except OSError:
                continue
            rows.append((p, st.st_size, st.st_mtime, json.dumps(meta)))
            found[p] = meta
        if rows:
            worker = sqlite3.connect(str(cache_path), timeout=30)
            try:
                worker.executemany(
                    "INSERT OR REPLACE INTO exif (path, size, mtime, json) "
                    "VALUES (?, ?, ?, ?)",
                    rows,
                )
                worker.commit()
            finally:
                worker.close()
        return found

    total = len(paths)
    done = cached
    batches = [stale[i:i + batch] for i in range(0, len(stale), batch)]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for found in pool.map(cache_batch, batches):
            result.update(found)
            done += len(found)
            if progress:
                print(
                    f"exiftool: {done}/{total} files (cached {cached})",
                    file=sys.stderr,
                )
    conn.close()
    return result