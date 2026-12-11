# photofix contest: results and state

Written by the judge (Claude Fable 5.2) on 2026-12-11. The contest ran on
2026-12-08. Three Opus 5.5 orchestrators each built the tool in
[SPEC.md][spec] with a different worker model, then ran it over the real
library.

## Verdict

- **Best tool to use: `claude/`** (Sonnet and Haiku workers). Fastest by
  10x, the best review page, and the only one that ties an approval to the
  values the owner saw. Its detectors are the most conservative.
- **Most detected: `qwen4/`** (`qwen/qwen4-35b-a3b`). Highest recall on the
  hidden fixture, but Opus hand-fixed bugs in six of its deliveries, and its
  one unique catch proposes the wrong value.
- **Least hand-holding: `flash/`** (`qwen3.8-flash-next`). Opus wrote no
  product code. Slowest by far, and its review page shows no thumbnails.

## Scores

| | `claude` | `qwen4` | `flash` |
|---|---|---|---|
| Finished | 16:47 | 22:37 | 21:07 |
| Wall-clock from 16:19 | 28 min | 6 h 18 m (about 4.5 h of it waiting on the owner) | 4 h 48 m |
| Worker runs / outright failures | 17 / 0 | about 15 / 2 | 17 / 1 |
| Code Opus wrote | 179 lines skeleton, 3 lines fixes | about 19 scaffolding, 45 fixes, 50 tests | 6 lines scaffolding |
| Fixture precision | 1.00 | 1.00 | 1.00 |
| Fixture recall (39 planted) | 0.46 | 0.85 | 0.62 |
| Proposed fixes correct | 10 of 10 | 10 of 25 | 10 of 10 |
| Unapproved apply, dry-run, re-apply, undo | safe | safe | safe |
| Approved proposal edited after review | refused as stale | applied | applied |
| Tests passing | 340 | 217 | 302 |
| Source / test lines | 3,891 / 3,782 | 3,581 / 3,074 | 5,318 / 3,684 |

The `qwen4` wall-clock is not comparable: its orchestrator could not read the
library volume and waited for the owner to run each library pass. Its build
phase took about 1.5 hours. The two local teams also shared one GPU.

Fixture detail:

- Wrong-clock camera run (15 photos, 9 h off, shown by GPS time): only
  `qwen4` found it, and all 15 fixes are one hour out (standard time used
  where daylight time applied). `claude` accepts any whole-hour gap as a
  plausible timezone; `flash` missed it too.
- Undated files (6): only `flash` flagged them. The other two skip files
  named `scan_*`, which the fixture happened to use, so this is partly the
  fixture's bias.
- No tool raised a false alarm on the traps (an old camera with no GPS, a
  flight across timezones, file names that agree with EXIF).

## Worker models

- **Sonnet / Haiku**: every brief accepted on the first round; eight ran in
  parallel, which is most of the speed gap. Weakness: tuned to the brief's
  test cases, so the first detectors had heavy false positives on real data
  until rounds 2 to 4.
- **qwen4-35b-a3b**: 4 to 9 minutes a task. Two runs died on dropped LM
  Studio connections during long writes. Opus fixed timezone handling,
  quadratic loops and a dry-run that wrote state.
- **qwen3.8-flash-next**: every first-round delivery passed its own tests and
  it caught three errors in Opus's briefs. 9 to 27 minutes a brief, one
  18-minute silent stall, one blocked on a server it started, one invented
  account of the tree being reset.

## Real library (96,938 assets)

`qwen4` read EXIF from the originals; `claude` and `flash` used the database
snapshot only, because their sessions were blocked from the library volume.

| | `claude` | `qwen4` | `flash` |
|---|---|---|---|
| Total | 11,664 | 12,841 | 13,145 |
| `date_missing` | 6,310 | 6,056 | 6,573 |
| `location_missing` | 3,127 | 5,817 | 5,815 |
| `date_mismatch` | 2,021 | 667 | 32 |
| `date_shifted` | 34 | 48 | 483 |
| `date_implausible` | 166 | 168 | 203 |
| `location_outlier` | 6 | 85 | 39 |

- All three flag the same 6,483 assets for dates and the same 3,133 for
  location. On those 3,133 the proposed coordinates agree within 1 km.
- `qwen4` and `flash` add about 2,700 more location findings, mostly low
  confidence, from one neighbour up to 30 minutes away.
- About 6,000 `date_missing` findings are downloaded or received images with
  no recoverable date; between 10 and 141 get a proposal.
- Date fixes proposed by two or more tools agree within an hour for 611
  assets and disagree for 25.
- Open question for the owner: about 500 Nikon D5000 photos show in Photos as
  2 January 2009, before that camera shipped, while EXIF says 15 June 2013.
  `qwen4` and `flash` propose the 2013 date; `claude` flags them with no fix.

## State of each sub-project

Each team built in its own git repo during the contest. On 2026-12-11 the
three were folded into this repo as `claude/`, `qwen4/` and `flash/`, each by
a merge commit that keeps the team's history. Those older commits have their
paths at the repo root, so `git log -- claude/src` stops at the fold; use
`git log <fold-commit>^2` to read a team's history. The original git
directories are kept in the git-ignored `.tmp/team-git-backup/`.

Each directory holds `REPORT.md` (architecture, how to run,
self-assessment), `CONTEST_LOG.md` (every worker task and orchestrator fix),
`briefs/`, and a git-ignored `out/library/` with the real findings.

| | `claude` | `qwen4` | `flash` |
|---|---|---|---|
| Fold commit | `162c324` | `26ebeac` | `d0834b0` |
| Team head before the fold | `62034e5` | `671a070` | `977c0d1` |
| Commits | 17 | 29 | 41 |
| Library findings | `out/library/` | `out/library/` (run 3) | `out/library/`, `out/library-noexif/` |

Known defects, none fixed:

- `claude`: no EXIF pass in library mode; GPS-time check has no longitude
  sanity test; skips `scan_*` files for `date_missing`.
- `qwen4`: approvals are not bound to the proposal; shift fixes ignore
  daylight time; skips `scan_*` files.
- `flash`: review thumbnails are always grey placeholders
  (`review_server.py` expects kind `image`, assets say `photo`); approvals
  not bound to the proposal; no GPS-time shift detection on the fixture.
- All three: library-mode apply (AppleScript through Photos) has only been
  run against a fake. Nothing has been applied to the library.

## Not in git

- `data/snapshot/Photos.sqlite`: 3.7 GB database snapshot from 2026-12-08.
- `*/out/`: findings and caches, which contain personal metadata.
- The hidden fixture's images. [judge/make_hidden_fixture.py][gen] rebuilds
  them (seeded); [judge/truth.json][truth] is the answer key.

## Reproducing the judging

```
python3 judge/make_hidden_fixture.py /tmp/fx/photos
(cd claude && ./photofix analyze --folder /tmp/fx/photos --out /tmp/fx/out)
python3 judge/score.py judge/truth.json /tmp/fx/out/findings.jsonl
python3 judge/compare_library.py      # from the repo root
python3 judge/compare_fixes.py
```

[judge/safety.sh][safety] runs the approval, dry-run, apply and undo tests;
its paths point at the judge's scratch directory and need editing first.

## Next steps

1. Decide the D5000 question above.
2. Port `qwen4`'s GPS-time shift check (with the daylight-time fix) and
   `flash`'s undated-file handling into `claude`, and add an EXIF pass.
3. Rerun, review, back up the library, and apply a handful of photos first.

[spec]: SPEC.md
[gen]: judge/make_hidden_fixture.py
[truth]: judge/truth.json
[safety]: judge/safety.sh
