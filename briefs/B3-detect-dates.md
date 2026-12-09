# B3 detect-dates

Goal: detectors for `date_missing`, `date_implausible`, `date_mismatch`, and
the filename-date parser they share.

Files you own: `photofix/filename_dates.py`, `photofix/detect/dates.py`,
`photofix/cameras.py`, `tests/test_filename_dates.py`, `tests/test_detect_dates.py`.

API:
- `filename_dates.parse(name: str) -> tuple[datetime, str] | None` returns
  (naive datetime, precision) where precision is "second" or "day". Patterns:
  `IMG_20170704_101500`, `VID_20170704_101500`, `PXL_20190812_154501123`,
  `20170704_101500`, `2017-07-04 10.15.00`, `2017-07-04_10-15-00`,
  `Screenshot 2019-03-02 at 10.11.12`, `Screen Shot 2019-03-02 at 10.11.12 AM`
  (12-hour), `IMG-20170704-WA0001` (WhatsApp, day), `signal-2020-01-02-...`,
  `Photo 2017-07-04`, bare `20170704` (day). Reject impossible values and
  years outside 1990..2100. Must not match sequence numbers like
  `IMG_1234` or UUIDs.
- `cameras.release_year(make, model) -> int | None`: table of release years
  for common cameras, at least: every iPhone model (iPhone 2007, 3G 2008,
  3GS 2009, 4 2010, 4S 2011, 5 2012, 5s/5c 2013, 6/6 Plus 2014, 6s 2015,
  7 2016, 8/X 2017, XS/XR 2018, 11 2019, 12 2020, 13 2021, 14 2022, 15 2023,
  16 2024, 17 2025 incl. Pro/Max/mini/Plus variants), Canon PowerShot
  SD200 (2004) SD450 (2005) SD750 (2007) SD870 IS (2007) S95 (2010)
  S100 (2011), NIKON D5000 (2009), COOLPIX S8000 (2010) S51 (2007) L28 (2013),
  Pixel models. Match case-insensitively on model, tolerant of make prefixes.
- `detect/dates.py`: `detect(assets: list[Asset], now: datetime) -> list[Finding]`.
  Use `model.current_of(a)` for `current`. Rules (each asset gets at most
  one finding from this module; precedence implausible > mismatch > missing):
  - Skip screenshots and scans for missing/mismatch unless the filename date
    disagrees with `date` by more than 2 days (scans: skip entirely except
    implausible-future).
  - **date_implausible**: date year < 1990; or date within ±1 day of a
    firmware default (1970-01-01, 1980-01-01, 2000-01-01, 2001-01-01,
    2002-01-01, 2004-01-01, 2005-01-01, 2010-01-01 only if time is 00:0x and
    the camera's neighbouring photos are years away); or date > now + 1 day;
    or date earlier than release_year(camera) - 1 (Jan 1 of that year minus a
    year). Proposed: a filename date if present (conf 0.85); else if the
    asset sits in a same-camera run sorted by file-name sequence number
    (trailing digits, same prefix) whose seq neighbours on both sides (within
    ±20 numbers) have plausible dates less than 2 days apart, propose the
    interpolated time (by sequence position) between them (conf 0.6, evidence
    names the neighbours); else proposed null (conf 0.9 that it's wrong).
  - **date_mismatch**: (a) filename date with precision second differs from
    `date` by more than 2 min (and is not an exact whole-hour timezone
    difference ≤ 14h — those are skipped, conf too low), or precision day and
    differs by > 1 day → proposed filename date (conf 0.8 second-precision,
    0.6 day-precision, keeping the time of day from `date` for day precision);
    (b) GPS time vs local: if `gps_datetime` and `date_from_metadata`: if
    `tz_offset` known, `date - tz_offset` vs gps UTC differ by > 3 min (and
    < 2 days, else GPS is junk) → proposed `gps_utc + tz_offset` with that
    offset (conf 0.75); if tz_offset unknown, the difference `date - gps` must
    be within 2 min of a multiple of 15 min in [-14h, +14h]; otherwise
    mismatch, proposed null (conf 0.5); (c) `exif_date` present and differs
    from `date` by > 60 s (library mode: Photos shows something else than the
    file says) → proposed exif_date (conf 0.5, evidence says Photos' date was
    possibly edited deliberately).
  - **date_missing**: `date_from_metadata` is False and not a screenshot.
    Proposed: filename date (precision second: 0.85; day: 0.6 with time
    12:00); else gps_datetime converted to local if tz_offset known (0.7);
    else proposed null with confidence 0.7 (we know the date is not from
    metadata). Videos and photos both.
  - Evidence sentences must name the concrete values compared.
  - `group`: None except implausible runs from one camera on the same
    default date (group "implausible-<camera>-<date>").

Tests: thorough unit tests with hand-built Assets (no exiftool): each rule
fires on a planted case and stays silent on clean neighbours, screenshots
named by date, and phone photos with correct GPS (UTC vs local with offset).

Done when: `uv run pytest -q tests/test_filename_dates.py tests/test_detect_dates.py` passes.
