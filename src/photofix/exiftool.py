"""exiftool wrapper: batched tag reads plus a sqlite cache of the results.

Output is run with `-G0`, so keys look like `EXIF:DateTimeOriginal`,
`QuickTime:CreateDate`, `Composite:GPSDateTime`, `File:FileModifyDate`. That
keeps same-named tags from different groups (EXIF vs QuickTime CreateDate)
from colliding.
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3
import subprocess
import tempfile
from typing import Callable

log = logging.getLogger(__name__)

TAGS = [
    "DateTimeOriginal", "CreateDate", "ModifyDate", "OffsetTimeOriginal",
    "OffsetTime", "SubSecTimeOriginal", "GPSLatitude", "GPSLongitude",
    "GPSDateStamp", "GPSTimeStamp", "GPSDateTime", "Make", "Model", "Software",
    "FileModifyDate", "ImageWidth", "ImageHeight", "MIMEType",
    "QuickTime:CreationDate", "QuickTime:CreateDate", "UserComment",
    "ImageDescription", "FileName",
]

BASE_ARGS = ["-json", "-n", "-fast", "-G0", "-api", "largefilesupport=1",
             "-charset", "filename=utf8", "-charset", "utf8"]

# Bump (or change TAGS) to invalidate old cache rows.
CACHE_VERSION = "1:" + ",".join(TAGS)


def _run(args: list[str]) -> tuple[int, str, str]:
    """Run exiftool; the single place a subprocess is started (patchable)."""
    p = subprocess.run(["exiftool", *args], capture_output=True)
    return (p.returncode, p.stdout.decode("utf-8", "replace"),
            p.stderr.decode("utf-8", "replace"))


def read_tags(paths: list[str], batch: int = 200) -> list[dict]:
    """Read tags for `paths`. One dict per readable file, with `SourceFile`
    equal to the path as given. Files exiftool cannot read are logged and
    skipped (a file it reads but flags with an Error keeps its dict, with the
    `ExifTool:Error` key, so the caller still sees the file)."""
    out: list[dict] = []
    paths = [p for p in paths if "\n" not in p]
    for i in range(0, len(paths), batch):
        chunk = paths[i:i + batch]
        fd, argfile = tempfile.mkstemp(suffix=".args", prefix="photofix-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write("\n".join(chunk) + "\n")
            args = BASE_ARGS + [f"-{t}" for t in TAGS] + ["-@", argfile]
            rc, stdout, stderr = _run(args)
        finally:
            os.unlink(argfile)
        if rc != 0 and stderr.strip():
            log.warning("exiftool: %s", stderr.strip().splitlines()[0])
        try:
            rows = json.loads(stdout) if stdout.strip() else []
        except json.JSONDecodeError:
            log.warning("exiftool: unparseable output for batch at %d", i)
            rows = []
        for row in rows:
            if isinstance(row, dict) and "SourceFile" in row:
                if "ExifTool:Error" in row:
                    log.warning("exiftool: %s: %s", row["SourceFile"],
                                row["ExifTool:Error"])
                out.append(row)
    return out


class TagCache:
    """sqlite cache: (abs path, size, mtime_ns) -> tag dict (JSON)."""

    def __init__(self, path: str):
        d = os.path.dirname(os.path.abspath(path))
        os.makedirs(d, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.execute("CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT)")
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS tags (path TEXT NOT NULL, size INTEGER NOT NULL,"
            " mtime_ns INTEGER NOT NULL, json TEXT NOT NULL,"
            " PRIMARY KEY (path, size, mtime_ns))")
        row = self.db.execute("SELECT v FROM meta WHERE k='version'").fetchone()
        if row is None or row[0] != CACHE_VERSION:
            self.db.execute("DELETE FROM tags")
            self.db.execute("INSERT OR REPLACE INTO meta VALUES ('version', ?)",
                            (CACHE_VERSION,))
            self.db.commit()

    @staticmethod
    def key(path: str) -> tuple[str, int, int] | None:
        try:
            st = os.stat(path)
        except OSError:
            return None
        return os.path.abspath(path), st.st_size, st.st_mtime_ns

    def get(self, path: str) -> dict | None:
        k = self.key(path)
        if k is None:
            return None
        row = self.db.execute(
            "SELECT json FROM tags WHERE path=? AND size=? AND mtime_ns=?", k).fetchone()
        return json.loads(row[0]) if row else None

    def put(self, path: str, tags: dict, commit: bool = True) -> None:
        k = self.key(path)
        if k is None:
            return
        self.db.execute("DELETE FROM tags WHERE path=?", (k[0],))
        self.db.execute("INSERT INTO tags VALUES (?,?,?,?)",
                        (*k, json.dumps(tags, ensure_ascii=False)))
        if commit:
            self.db.commit()

    def close(self) -> None:
        self.db.commit()
        self.db.close()


def cached_read(paths: list[str], cache: TagCache,
                progress: Callable[[int, int], None] | None = None,
                batch: int = 200) -> dict[str, dict]:
    """Tags for every readable path, reading only cache misses with exiftool.
    Returns {path: tags}. `progress(done, total)` is called after the cache
    lookup and after each exiftool batch."""
    total = len(paths)
    result: dict[str, dict] = {}
    misses: list[str] = []
    for p in paths:
        t = cache.get(p)
        if t is None:
            misses.append(p)
        else:
            result[p] = t
    done = total - len(misses)
    if progress:
        progress(done, total)
    for i in range(0, len(misses), batch):
        chunk = misses[i:i + batch]
        rows = read_tags(chunk, batch=batch)
        by_src = {r["SourceFile"]: r for r in rows}
        for p in chunk:
            r = by_src.get(p)
            if r is not None:
                result[p] = r
                cache.put(p, r, commit=False)
        cache.db.commit()
        done += len(chunk)
        if progress:
            progress(done, total)
    return result
