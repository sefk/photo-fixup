# Task T5: location detectors

## Goal

Implement `detect_location.detect(assets)` for `location_invalid`,
`location_missing` and `location_outlier`. False alarms are scored against
us: a photo with no location and no nearby evidence is NOT a finding.

## Read first

`DESIGN.md`, `SPEC.md` (location rows), `src/photofix/model.py`
(`haversine_km`, `current_of`, `iso`), `src/photofix/detect_dates.py` (copy
its style for evidence/proposals; reuse `is_implausible_date`). Pure
functions, no I/O.

## Definitions

- `valid(a)`: lat and lon are not None, not NaN, `-90 <= lat <= 90`,
  `-180 <= lon <= 180`, and not both within 1e-6 of 0.
- `timeline time t(a)`: `a.utc` if known, else `a.date` (naive). Use the
  same rule for all assets in one comparison; when one side has utc and the
  other doesn't, compare naive `date`s.
- `datable(a)`: `a.date` is set, `a.date_source != "file"`, and
  `detect_dates.is_implausible_date(a, now)` is None.
- Located context `L`: assets that are `valid` and `datable`, sorted by time;
  use `bisect` so 100,000 assets stay fast (< 10 s).
- Proposed location: `{"lat": round(lat, 6), "lon": round(lon, 6)}`.
- `category = "location"`, `current = current_of(a)`.

## `location_invalid`

Assets whose lat/lon is present but not `valid` (0,0; lat outside +-90; lon
outside +-180; NaN). Confidence 0.95. Proposed: the inferred location from
the `location_missing` logic below if any, else None. Evidence names the
values: `"GPS says 0.000000, 0.000000 (null island)"` or
`"latitude 91.5 is out of range"`.

## `location_missing`

Candidates: lat/lon both None, `datable`, not `is_screenshot`, not `is_scan`.
Find in `L` (other assets) the nearest located asset before (`p`) and after
(`n`) within 30 minutes.
- both, and `haversine(p, n) <= 1 km`: proposed = the nearer-in-time one's
  location; confidence 0.9 if both within 10 min, else 0.8.
- both, farther apart: proposed = linear interpolation by time between them;
  confidence 0.55.
- only one: within 10 min -> its location, confidence 0.7; within 30 min ->
  0.55.
- none: no finding.
Evidence: `"no location; IMG_1.jpg 3 min before and IMG_3.jpg 4 min after were taken 0.2 km apart at 37.4644, -122.1653"`.
group: `f"loc-{date:%Y%m%d}-{neighbour asset_id}"` of the nearer neighbour
(ties findings from one event together).

## `location_outlier`

For each asset `a` in `L`: take the nearest located asset before (`p`) and
after (`n`) within 6 hours (excluding `a`). Need both. Let `dp`, `dn` be the
distances in km from `a`, `tp`, `tn` the time gaps in hours (floor 1/60 h).
Flag when all hold:
- `min(dp, dn) >= 20` km,
- `dp / tp > 400` and `dn / tn > 400` km/h (impossible travel),
- `haversine(p, n) <= max(5, 0.2 * min(dp, dn))` (the neighbours agree with
  each other; `a` is the odd one out).
Proposed = location of the nearer-in-time neighbour; confidence 0.9 if
`haversine(p, n) <= 1`, else 0.8. Evidence:
`"location 48.8584, 2.2945 is 8,950 km from photos 4 min before and 6 min after (near 37.4644, -122.1653): 134,000 km/h"`.

## Tests: `tests/test_detect_location.py`

Build `Asset`s directly (copy the `mk` helper approach from
`tests/test_detect_dates.py`). Cover at least:
- invalid: 0,0 -> finding (with proposal when located neighbours exist,
  None otherwise); lat 91 -> finding; a normal location -> none.
- missing: one photo with no GPS between two located photos 2 and 3 min away
  at the same place -> 0.9 finding with that location; neighbours 2 h away ->
  none; no located photos at all -> none; a screenshot -> none; a scan -> none;
  a photo with `date_source="file"` -> none; neighbours 25 km apart ->
  interpolated proposal at 0.55.
- outlier: five photos in San Francisco 5 min apart with the middle one in
  Paris -> one finding for the Paris one, proposing SF; a real flight (SF
  photo, then 11 h later Paris photos) -> none; a road trip (20 km in 30 min
  steps) -> none; two consecutive photos far away from their neighbours with
  each other 0 km apart -> no crash (finding not required).
- performance: 100,000 assets (half located) in under 10 s.

## Done when

`uv run pytest -q` passes in full. Put the final output in your report.

## Don't

- Don't change other modules except to import from them.
- No network, no geocoding, no third-party packages, no git commands that change state.
- Never read or write under `/Volumes/ext1/Photos Library.photoslibrary` or `../data`.
