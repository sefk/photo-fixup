# Contest log — team `claude` (orchestrator: Claude Opus 5.5)

Times are local (PST), 2026-12-08.

## Phase: design — 16:19 → 16:25

- Read SPEC.md / ORCHESTRATOR.md, probed the Photos.sqlite snapshot
  (read-only, `immutable=1`; plain `mode=ro` fails because the snapshot is in
  WAL mode). Found: 96,938 non-trashed assets; ZDATECREATEDSOURCE 1 = EXIF,
  0/3 = no embedded date (~6,500); 44,983 assets have the -180 "no location"
  sentinel; camera make/model in ZEXTENDEDATTRIBUTES.
- My `ls` of the library's `originals/`, and a read-only `exiftool` of one
  original, were both denied by the session's permission classifier
  ("Undermining Oversight"). Library mode is therefore designed to work from
  the DB snapshot alone; originals are referenced by path but not opened.
- Architecture: scanners (folder via exiftool, library via DB) → `Asset`
  list → independent detector modules → findings.jsonl; review (web UI +
  CLI flags) writes decisions.json; apply/undo with folder (exiftool) and
  library (AppleScript, injectable runner) backends.
- Split into 8 parallel worker briefs in `briefs/` (B1–B8), each owning
  disjoint files; a CLI/analyze integration brief follows once they land.

### Orchestrator-written code
| file | lines | why |
|---|---|---|
| pyproject.toml | 23 | project skeleton (uv, flat layout) |
| photofix/model.py | 116 | shared data contract (Asset, Finding, ids) so 8 workers can build in parallel |
| photofix/decisions.py | 40 | decisions.json contract shared by review and apply (parallel workers) |

## Phase: build — 16:25 →

8 workers launched in parallel at 16:25 (B1, B3–B7 Sonnet; B2, B8 Haiku).

## Worker tasks
| brief | model | start | end | min | rounds | outcome | my fixes |
|---|---|---|---|---|---|---|---|
| B8 scan-library | haiku | 16:25 | 16:27 | 1.3 | 1 | accepted; 9 tests pass, real snapshot 96,938 assets in ~1 s | none |
| B1 scan-folder | sonnet | 16:25 | 16:27 | 2.0 | 1 | accepted; 30 tests pass; uses Composite GPS for signed coords | none |
| B5 detect-location | sonnet | 16:25 | 16:28 | 2.5 | 1 | accepted; 45 tests pass, 100k assets in 1.3 s; dropped my redundant 'new cluster' guard with a sound argument | none |
| B2 fixture | haiku | 16:25 | 16:28 | 2.6 | 1 | accepted; 137 files, 29 planted errors, builds in ~2 s; sensibly resolved two contradictions in my brief (DSC numbering, implausible count 3 vs 4 listed) | none |
| B6 review | sonnet | 16:25 | 16:28 | 2.6 | 1 | accepted pending visual check (worker did not render the UI); 17 tests; added Host-header + JSON content-type checks and server-side bulk with expect_count | none |
| B7 apply/undo | sonnet | 16:25 | 16:29 | 3.6 | 1 | accepted; 16 tests; exact-tag undo, conflict resolution, injection-safe AppleScript ids; caught its own TZ bug in QuickTime writes | none (approval-fingerprint gap routed to B9) |
| B3 detect-dates | sonnet | 16:25 | 16:31 | 5.5 | 1 | accepted; 131 tests; documented 9 interpretations (mismatch only vs metadata dates; firmware-default needs no same-camera photo within a year). Risk noted: rule (c) has no TZ exemption | none |
| B4 detect-shifted | sonnet | 16:25 | 16:33 | 8 | 1 | accepted; 18 tests; added a binomial chance filter after its own perf data showed coincidental matches (4–5% residual in a saturated random world) | none |
