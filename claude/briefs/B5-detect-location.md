# B5 detect-location

Goal: detectors for `location_missing`, `location_invalid`, `location_outlier`.

Files you own: `photofix/detect/location.py`, `photofix/geo.py`,
`tests/test_detect_location.py`.

API: `detect(assets: list[Asset], now: datetime) -> list[Finding]`.
Must handle 97,000 assets quickly (sort by time once; sliding windows).
`geo.py`: `haversine_km(lat1, lon1, lat2, lon2)`, `valid(lat, lon)`.

Time base: assets sorted by `date` (naive local). Only assets with
`date_from_metadata` True, date year ≥ 1990, not screenshots, not scans
take part as evidence or candidates for missing/outlier (their time is not
trustworthy). An asset gets at most one location finding (invalid >
outlier > missing).

Rules:
- **location_invalid**: has_location and (|lat| > 90 or |lon| > 180, or both
  |lat| < 1e-4 and |lon| < 1e-4 (null island), or NaN). Applies to any asset
  (even screenshots). Proposed: neighbour location as in location_missing if
  available (conf 0.8), else proposed null with conf 0.9 (evidence says the
  value is junk; we can't tell the right one).
- **location_missing**: no location (or invalid), and there are located
  *valid* neighbours (any device) within ±30 min. Need either: one neighbour
  before and one after within 30 min that are within 1 km of each other
  (bracketed; proposed = time-interpolated point; conf 0.85 if both within
  10 min else 0.7), or ≥ 2 neighbours on one side within 15 min that agree
  within 0.5 km (proposed = nearest-in-time neighbour; conf 0.6). If the
  neighbours disagree (spread > 2 km) → no finding. Skip photos whose
  neighbours are all from > 30 min away. Proposed lat/lon rounded to 6 dp.
  Evidence: "No location; 3 photos within 8 min (iPhone 6) were taken within
  0.2 km of each other at 37.7412,-119.5934". group =
  `event-<date of first neighbour, yyyy-mm-dd-hh>`.
- **location_outlier**: located asset P with valid previous and next
  located neighbours A, B (nearest in time, any device, each within 2 h of P)
  where dist(A,B) < 5 km, dist(A,P) > 50 km, dist(P,B) > 50 km, and implied
  speeds A→P and P→B both > 900 km/h (use max(time gap, 1 min)).
  Proposed: interpolated A/B location (conf 0.8; 0.9 if speeds > 3000
  km/h). Evidence names the distances and minutes. Don't flag if P is
  itself the start of a new consistent cluster (the next 2 located photos
  after P are near P) — that's real travel.

Avoid false alarms: a real flight (photos at SFO, then 2 h later at JFK, then
more at JFK) → nothing. Old camera photos with no phones nearby → nothing.

Tests: hand-built Assets for each rule firing and the false-alarm cases
above; plus a perf test of 100,000 assets in < 10 s.

Done when: `uv run pytest -q tests/test_detect_location.py` passes.
