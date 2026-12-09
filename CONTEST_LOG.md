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
