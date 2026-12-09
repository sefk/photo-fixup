# Contest log: team qwen4

Orchestrator: Claude Opus 5.5. Worker: `qwen/qwen4-35b-a3b` via `local-agent`.
Times are local (PST), 2026-12-08.

## Phases

- 16:19 design start: read SPEC/ORCHESTRATOR, inspected snapshot schema
  (ZASSET, ZADDITIONALASSETATTRIBUTES, ZEXTENDEDATTRIBUTES). Found the snapshot
  needs `immutable=1` to open read-only.

## Orchestrator-written code

- `pyproject.toml` (15 lines), `photofix` wrapper (3 lines),
  `src/photofix/__init__.py` (1 line): scaffolding, before any worker run.
- `DESIGN.md` (design doc, not code): module layout and interfaces for briefs.

## Worker tasks

### T1 core (briefs/T1-core.md)
- qwen/qwen4-35b-a3b, 16:21–16:27 (4.8 min), 1 round. Accepted as is.
  88 tests pass. Reviewed model.py, filenames.py, findings.py in full; no fixes.

### T2 scan (briefs/T2-scan.md)
- qwen/qwen4-35b-a3b, 16:27–16:31 (4.7 min), 1 round. Accepted with a fix.
  99 tests pass. Worker correctly noticed the exiftool `-@ ARGFILE` form.
- Orchestrator fix (4 lines, scan_folder.py): videos read QuickTime
  `CreateDate` (UTC) as local wall time via the photo path, and the fallback
  looked up a nonexistent key `"QuickTime CreateDate"`. Fixed both.

### T3 dates (briefs/T3-dates.md)
- qwen/qwen4-35b-a3b, 16:32–16:37 (5.3 min), 1 round. Accepted.
  126 tests pass. Review found `_sequence_neighbours` scans all assets per
  candidate (O(n^2) on 97k assets); folded the fix into the T4 brief rather
  than a separate round.

### T4 shifted (briefs/T4-shifted.md)
- Attempt 1: qwen/qwen4-35b-a3b, 16:37–16:45 (7.8 min). FAILED: after
  reading files it spent ~6 min producing one large write, then the LM Studio
  connection dropped (`terminated: other side closed (UND_ERR_SOCKET)`). No
  changes left in the tree. Re-briefed with "edit in small steps" and rerun.
- Attempt 2: 16:46–16:52 (5.5 min). FAILED the same way (UND_ERR_SOCKET
  during a long generation, no edits). 5 local-agent processes were running
  on the machine (other teams share LM Studio). Split T4 into three briefs
  (T4a GPS runs + sequence index, T4b interleave, T4c sequence blocks) and
  ran with `--thinking low`.
- T4a (GPS runs + sequence index): 16:52–17:04 (11.6 min, --thinking low),
  1 round. Accepted as is. 133 tests pass; worker measured the index speedup
  (20k assets: 394 s -> 0.11 s).
- T4b (interleave): 17:04–17:11 (6.3 min, --thinking low), 1 round.
  Accepted with fixes. The worker correctly showed my brief's test scenario
  could not satisfy the brief's own uniqueness rule (adjacent hour shifts tie)
  and adjusted the test data instead of the rule, flagging it for me.
- Orchestrator fix (~12 lines, detect_dates.py): count each run photo once
  even if it matches several trusted devices; judge uniqueness only against
  shifts >= 2 h from the best; limit shifts to +-14 h (dropped whole-day and
  15–23 h shifts, which made a next-day camera run match a phone run).
- T4c (sequence blocks): 17:12–17:16 (3.7 min, --thinking low), 1 round.
  Accepted with a fix. 140 tests pass.
- Orchestrator fix (~8 lines, detect_dates.py): the block search scanned to
  the end of the group for every large gap (quadratic on a library where all
  IMG_ files share one group), and its consecutive-number check read
  `items[-1]` when i == 0. Now it stops at the first sequence break.
  60k-asset worst case: 0.36 s.

### T5 location (briefs/T5-location.md)
- qwen/qwen4-35b-a3b, 17:17–17:21 (3.2 min, --thinking low), 1 round.
  Accepted with a fix. 159 tests pass.
- Orchestrator fix (6 lines, detect_location.py): the timeline sorted UTC
  times (assets with an offset) together with naive local times (cameras
  without one), so a camera photo's "neighbours" were hours away. My brief
  asked for UTC-when-known; changed to local wall time throughout.

### T9 demo fixture (briefs/T9-fixture.md)
- qwen/qwen4-35b-a3b, 17:21–17:27 (5.6 min, --thinking low), 1 round.
  Accepted as is. 83 files, 27 planted errors; detectors score precision
  1.00 / recall 1.00, all proposals within tolerance, no findings on the
  negatives. 160 tests pass. (Caveat: I designed both the rules and the
  fixture, so this measures the code against my intent, not generalisation.)

### T8 library scanner (briefs/T8-library.md)
- qwen/qwen4-35b-a3b, 17:28–17:32 (3.7 min, --thinking low), 1 round.
  Accepted with a fix. Worker found the sqlite3 `.backup` argv quirk itself
  and moved GPS-time parsing into a shared `model.parse_gps_utc`.
- Orchestrator fix (5 lines detect_dates.py + 12 lines tests): library rows
  with EXIF but no time-zone offset have Photos' date in UTC and EXIF in
  local time, so rule 4 (EXIF vs shown) would flag ~785 of them. A
  whole-hour difference <= 14 h with no offset is now not a mismatch; test
  updated and a new test added.

### T6 review (briefs/T6-review.md)
- qwen/qwen4-35b-a3b, 17:33–17:38 (5.1 min, --thinking low), 1 round.
  Accepted (visual check below). 183 tests pass. 719-line review.py:
  decisions store, CLI approve/reject/list, 127.0.0.1 web UI with filters,
  bulk-by-filter, neighbours strip, keyboard, thumbnails via magick/qlmanage.

### T7 apply/undo (briefs/T7-apply.md)
- qwen/qwen4-35b-a3b, 17:39–17:45 (6.0 min, --thinking low), 1 round.
  Accepted with a fix. 199 tests pass from the worker.
- Orchestrator fixes:
  - apply.py (1 line): a dry run recorded findings already at their
    proposed value in applied.json. Dry run now writes nothing. Added a
    regression test (13 lines, test_apply.py) and confirmed it fails without
    the fix.
  - scan_folder.py (3 lines): files with no capture date took the file
    mtime's offset (this computer's zone), which leaked into date_missing
    proposals and would have been written as OffsetTimeOriginal.
  - detect_dates.py (1 line): "possibly a time-zone error" only for
    whole-hour differences up to 14 h (was shown for multi-day gaps).
- 17:39 looked at the review UI in headless Chrome against a copy of the demo
  outputs whose asset paths were blanked, so every thumbnail was the
  "no preview" placeholder (no photo pixels viewed).

## Verify (17:48–17:50)

Folder mode end to end on the demo fixture (83 files, scratchpad dir):
analyze (27 findings, second run fully cached), `review --approve` x4 and
`--reject` x1 (unknown id -> exit 2), `apply` with nothing approved -> 0
changes, `apply --dry-run` -> 12 "would change" lines, file md5 and out-dir
listing unchanged, `apply` -> 4 applied (dates and GPS verified with
exiftool), `apply` again -> 0, `undo` -> 4 restored (dates back, 0,0 back,
added GPS removed), `undo` again -> 0. 200 tests pass.

## Library run

- 17:33 `./photofix analyze --library ... --db ../data/snapshot/Photos.sqlite
  --out out/library` was refused twice by the Claude Code auto-mode
  permission classifier ("Undermining Oversight"); earlier, plain `ls`/`stat`
  of the library path were refused too. Not worked around; left for the user
  to run or allow.
- 17:52–17:54 the user ran the library command themselves (classifier
  refused it for me). 96,938 assets, 21,771 findings, 118 s (exiftool read
  ~95k local originals; cache warm afterwards).
- 17:54 sampled findings (metadata only). False-alarm buckets: EXIF vs
  shown date (3,530: whole-hour time-zone readings and video EXIF strings
  that are import dates), sequence blocks (3,101: coincidental 300+ photo
  blocks, because library mode puts all IMG_ files in one group), iPhone GPS
  "clock" runs that are only a mislabelled offset (wall time equals EXIF) or
  a GPS date-stamp off by 24 h, 79 "before the Pixel existed" hits from
  model "1.3 Megapixel". Looked real: 1970 iPhone 4S / 1980 Canon dates,
  Nikon D5000 runs kept on home time while travelling, Motorola DROIDX 1 h
  DST runs, camera photos near phone GPS. Wrote briefs/T10-library-fixes.md.

### T10 library false-alarm fixes (briefs/T10-library-fixes.md)
- qwen/qwen4-35b-a3b, 17:56–18:04 (8.7 min, --thinking low), 1 round.
  Accepted as is. 209 tests pass; demo fixture still 1.0/1.0. The worker
  rightly replaced one old test that the new rule 4 contradicts.

### T11 shift consistency (briefs/T11-shift-consistency.md)
- 18:05 spot check (metadata only): signal B's Nikon D5000 runs needed
  shifts of 1, 3 and 9 h within three weeks, with phone and camera both on
  Pacific time, so they are chance matches against a dense phone timeline,
  not clock errors. Signal C's remaining blocks were all on iPhones (saved
  or imported images reusing the IMG counter).
- qwen/qwen4-35b-a3b, 18:07–18:11 (5.0 min, --thinking low), 1 round.
  Accepted as is. 214 tests pass; demo fixture still 1.0/1.0. The worker
  noted honestly that the new contrast test also passes without the new
  rule.
- Orchestrator fix (4 lines detect_dates.py + 13 lines test): library-mode
  phone photos whose GPS stamp disagrees with the clock by odd amounts
  (3h 48m, 14h 52m) are stale GPS fixes, not clock errors; skipped (folder
  mode unchanged). Test confirmed to fail without the fix. 215 tests pass.

### Library run 2 (user, 19:47–19:48)
- With T10, T11 and the phone-clock fix: 96,938 assets, 12,950 findings,
  16 s (exiftool cache warm). Matched the preview re-detected from
  assets.jsonl exactly.
- Sampled (metadata only): location outliers look real (a 37.4217,
  -122.0829 default-location stamp between photos in Crete; 65,933 km/h
  jumps); date_mismatch mostly date edits made in Photos (0.5);
  date_missing 6,056, only 141 with a proposal. One bad group remained:
  500 Nikon D5000 photos "5h behind", although that day has only 8 iPhone
  photos. Signal B counted matched camera photos (310), not distinct
  partner photos. Wrote briefs/T12-interleave-partners.md.

### T12 interleave partners (briefs/T12-interleave-partners.md)
- qwen/qwen4-35b-a3b, 19:49–19:53 (4.7 min, --thinking low), 1 round.
  Accepted. The worker said honestly that its burst test also passes
  without the new rule.
- Orchestrator test (11 lines, test_detect_dates.py): 20 camera photos
  packed around 4 phone photos; confirmed to fail without the rule.
  217 tests pass; demo fixture still 1.0/1.0.
- Re-detect from assets.jsonl: date_shifted 634 -> 48. The 500 D5000
  photos now surface as date_mismatch: their EXIF says 2013-06-15 but
  Photos shows 2009-01-02 (before the D5000 shipped), so the date was
  changed in Photos. Reverting to EXIF is the plausible fix.

### Library run 3, final (user, 22:37)
- With T12: 96,938 assets, 12,841 findings, 17 s. Matched the preview
  exactly: date_missing 6,056, location_missing 5,817, date_mismatch 667,
  date_implausible 168, location_outlier 85, date_shifted 48. Confidence
  0.5–0.7: 8,635; 0.7–0.9: 2,700; 0.9–1.0: 1,506.
- 22:38 library phase end; REPORT.md final.
