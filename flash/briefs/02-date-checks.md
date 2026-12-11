# Brief 02: per-photo date checks (date_missing, date_implausible, date_mismatch)

Python project managed by `uv`, package in `src/photofix/`. Read `SPEC.md` (the
"What counts as an error" and "Findings format" sections) and the existing code
in `src/photofix/asset.py`, `findings.py`, `detect.py`. Standard library only;
don't install packages or edit `pyproject.toml`.

SAFETY: never create, change or delete anything under
`/Volumes/ext1/Photos Library.photoslibrary`; don't touch it. Never open image
files with a file-reading tool.

All detectors work on `list[Asset]` only (no exiftool, no file access), so
they are unit-testable by constructing `Asset` objects directly.

## 1. `src/photofix/timeutil.py`

- `parse_dt(s) -> datetime | None`: parses `"YYYY-MM-DDTHH:MM:SS"` (naive). None on None/garbage.
- `fmt_dt(dt) -> str`: back to `"YYYY-MM-DDTHH:MM:SS"`.
- `filename_date(name: str) -> tuple[datetime, bool] | None`: a date embedded in a
  file name; the bool says whether a time of day was found too. Recognize at least:
  - `IMG_20110704_031209.jpg`, `VID_20110704_031209.mp4`, `PXL_20110704_031209123.jpg`,
    `20110704_031209.jpg`, `20110704-031209.jpg` -> 2011-07-04 03:12:09, True
  - `2011-07-04 03.12.09.jpg`, `2011-07-04_03-12-09.jpg`, `2011-07-04 03:12:09.jpg`,
    `Screenshot 2011-07-04 at 03.12.09.png`, `Photo 2011-07-04 03 12 09.jpg` -> True
  - `IMG-20110704-WA0001.jpg`, `2011-07-04.jpg`, `20110704.jpg` -> 2011-07-04 00:00:00, False
  - `IMG_1234.JPG`, `DSC01234.JPG`, `P1010001.JPG`, a UUID like
    `2F6C1E0A-1B2C-4D5E-8F90-123456789ABC.heic` -> None
  Only accept years 1990-2039 and real calendar dates/times; never raise.
- `camera_release_year(make, model) -> int | None`: a small table. iPhone by model
  name: "iPhone" 2007, "iPhone 3G" 2008, "iPhone 3GS" 2009, "iPhone 4" 2010,
  "iPhone 4S" 2011, "iPhone 5"/"5c"/"5s" 2012/2013/2013, "iPhone 6" 2014,
  "iPhone 6s"/"SE" 2015/2016, "iPhone 7" 2016, "iPhone 8"/"X" 2017, "iPhone XS"/"XR" 2018,
  "iPhone 11" 2019, "iPhone 12" 2020, "iPhone 13" 2021, "iPhone 14" 2022,
  "iPhone 15" 2023, "iPhone 16" 2024, "iPhone 17" 2025 (match the longest prefix so
  "iPhone 17 Pro" -> 2025, "iPhone 4S" -> 2011); "Pixel N" -> 2016 + N - 1 for N>=1
  ("Pixel 8" -> 2023); "Canon PowerShot S95" 2010; "Canon EOS 5D Mark II" 2008;
  "NIKON D90" 2008; "DSC-RX100" 2012. Unknown -> None. Case-insensitive.

## 2. `src/photofix/detect_dates.py`

`check_dates(assets: list[Asset], now: datetime | None = None) -> list[Finding]`.
Use `findings.make_finding`. At most ONE date finding per asset: evaluate the
checks in the order below and stop at the first that fires. `proposed` is
`{"date": "YYYY-MM-DDTHH:MM:SS"}` (add the `±HH:MM` offset suffix when the asset's
`tz_offset` is known; write a helper) or `None` when the right value is unknown.

Let `fn = filename_date(asset.filename)`.

1. **date_implausible** (only when `asset.date` is set and `date_source != "file"`):
   - firmware/epoch defaults: the date falls on Jan 1 of 1970, 1980, 2000, 2001,
     2002, 2004, 2005, 2010 *and* the time is before 01:00:00 (exactly midnight is
     typical; also accept up to an hour, because clocks run after reset) — confidence 0.95;
   - any date before 1900 — 0.95;
   - in the future: after `now + 1 day` (`now` defaults to `datetime.now()`) — 0.95;
   - before the camera existed: `camera_release_year(make, model)` is known and the
     date's year is earlier than it — 0.9;
   - a digital-camera photo (make set, `not is_scan`) dated before 1995 — 0.7.
   Proposed: the file-name date if `fn` has a time; else, if `fn` has only a date,
   that date at the asset's original time of day; else None. Evidence says which
   rule fired, e.g. `"date 1970-01-01T00:00:00 is a clock-reset default; file name gives 2011-07-04T03:12:09"`.
2. **date_missing**: `date_source` in ("file", "none") — the file has no capture date.
   Proposed: `fn` date if `fn` exists (time from `fn` if it has one, else 12:00:00)
   with confidence 0.85 (0.75 if no time); otherwise None with confidence 0.9.
   For `is_screenshot` or `is_scan` assets, use confidence 0.4 (their capture date
   is rarely the scene's date). Evidence: "no capture date in metadata; shown date
   comes from the file's modification time" (+ "; file name says ...").
3. **date_mismatch — file name**: `fn` has a time and differs from `asset.date` by
   more than 120 seconds. Proposed `fn` date. Confidence 0.8 (0.6 if the difference
   is an exact whole number of hours within ±14h, since that may only be a timezone
   question). If `fn` has only a date: fire when the calendar dates differ by more
   than 1 day; proposed = fn's date with the asset's time of day, confidence 0.6.
   Screenshots follow the same rules: their file names are reliable.
4. **date_mismatch — embedded vs shown**: `exif_date` set, `date_source == "photos"`
   (library mode only), and `exif_date` differs from `date` by more than 60 seconds.
   Proposed `exif_date`, confidence 0.5 (the owner may have adjusted the date on
   purpose). Evidence names both values.
5. **date_mismatch — GPS time**: `gps_utc` and `date` set, `not is_screenshot`.
   - If `tz_offset` is known: implied UTC = date - tz_offset. If it differs from
     `gps_utc` by more than 300 s: proposed = gps_utc + tz_offset, confidence 0.75.
   - If `tz_offset` is unknown: d = date - gps_utc. Find the nearest multiple of
     15 minutes within ±14 h; if |d - that| > 300 s, or |d| > 14h + 300s, fire with
     proposed = gps_utc + that multiple (clamped to ±14 h) and confidence 0.6.
   Evidence: `"GPS time 2011-07-04T19:12:09Z implies 12:12:09 local; photo says 03:12:09"`.

Skip videos for check 5 (their GPS time is unreliable) but not for 1-4.

## 3. Wire up

In `detect.py`, make `run_all(assets)` call `check_dates(assets)` and return its
findings (keep it a plain list so later detectors can be appended).

## Tests: `tests/test_detect_dates.py` and `tests/test_timeutil.py`

Construct `Asset` objects directly. Cover every rule above with a positive case
and at least these negatives: a normal photo with consistent EXIF/GPS/tz -> no
finding; `IMG_1234.JPG` -> no file-name rule; a GPS time 7h off with unknown tz
-> no finding (whole-hour offset is just a timezone); a scan dated 1960 -> no
finding; exactly one finding per asset when several rules could fire. Test the
filename patterns listed above. Pass `now=datetime(2026, 12, 1)` in tests.

## Done when

`uv run pytest -q` passes (all tests, including the existing ones). Report what
you built and paste the final test summary line.

## Don'ts

- Don't change the `Asset` fields or the findings file format.
- Don't add date_shifted or location checks (later briefs).
- Don't install packages; don't write outside this repo and temp dirs.
