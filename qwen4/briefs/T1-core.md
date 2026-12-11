# Task T1: core data model, finding ids, file-name parsing

## Goal

Build the foundation modules of `photofix` that every other module uses:
`model.py`, `findings.py`, `filenames.py`, with pytest tests.

## Read first

- `DESIGN.md` (architecture and the exact dataclass fields) and `SPEC.md`
  (findings format). Follow DESIGN.md exactly; do not rename fields.
- Package lives in `src/photofix/`. Python 3.12, stdlib only.

## Files to create

1. `src/photofix/model.py`
   - `Asset` and `Finding` dataclasses exactly as in DESIGN.md.
   - `Asset.device` -> `"Make Model"` (strip, drop a duplicated make prefix:
     make "Canon", model "Canon PowerShot S95" -> "Canon PowerShot S95"), or
     `"unknown"` if both are missing.
   - `Asset.utc` -> `date - timedelta(seconds=tz_offset)` when both known, else None.
   - `Asset.to_dict()` / `Asset.from_dict(d)`: datetimes as ISO strings
     (`datetime.isoformat()`), None stays None; round-trip must be exact.
   - `Finding.to_dict()` returns keys in this order: id, asset_id, path,
     category, issue, current, proposed, confidence, evidence, group.
     `Finding.from_dict(d)`.
   - `iso(dt, offset_seconds)`: `None` -> `None`; offset None ->
     `"2011-07-04T03:12:09"`; offset -25200 -> `"2011-07-04T03:12:09-07:00"`;
     offset 19800 -> `"+05:30"`; offset 0 -> `"+00:00"`. Drop microseconds.
   - `current_of(asset)` -> `{"date": iso(asset.date, asset.tz_offset), "lat": asset.lat, "lon": asset.lon}`.
   - `haversine_km(lat1, lon1, lat2, lon2) -> float`.
   - `parse_exif_datetime(s) -> datetime | None`: accepts `"2011:07:04 03:12:09"`,
     with optional subseconds `".123"` and optional trailing offset
     `"+02:00"`/`"Z"` (ignore the offset here: return naive wall time).
     Returns None for empty, `"0000:00:00 00:00:00"`, or unparseable input.
   - `parse_offset(s) -> int | None`: `"+02:00"` -> 7200, `"-07:00"` -> -25200,
     `"Z"` -> 0, else None.

2. `src/photofix/findings.py`
   - `finding_id(asset_id, issue) -> str`: `"f-" + sha1(f"{asset_id}|{issue}".encode()).hexdigest()[:10]`.
   - `finalize(findings) -> list[Finding]`: dedupe by (asset_id, issue) keeping
     the highest confidence, round confidence to 2 places and clamp to [0,1],
     assign ids, sort by (asset_id, issue).
   - `write_findings(path, findings)`, `read_findings(path) -> list[Finding]` (jsonl).
   - `write_assets(path, assets)`, `read_assets(path) -> list[Asset]` (jsonl).
   - `summarize(findings, assets, duration_seconds, mode, source) -> dict` with
     keys: `assets_scanned`, `findings_total`, `by_issue` (dict issue->count),
     `by_category`, `by_year` (year of the asset's current date, `"unknown"`
     if none; key is a string), `by_confidence` (bands `"0.0-0.5"`, `"0.5-0.7"`,
     `"0.7-0.9"`, `"0.9-1.0"`; 0.5 goes in 0.5-0.7, 0.9 in 0.9-1.0, 1.0 in
     0.9-1.0; include all four keys even when 0), `duration_seconds`, `mode`,
     `source`.
   - `write_summary(path, summary)` (indent=2).

3. `src/photofix/filenames.py`
   - `date_from_filename(name) -> tuple[datetime, bool] | None`: returns the
     date and whether a time of day was present. Must handle (case-insensitive,
     any extension):
     - `IMG_20110704_031209.jpg`, `VID_20110704_031209.mp4`, `PXL_20210704_031209123.jpg` -> with time
     - `20110704_031209.jpg`, `2011-07-04 03.12.09.jpg`, `2011-07-04_03-12-09.jpg` -> with time
     - `Screenshot 2011-07-04 at 03.12.09.png`, `Screen Shot 2011-07-04 at 3.12.09 PM.png` (12-hour, PM adds 12h) -> with time
     - `IMG-20110704-WA0001.jpg` (WhatsApp) -> date only (False)
     - `photo 2011-07-04.jpg` -> date only
     - Reject impossible dates (month 13, year < 1990 or > 2100) -> None.
     - `IMG_3101.JPG`, `DSC_0042.JPG`, `P1010001.JPG` -> None (these are sequence numbers, not dates).
   - `sequence_number(name) -> tuple[str, int] | None`: camera counters:
     `IMG_3101.JPG` -> ("IMG_", 3101), `DSC_0042.JPG` -> ("DSC_", 42),
     `DSCN1234.JPG` -> ("DSCN", 1234), `P1010001.JPG` -> ("P", 1010001),
     `_MG_1234.CR2` -> ("_MG_", 1234). Return None if the name is a date name
     (anything `date_from_filename` matches) or has no trailing 3–7 digit counter.
   - `looks_like_screenshot(name) -> bool`: name starts with "screenshot" or
     "screen shot" (case-insensitive).
   - `looks_like_scan(name) -> bool`: contains "scan" as a word or prefix
     (`scan0001.jpg`, `Scan 12.tif`, `scanned_photo.jpg`), case-insensitive.

4. `tests/test_model.py`, `tests/test_findings.py`, `tests/test_filenames.py`:
   test every bullet above, including each filename example and the edge cases
   (None offset, confidence bands at exactly 0.5/0.7/0.9/1.0, dedupe keeps
   higher confidence, id stability).

## Done when

`uv run pytest -q` passes, run from the repo root. Show the final output in
your report.

## Don't

- Don't create any other modules (cli, scanners, detectors come later).
- Don't edit `DESIGN.md`, `SPEC.md`, `pyproject.toml`, or `photofix`.
- No third-party packages; no network.
- Never read or write anything under `/Volumes/ext1/Photos Library.photoslibrary` or `../data`.
- Don't run git commands that change state.
