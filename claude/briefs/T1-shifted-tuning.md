# T1 shifted tuning (round 2 for B4) — real-library false positives

Running `photofix.detect.shifted.detect` on the real snapshot (96,938 assets)
gave 7,771 date_shifted findings. Almost all are false:
- **Method A**: 228 groups with essentially random offsets (1d01h21m,
  19h27m, 8h47m, 2h30m, 0h24m …) for the same NIKON D5000 across adjacent
  weeks. A real wrong clock is persistent; random offsets mean coincidence.
  The dense iPhone stream matches almost any offset; the chance filter is not
  enough.
- **Method C**: 2,500+ on iPhones (iPhone 5, 6s, 3GS, 15 Pro…). Phone file
  numbers are not monotonic in time (saved/received images get IMG numbers,
  counters reset), and phone clocks are network-set.

Required changes (keep all existing tests green; update any whose premise
changes, and say which):
1. Method A matching is **one-to-one** (each reference photo matches at most
   one session photo; greedy by smallest residual), tolerance ±60 s.
2. Restrict candidate offsets to |d| ≤ 14 h.
3. Significance: Bonferroni-correct the chance test for the number of
   distinct candidate offsets scored (require p < 1e-4 / n_candidates).
4. Acceptance needs **one** of:
   (a) d within 2 min of a whole or half hour, matched ≥ 6 and ≥ 70 % of S;
   (b) the same offset (±3 min) independently found in ≥ 2 sessions of
       the same camera within 120 days, each with matched ≥ 4 and ≥ 50 %.
   Otherwise no finding.
5. Confidence for A: 0.55 base; +0.15 for (a)-type whole-hour; +0.15 when
   (b) corroborated by other sessions; +0.1 if ≥ 80 % matched; cap 0.92.
6. Method C: never for reference cameras (phones) — only for non-phone
   cameras; and require the run's own file numbers to be contiguous (no gap
   > 5 within the run).
7. Add regression tests: (i) a dense reference phone stream (1 photo/min for
   10 h) and an unrelated camera session of 30 photos at random times the
   same day → no finding; (ii) iPhone sequence with out-of-order numbers →
   no Method C finding; (iii) keep the planted +9h test passing (15/15).

Also write a tiny script (not a test) `scripts/shifted_on_snapshot.py` that
runs scan_library on the snapshot (`library="/Volumes/ext1/Photos Library.photoslibrary"`
is only used to build path strings — never accessed) with
`db="/Users/sefk/src/photo-fixup/data/snapshot/Photos.sqlite"` and
out_dir `.tmp/snap`, runs shifted.detect, and prints the count by method and
camera plus the list of groups with offset and match counts. Run it and
report the output (expect a few dozen findings at most; if it's hundreds,
say so and explain why).

Done when: `uv run pytest -q tests/test_detect_shifted.py` passes and the
script output is in your report. Files: photofix/detect/shifted.py,
tests/test_detect_shifted.py, scripts/shifted_on_snapshot.py. Do not commit.
