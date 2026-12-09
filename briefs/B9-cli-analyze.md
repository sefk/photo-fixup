# B9 cli-analyze (integration)

Goal: wire everything into the `./photofix` command and the `analyze`
pipeline, and add an end-to-end test on the synthetic fixture.

Files you own: `photofix/cli.py`, `photofix/analyze.py`, `photofix/__main__.py`,
`./photofix` (executable wrapper), `tests/test_cli_e2e.py`,
`tests/test_analyze.py`. Read the existing modules first; you may make
small, clearly necessary fixes in other modules, but list each one in your
report with the reason.

Existing pieces (already written and tested):
- `photofix/scan_folder.py: scan_folder(root, out_dir, progress=None) -> list[Asset]`
- `photofix/scan_library.py: scan_library(library, db, out_dir, progress=None) -> list[Asset]`
- detectors, each `detect(assets, now) -> list[Finding]`:
  `photofix.detect.dates`, `photofix.detect.shifted`, `photofix.detect.location`
- `photofix/review.py: run_review(out_dir, approve, reject, port, open_browser) -> int`
- `photofix/apply.py: run_apply(out_dir, dry_run) -> int`, `run_undo(out_dir, dry_run) -> int`
- `tests/make_fixture.py: build(outdir) -> dict` (writes `<outdir>.truth.json`)

CLI (argparse), exactly per SPEC.md:
```
./photofix analyze (--library PATH [--db SNAPSHOT] | --folder PATH) --out DIR [--no-cache]
./photofix review  --out DIR [--approve ID ...] [--reject ID ...] [--port N] [--no-browser]
./photofix apply   --out DIR [--dry-run]
./photofix undo    --out DIR [--dry-run]
```
`./photofix` wrapper: POSIX sh, resolves its own directory, then
`exec uv run --quiet --project "$DIR" python -m photofix "$@"`. Must work
when invoked from any cwd.

`analyze.run_analyze(mode, root, db, out_dir, now=None) -> dict(summary)`:
1. Scan with progress printed to stderr (`\r` updates, e.g.
   "scanning 12000/97000 (12%) 34 s").
2. Write `OUT/assets.jsonl` (asset_id, path, filename, date (iso), lat, lon,
   camera, kind, date_from_metadata) — used by review for neighbours.
3. Run detectors (time each; print counts). Dedupe: at most one *date*
   finding per asset (keep date_implausible if present; else the highest
   confidence; ties prefer date_shifted) and at most one *location* finding.
   A detector that raises must not kill the run: log the traceback to
   stderr, record the error in summary["errors"], continue.
4. Write `OUT/findings.jsonl` sorted by (category, issue, current date,
   asset_id), atomically (tmp + rename). Findings ids come from Finding.
   Preserve `decisions.json` across reruns (ids are stable; never delete it).
5. Write `OUT/summary.json`: mode, root, db, started_at, duration_s,
   assets_scanned (+ photos/videos), findings_total, by_issue,
   by_category, by_year (year of current date, "unknown" if none),
   by_confidence_band ("0.0-0.5", "0.5-0.7", "0.7-0.85", "0.85-1.0"),
   errors, and per-detector timings.
6. Exit 0 when findings are written.

Tests:
- `tests/test_analyze.py`: run_analyze with a monkeypatched scanner returning
  hand-built Assets — dedupe rules, summary counts, detector error isolation,
  decisions.json preserved on rerun, ids stable across reruns.
- `tests/test_cli_e2e.py` (mark slow; skip without exiftool/magick): build
  the fixture into tmp_path, run `./photofix analyze --folder ... --out ...`
  as a subprocess, compare findings to truth: print a per-issue table of
  planted vs found vs false positives; assert recall ≥ 0.8 and precision
  ≥ 0.8 overall (asset_id+issue matching); then `review --approve` two ids,
  `apply --dry-run` (no file changed: compare sha256 of all files),
  `apply` (changes visible with exiftool), second `apply` is a no-op,
  `undo` restores sha-identical metadata values (compare exiftool -json
  of the touched files before/after, ignoring File:* tags).
  If precision/recall is below target, do NOT tune the detectors yourself:
  report the table and the misses/false positives with their evidence.

Done when: `uv run pytest -q` (whole suite) passes, or you report exactly
which e2e expectations fail and why.

## Addendum: approvals must bind to what was reviewed

Finding ids are stable across reruns, so after a rerun of `analyze` an old
approval would apply a *new* `proposed` value nobody reviewed. Fix:
- `photofix/decisions.py`: `record()` also stores `"fp"`: sha1 of
  `json.dumps({"proposed": f["proposed"], "current": f["current"]}, sort_keys=True)`
  for each id, read from `OUT/findings.jsonl` (add an optional
  `findings: dict[id, dict] | None` parameter; load the file when None).
  Add `fingerprint(finding_dict) -> str`.
- `photofix/apply.py`: only apply an approved finding whose current
  fingerprint equals the stored one; otherwise print
  `STALE APPROVAL <id>: finding changed since review; re-review it` and skip.
  Decisions without "fp" (legacy) are treated as stale.
- `photofix/review.py` keeps calling `decisions.record` (check it still works).
- Tests in tests/test_apply.py / tests/test_review.py for the stale case.
