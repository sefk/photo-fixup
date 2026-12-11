# Brief 05: location checks (location_invalid, location_missing, location_outlier)

**How to work:** start writing code within your first few steps; don't plan the whole task up front. Keep each file write short (under ~150 lines; add more with further edits) and run `uv run pytest -q` after each piece.

Python project managed by `uv`, package in `src/photofix/`. Read `SPEC.md`
("What counts as an error", "Findings format") and the existing
`asset.py`, `findings.py`, `timeutil.py`, `detect.py`. Standard library only;
don't install packages or edit `pyproject.toml`.

SAFETY: never create, change or delete anything under
`/Volumes/ext1/Photos Library.photoslibrary`; don't touch it. Never open image
files with a file-reading tool.

All checks work on `list[Asset]` only. Times are compared as local naive
datetimes (`timeutil.parse_dt(asset.date)`): every device shows local time, so
this is the right comparison between a camera and a phone.

## `src/photofix/detect_location.py`

Helpers:
- `haversine_km(lat1, lon1, lat2, lon2) -> float`.
- **valid location**: lat and lon not None, not NaN, -90 <= lat <= 90,
  -180 <= lon <= 180, and not (abs(lat) < 0.001 and abs(lon) < 0.001).
- **eligible**: `date` set, `date_source` not in ("file", "none"), not
  `is_screenshot`, not `is_scan`. Only eligible assets are checked or used as evidence.
- Sort eligible assets by (date, asset_id) once; use `bisect` to find neighbours
  in a time window so this scales to 100,000 assets (no O(n^2) loops).
- **event id** for grouping: walk the sorted eligible assets; start a new event
  whenever the gap to the previous asset exceeds 2 hours; id `"ev-" + first asset's date with ":" removed` (e.g. `ev-2011-07-04T031209`).

`check_locations(assets: list[Asset]) -> list[Finding]`, at most one location
finding per asset, checks in this order:

1. **location_invalid**: lat or lon is not None but the location is not valid
   (out of range, NaN, or 0,0 "null island"). Confidence 0.95. Proposed: the
   location of the nearest-in-time *valid* neighbour within 30 minutes, as
   `{"lat": .., "lon": ..}` rounded to 6 decimals; if there is none,
   `{"lat": None, "lon": None}` (clear the junk). Evidence:
   `"location 0.0,0.0 is null island"` / `"latitude 123.4 out of range"` (+ neighbour used).
   This check applies to all assets with a location, eligible or not.
2. **location_missing**: lat and lon are None, and valid-location neighbours exist
   within 30 minutes. Let `before` = nearest valid neighbour earlier in time,
   `after` = nearest later, each within 30 min.
   - both exist, each within 10 min, and they are within 1 km of each other:
     proposed = the nearer-in-time one's location, confidence 0.85;
   - both exist within 30 min and within 5 km of each other: confidence 0.7;
   - only one side exists, within 10 min: confidence 0.6;
   - otherwise (one side, 10-30 min, or neighbours disagree by > 5 km): confidence 0.4,
     still propose the nearer-in-time one.
   group = the event id. Evidence:
   `"no location; iPhone 4 photo 3 min earlier at 37.7749,-122.4194 and 5 min later 0.2 km away"`
   (name the neighbour's device: model, or "unknown device").
3. **location_outlier**: for an asset with a valid location, let `prev` and `next`
   be the nearest valid-location eligible assets before and after it in time
   (any device), each within 6 hours. With speed = distance / max(time, 60 s):
   flag when the distance to both prev and next is > 50 km, the speed to both is
   > 800 km/h, and prev->next is plausible (distance < 50 km, or speed < 300 km/h).
   Proposed: prev's location if prev is closer in time, else next's. Confidence 0.8.
   Evidence: `"location is 8,500 km from photos 4 min before and 6 min after, which are 0.3 km apart"`.

## Wire up

In `detect.py`, `run_all` appends `check_locations(assets)` findings to the date
findings (one location finding per asset is independent of its date finding).
Keep the output sorted by id.

## Tests: `tests/test_detect_location.py`

Construct `Asset`s directly. Cover: null island -> invalid with neighbour proposal;
lat 123 -> invalid; invalid with no neighbour -> proposed clears to None/None;
missing with good neighbours both sides -> 0.85 and the right location; missing
with one neighbour 20 min away -> 0.4; missing with no neighbours -> no finding;
screenshot without location next to located photos -> no finding; a location
outlier between two nearby photos 5 min apart -> flagged; a real flight (A at
SFO, then 11 hours later B at LHR, then C in London) -> not flagged; a
performance test: 20,000 assets one minute apart finishes in under 5 seconds.

## Done when

`uv run pytest -q` passes (all tests, old and new). Report what you built and the
final test summary line.

## Don'ts

- Don't change `Asset` fields or the findings format; don't touch date detectors.
- Don't install packages; don't write outside this repo and temp dirs.
