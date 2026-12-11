# B4 detect-shifted

Goal: detect `date_shifted`: a run of photos from one camera whose clock is
offset from the truth by a constant, and propose corrected dates.

Files you own: `photofix/detect/shifted.py`, `tests/test_detect_shifted.py`.

API: `detect(assets: list[Asset], now: datetime) -> list[Finding]`.
Must be O(n log n)-ish: the real library has 97,000 assets and ~60 cameras.

Definitions:
- A *reference* asset has a trustworthy clock: `gps_datetime` present
  and consistent with its own `date` (|date - tz_offset - gps| < 3 min when
  tz_offset known, or within 2 min of a 15-min multiple when unknown), OR
  camera is a smartphone (make Apple / Google / samsung etc.) with
  `date_from_metadata` — phones set their clock from the network.
- A *session* = maximal run of one camera's assets (key `Asset.camera`,
  excluding "unknown", screenshots, scans, assets without
  `date_from_metadata`) sorted by `date`, split where the gap > 3 h.

Method A — interleave with reference device (primary):
For each non-reference camera session S (≥ 4 photos) and each *other*
reference camera R: take R's assets with date in [S.start - 26h, S.end + 26h].
Search offsets d in [-26h, +26h] (step: use candidate offsets
d = r.date - s.date for all pairs within that window, rounded to 30 s, then
score each distinct candidate) — score(d) = number of S photos that have an
R photo within ±90 s of s.date + d. Pick best d. Accept a shift when:
  - |d| ≥ 10 min, and
  - matched ≥ max(4, 50% of S), and
  - score(d) ≥ 3 × score(0-ish best within ±10 min) (the current alignment
    is clearly worse), and
  - the R photos involved are located within 50 km of each other or have no
    location (sanity; skip if not knowable).
Then emit one Finding per asset in S: proposed date = date + d (keep tz
offset if known; ISO via `model.iso`), group = `shift-<camera>-<S.start
date>`. Confidence: 0.6 base; +0.15 if d is within 2 min of a whole hour
(timezone mistake) or whole half-hour; +0.1 if matched ≥ 80% of S; +0.05
if ≥ 10 matches; cap 0.95. Evidence: "15 photos from Canon PowerShot S95 on
2016-09-10 are 9h00m ahead of 12 interleaved iPhone 6 photos (matched within
90 s at a constant offset)".

Method B — GPS time on the same camera: a session of a camera whose assets
carry `gps_datetime` and whose `date - gps` (minus tz_offset when known) is
constant (±2 min) across ≥ 3 photos but not a 15-min multiple ±2 min (so it
is a clock error, not a time zone) → shifted, proposed = gps UTC converted
with tz_offset (or, if tz unknown, date - (residual from nearest 15-min
multiple)), conf 0.8. Skip if B3's single-photo GPS mismatch would also
apply? No — you just emit; the orchestrator dedupes later.

Method C — sequence numbers within one camera: sort a camera's assets by
filename sequence number (same prefix, trailing digits, e.g. DSC_0145).
Find maximal runs (≥ 3 photos) whose dates jump by > 2 days relative to the
seq neighbours before and after (which agree with each other within 2 days)
while within the run the time deltas are normal. Propose shifting the run
by d = (time the run should start: just after the preceding neighbour) minus
(run's first date) — i.e. place the first run photo 1 min after the previous
neighbour; conf 0.5. Ignore runs that date_implausible would catch (dates
before 1990 or firmware defaults like 2000-01-01): skip them, B3 owns those.

Avoid false alarms: two independent phones on the same trip with correct
clocks must produce nothing; a camera session with no overlapping reference
photos at all must produce nothing; a camera that already matches the
reference (d≈0) must produce nothing.

Tests: hand-built Assets: (1) planted +9h Canon session interleaved with
20 iPhone shots → all 15 flagged, proposed = truth ±1 s, high confidence;
(2) correct interleaved camera → none; (3) camera session alone → none;
(4) Method B case; (5) Method C case; (6) a perf test with 50,000 synthetic
assets across 20 cameras finishing in < 10 s.

Done when: `uv run pytest -q tests/test_detect_shifted.py` passes.
