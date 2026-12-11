# Task T3: date detectors (missing, implausible, mismatch)

## Goal

Implement `detect_dates.detect(assets)` for the issues `date_missing`,
`date_implausible` and `date_mismatch`. (`date_shifted` is a later task; leave
a hook for it, see below.) Precision matters: false alarms are scored against
us, so every rule below has its exclusions.

## Read first

`DESIGN.md`, `SPEC.md` ("What counts as an error", "Findings format"), and
`src/photofix/model.py`, `filenames.py`, `findings.py`. Detectors are pure
functions over `list[Asset]`; no I/O.

## Module layout (`src/photofix/detect_dates.py`)

```python
def detect(assets, now=None) -> list[Finding]:
    now = now or datetime.now()
    out = []
    flagged = set()           # asset_ids that already have a date finding
    for fn in (find_implausible, find_missing, find_shifted, find_mismatch):
        new = fn([a for a in assets if a.asset_id not in flagged], assets, now)
        out += new
        flagged |= {f.asset_id for f in new}
    return out

def find_shifted(candidates, all_assets, now): return []   # filled in by task T4
```

Each `find_*(candidates, all_assets, now)` returns findings only for
`candidates`; `all_assets` is the context (neighbours).

Common rules:
- Skip `is_scan` assets entirely for every date rule (a scan's date is not the scene's date).
- `current = model.current_of(asset)`. `category = "date"`.
- A proposed date is `{"date": model.iso(new_dt, asset.tz_offset)}`.
- `group`: None unless stated.
- Evidence is one plain sentence with the concrete values, e.g.
  `"file name IMG_20110704_031209.jpg says 2011-07-04 03:12:09 but EXIF date is 2011-07-05 10:00:00"`.

## Helper: `infer_from_sequence(asset, all_assets) -> datetime | None`

Uses `filenames.sequence_number`. Among assets in the same directory
(`os.path.dirname(asset_id)`), same sequence prefix, same `device`, with
`date_source` not "file" and not flagged implausible by `is_implausible_date`:
find the nearest lower and nearest higher sequence number, each within 20 of
the asset's number. If both exist and their dates are less than 1 day apart,
return the linear interpolation by sequence number (rounded to the second).
Otherwise None.

## Helper: `is_implausible_date(asset, now) -> str | None`

Returns a reason string or None. Only for `date_source != "file"`.
- `date > now + 1 day` -> "in the future".
- year < 1990 -> "before 1990, earlier than digital cameras" (only when
  `make` or `model` is set, or the date is 1970-01-01/1980-01-01 any time).
- date falls on 1970-01-01, 1980-01-01, 2000-01-01, 2001-01-01 (any time of
  that day) -> "a camera/firmware default date".
- Jan 1 of any year <= 2010 at exactly 00:00:xx -> "a clock-reset default".
- Model release: a dict `MODEL_YEAR` of model substring -> first year it
  shipped, matched case-insensitively against `asset.model`, longest key first:
  iPhone 2007, iPhone 3G 2008, iPhone 3GS 2009, iPhone 4 2010, iPhone 4S 2011,
  iPhone 5 2012, iPhone 5s 2013, iPhone 5c 2013, iPhone 6 2014, iPhone 6s 2015,
  iPhone SE 2016, iPhone 7 2016, iPhone 8 2017, iPhone X 2017, iPhone XS 2018,
  iPhone XR 2018, iPhone 11 2019, iPhone 12 2020, iPhone 13 2021, iPhone 14 2022,
  iPhone 15 2023, iPhone 16 2024, iPhone 17 2025, Pixel 2016, Pixel 2 2017,
  Pixel 3 2018, Pixel 4 2019, Pixel 5 2020, Pixel 6 2021, Pixel 7 2022,
  Pixel 8 2023, Canon PowerShot S95 2010, Canon EOS 5D Mark II 2008,
  Canon EOS 5D Mark III 2012, NIKON D90 2008, NIKON D750 2014,
  ILCE-7M3 2018, DMC-LX7 2012, X100V 2020.
  Careful: "iPhone 4" must not match "iPhone 4S" (longest-key-first handles
  that) and "iPhone X" must not match "iPhone XS"/"iPhone XR": match the key
  only when the model equals it or the next char after it is a space or end.
  `date.year < MODEL_YEAR` -> f"before the {model} existed ({year})".

## `find_implausible`

For each candidate where `is_implausible_date` gives a reason:
- proposed: filename date (`filenames.date_from_filename`; if date-only,
  combine it with 12:00:00) if that date is itself plausible; else
  `infer_from_sequence`; else None.
- confidence 0.9 for future/default dates, 0.85 for model-year and pre-1990.
- group `f"implausible-{asset.device}"`.

## `find_missing`

Candidates with `date_source == "file"` (no capture date in metadata; the
date shown is the file date):
- filename date with time -> proposed it, confidence 0.85, evidence names the file.
- filename date only -> proposed that day at 12:00:00, confidence 0.7.
- else `infer_from_sequence` -> proposed it, confidence 0.7, evidence names
  the two neighbour files.
- else proposed None, confidence 0.6 (the date is still known to be missing),
  evidence `"no capture date in metadata; shown date 2011-... is the file modification time"`.
- Screenshots count like any other asset.

## `find_mismatch`

Candidates with `date_source != "file"` and a date:
1. File-name date with time: if it differs from `asset.date` by more than
   120 s -> finding. proposed = filename date, confidence 0.8. If the
   difference is within 60 s of a whole number of hours, mention
   "possibly a time-zone error" in the evidence.
2. File-name date only (no time): if the dates differ by more than 2 days
   -> proposed = filename day combined with the asset's current time of day,
   confidence 0.6. (WhatsApp names are the receive date; 1–2 days is normal.)
3. GPS time (`gps_utc`), only for `date_source in ("exif","quicktime","photos")`:
   - offset known: `err = (date - offset) - gps_utc`. If `|err| > 10 min` ->
     proposed = `gps_utc + offset` (with that offset), confidence 0.7.
   - offset unknown: `delta = date - gps_utc`. Let `tz = round(lon / 15)` hours
     if lon known. If `|delta|` is within 2 min of a multiple of 15 min and
     `|delta| <= 14 h` and (lon unknown or `|delta/3600 - lon/15| <= 2`) ->
     consistent, no finding. Otherwise, if lon known: proposed = `gps_utc + tz hours`,
     confidence 0.6; if lon unknown: proposed = `gps_utc + nearest 15-min multiple of delta`
     when that is within 14 h, else None; confidence 0.55.
   - Skip GPS checks when `gps_utc` is before 2000 (bad GPS) .
4. Embedded vs shown: if `exif_date` is set and `date_source != "exif"` (in
   library mode the shown date can differ from the file's EXIF) and
   `|date - exif_date| > 120 s` -> proposed = exif_date, confidence 0.5.
Only one mismatch finding per asset: take the first rule that fires, in the
order above.

## Tests: `tests/test_detect_dates.py`

Build `Asset` objects directly (write a small `mk(**kw)` helper with sensible
defaults: kind "photo", date_source "exif", etc.). Use a fixed `now`.
Cover at least:
- implausible: 1970-01-01, 2000-01-01 13:22, future date, iPhone 6 photo dated
  2012, "iPhone 4S" photo dated 2011 is fine, "iPhone XS" dated 2018 is fine,
  normal 2015 photo is fine, scan dated 1965 is NOT flagged.
- implausible with proposal from file name and from sequence neighbours
  (IMG_0100 2015-06-01 10:00, IMG_0101 2000-01-01, IMG_0102 2015-06-01 10:02
  -> proposed 2015-06-01 10:01:00).
- missing: with filename date, with date-only name, with sequence neighbours,
  with nothing (proposed None).
- mismatch: filename time off by 3 h (mentions time zone), filename off by 30 s
  (no finding), WhatsApp name 1 day off (no finding) and 10 days off (finding),
  GPS with known offset 2 h off, GPS with unknown offset and a plausible
  timezone delta (no finding), GPS with delta 7 h 23 min (finding).
- an asset with an implausible date gets no additional mismatch finding.
- `find_shifted` stub returns [].

## Done when

`uv run pytest -q` passes in full. Put the final output in your report.

## Don't

- Don't change other modules' public functions (fixing a real bug is OK:
  say so in the report). Don't implement `find_shifted`.
- No I/O in detectors. No third-party packages, no network, no git commands that change state.
- Never read or write under `/Volumes/ext1/Photos Library.photoslibrary` or `../data`.
