# B1 scan-folder

Goal: folder-mode scanner — turn a directory tree of images/videos into
`list[Asset]` using exiftool, with a cache so a rerun does not rescan.

Files you own: `photofix/exiftool.py`, `photofix/scan_folder.py`,
`tests/test_scan_folder.py`.

API:
- `photofix/exiftool.py`:
  - `read_tags(paths: list[str], batch: int = 200) -> list[dict]` — runs
    `exiftool -json -n -fast -api largefilesupport=1 -charset filename=utf8`
    with an explicit tag list (DateTimeOriginal, CreateDate, ModifyDate,
    OffsetTimeOriginal, OffsetTime, SubSecTimeOriginal, GPSLatitude,
    GPSLongitude, GPSDateStamp, GPSTimeStamp, GPSDateTime, Make, Model,
    Software, FileModifyDate, ImageWidth, ImageHeight, MIMEType,
    QuickTime:CreationDate, QuickTime:CreateDate, UserComment, ImageDescription,
    FileName) in batches via `-@ argfile`, returning one dict per file keyed by
    `SourceFile`. Keep `-n` numeric GPS. Note QuickTime CreateDate is UTC.
    Tolerate exiftool errors on individual files (log + skip).
  - A `TagCache` backed by sqlite at a path the caller gives
    (`OUT/cache.sqlite`), keyed by (abs path, size, mtime_ns) -> JSON tags.
    `cached_read(paths, cache, progress=callable|None)` reads only misses.
- `photofix/scan_folder.py`:
  - `scan_folder(root: str, out_dir: str, progress=None) -> list[Asset]`.
    Walk recursively; include common image/video extensions
    (jpg jpeg heic heif png tif tiff dng cr2 nef arw raf orf gif webp mov mp4
    m4v avi 3gp), skip hidden files/dirs and AppleDouble `._*`.
    `asset_id` = path relative to root (posix separators).
  - `tags_to_asset(tags: dict, root: str) -> Asset` (pure, unit-testable):
    - `date`/`exif_date`: DateTimeOriginal, else CreateDate (EXIF), else for
      videos QuickTime CreationDate (has offset) or QuickTime CreateDate (UTC →
      convert using offset if known, else keep as UTC naive and set tz_offset=0).
      If found: `date_from_metadata=True`. Otherwise `date` = FileModifyDate
      (local naive), `date_from_metadata=False`, `exif_date=None`.
    - Treat "0000:00:00 00:00:00" and empty strings as absent.
    - `tz_offset` from OffsetTimeOriginal/OffsetTime ("+09:00" → 32400).
    - `gps_datetime` aware UTC from GPSDateTime or GPSDateStamp+GPSTimeStamp.
    - `lat`/`lon` from GPSLatitude/GPSLongitude (numeric with -n; keep sign;
      keep junk values like 0,0 or 95 — detectors judge them).
    - `file_date` = FileModifyDate as naive local.
    - `kind` video by MIME type video/*.
    - `is_screenshot`: PNG with no camera Make and (filename contains
      "screenshot"/"screen shot" case-insensitive, or UserComment ==
      "Screenshot"), or Make absent and filename starts with "Screenshot".
    - `is_scan`: Make/Model/Software/ImageDescription mentions a scanner
      (e.g. "scan", "Epson", "CanoScan", "Perfection", "ScanSnap", "VueScan",
      "Photomyne") or filename contains "scan".
    - Put Software and SubSecTimeOriginal in `extra`.
- Progress: call `progress(done, total)` periodically; the caller prints it.

Tests (`tests/test_scan_folder.py`): unit tests of `tags_to_asset` with dicts
covering each branch; plus one integration test (skip if exiftool or magick
missing) that makes 3 tiny JPEGs in tmp_path with
`magick -size 16x16 xc:gray a.jpg` and sets tags via `exiftool -overwrite_original`,
then checks scan_folder output and that a second call hits the cache
(e.g. monkeypatch the exiftool runner and assert it is not called).

Done when: `uv run pytest -q tests/test_scan_folder.py` passes.

Note: EXIF:CreateDate and QuickTime:CreateDate share a name, so JSON keys
collide unless you group them. Run with `-G0` (keys like `EXIF:DateTimeOriginal`,
`QuickTime:CreateDate`, `Composite:GPSDateTime`, `File:FileModifyDate`) and
check real exiftool output on a test file before writing `tags_to_asset`.
