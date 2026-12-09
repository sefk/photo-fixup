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
| src/photofix/review_static/app.js | 1 (token) | stray "null" in detail panel; cheaper than a round trip |
| src/photofix/detect/dates.py + test | 2 | future-date evidence embedded the current minute → findings not stable across reruns (flaky e2e); 2-line fix |

## Phase: build + tuning — 16:25 → 16:46 (worker rounds below; tuning interleaved with verify)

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
| B3 detect-dates | sonnet | 16:25 | 16:30 | 5.4 | 1 | accepted; 131 tests; documented 9 interpretations (mismatch only vs metadata dates; firmware-default needs no same-camera photo within a year). Risk noted: rule (c) has no TZ exemption | none |
| B4 detect-shifted | sonnet | 16:25 | 16:31 | 6.9 | 1 | accepted; 18 tests; added a binomial chance filter after its own perf data showed coincidental matches (4–5% residual in a saturated random world) | none |

### Early library preview (orchestrator, 16:31–16:34)
Before integration finished I ran the accepted detectors directly on the
snapshot (scratch scripts, not committed) to find tuning problems early:
- dates: 6,310 missing / 5,407 mismatch / 3,908 implausible. 3,599 of the
  implausible were "Canon PowerShot S100 before 2011" — the name is shared
  with the 2000 Digital ELPH; mismatch rule (c) (EXIF vs shown) would revert
  the owner's own fixes in Photos (e.g. EXIF 2001-01-01 vs shown 2016).
- shifted: 7,771 findings; Method A offsets were random across 228 groups
  (coincidental matching against dense phone streams), Method C fired on
  iPhones whose file numbers are not time-ordered.
- location: 43 outliers, the ones checked were two first-gen iPhones with
  coarse fixes 55 km apart shooting the same minutes.
Sent round-2 briefs T1/T2/T3 back to the original B4/B3/B5 workers (resumed
with context) at 16:34.
| T1 shifted tuning (B4 round 2) | sonnet | 16:34 | 16:36 | 2.0 | 2 | accepted; real-library date_shifted 7,771 → 84 (all Method C, 8 groups); Method A now silent on the real library (strict Bonferroni) | none |
| B9 cli-analyze | sonnet | 16:31 | 16:36 | 4.4 | 1 | accepted with follow-ups; wired CLI/analyze/e2e + approval fingerprints. Moved the package to `src/` because `./photofix` (required wrapper) collides with a `photofix/` package dir — my design bug, its fix is right. E2E failed precision (0.42): exposed shifted Method C cross-folder sequence FPs and the GPS-less-camera location_missing question | none |
| T2 dates tuning (B3 round 2) | sonnet | 16:34 | 16:37 | 2.6 | 2 | accepted; implausible 3,908 → 166, mismatch 5,407 → 2,021 (2,020 are conf-0.35 no-proposal EXIF flags). Found the root cause itself: "Motorola 1.3 Megapixel" matched "pixel" → Google Pixel | none |
| T3 location tuning (B5 round 2) | sonnet | 16:34 | 16:37 | 2.3 | 2 | accepted; outliers 43 → 25; flagged that in the remaining ones the *neighbours* may be wrong (tz hint) | none |
| T1b shifted fixture regression (B4 round 3) | sonnet | 16:37 | 16:41 | ~4 | 3 | accepted; root cause was tie-breaking among periodic-burst offsets (picked a slot-shifted offset that rule (a) then rejected); now prefers whole/half-hour then smaller |d|. Fixture 15/15 exact; snapshot unchanged at 84 | none |
| T3b location addendum (B5 round 3) | sonnet | 16:37 | 16:41 | 4.1 | 3 | accepted; found root cause of IMG_0017 null proposal (the Paris outlier poisoned the neighbour spread) → outliers excluded from evidence; GPS-less cameras capped at 0.5 | none |
| B2b fixture truth (B2 round 2) | haiku | 16:41 | 16:42 | 0.6 | 2 | accepted; GPS-less Canon photos near located iPhones marked location_missing per SPEC wording. E2E now precision 1.00 / recall 0.98 | none |

## Phase: verify (orchestrator) — 16:38 → 16:40
Fresh fixture, folder mode, all via `./photofix`:
- analyze: 137 assets, 53 findings, exit 0; e2e table precision 1.00 /
  recall 0.98 (missed one GPS-less Canon location_missing); all proposed
  values match the plants within tolerance except two implausible Nikon
  dates where truth says null and we propose a sequence-interpolated time.
- review: unknown id → exit 2, nothing recorded; `--approve ×6 --reject ×1`
  recorded.
- apply with nothing approved → 0 changes. `--dry-run` → printed 6 WOULD
  CHANGE lines, sha256 of every fixture file and the OUT listing identical.
- apply → 6 changes visible in exiftool; second apply → 0 changes,
  identical hashes. undo → exiftool dump of the touched files identical to
  before apply; second undo → 0.
- Review UI: screenshot taken headless with image loading disabled (no
  photo/thumbnail pixels viewed); layout, filters, counts, bulk and group
  actions, neighbour strip all present. `/thumb/<id>` serves image/jpeg
  (checked by content type and size only).
- Found one UI bug (stray "null" text in the detail panel: `replaceChildren`
  stringifies null). Fixed myself: 1 token in review_static/app.js:233.
| T1c shifted neighbour distance (B4 round 4) | sonnet | 16:43 | 16:44 | ~1 | 4 | accepted; Method C neighbours must be within 20 file numbers; snapshot 84 → 34 (7 groups) | none |
| T3c location timezones (B5 round 4) | sonnet | 16:43 | 16:46 | 3.3 | 4 | accepted; UTC gaps when offsets known, other-timezone candidates skipped; snapshot outliers 25 → 6, missing 3,206 → 3,127; fixture unchanged (P 1.00 / R 0.98). Reported a flaky e2e test it traced to time-of-day in dates evidence | none |

## Phase: library run (orchestrator) — 16:40 → 16:46
- 16:40 first full run: 96,938 assets, 11,812 findings in 6.9 s. Sampling
  showed location outliers caused by comparing wall-clock times across
  timezones and a Method C group bounded by a neighbour 446 file numbers
  away → T3c and T1c.
- 16:45 final run: 11,664 findings in 3.2 s, no detector errors
  (date_missing 6,310; date_mismatch 2,021; date_implausible 166;
  date_shifted 34; location_missing 3,127; location_outlier 6).
- `apply` never run in library mode; Photos.app never driven; the library
  volume was never read (library mode uses the snapshot only).

## End — 16:47
Totals: 17 worker tasks (Sonnet 14, Haiku 3), ~51 worker-minutes, all
accepted, none discarded; 340 tests pass. Orchestrator-written code: 179
lines of up-front contract/skeleton + 3 lines of fixes (table above).
Worker failures, plainly: T1 regressed the planted fixture case to 0/15
(caught by e2e, fixed in T1b); B6 shipped an unrendered UI with one
cosmetic bug; first-round detectors (B3/B4/B5) had heavy false positives on
real data (7,771 shifted, 3,599 bogus pre-release dates, 43 outliers),
fixed over rounds 2–4.
