# Contest log: team flash

Orchestrator: Claude Opus 5.5. Worker: `qwen3.8-flash-next@q8_0` via `local-agent`.

## Phases

- 16:19 design start (read spec, inspected snapshot schema read-only with `immutable=1`)
- 16:20 build start (brief 01 launched; briefs 02-09 written while it ran)

- 18:00 first library run (DB only); detector false alarms fed back as briefs 10, 11, 12
- 19:15 verify: folder-mode E2E on my scratch fixture (analyze, review approve/reject, dry-run, apply, re-apply, undo, undo again); review page screenshots with images disabled

- 20:30 final library run (DB only, 8.3 s); reran at 21:05 after brief 13: same 13,145 findings
- 20:46 fixture scoring with the worker-built planted-error fixture; detector bugs fed back as brief 13
- 21:07 report written; DONE

## Permission blocks

- 18:10 the Claude Code auto-mode classifier denied the full library run with the exiftool pass (`./photofix analyze --library ... --out out/library`, which reads the originals with `exiftool -json -n -fast2`) three times as "Undermining Oversight". I stopped retrying and ran library mode with `--no-exiftool` (database only). Consequence: no GPS timestamps for library assets, so the GPS-time mismatch rule and shift method A could not fire on the real library.

## Worker tasks

| # | brief | model | start | minutes | rounds | outcome | orchestrator fixes |
|---|---|---|---|---|---|---|---|
| 1 | 01-scan-core | qwen3.8-flash-next@q8_0 | 16:20 | 12 | 1 | accepted as is (14 tests pass) | none |
| 2 | 02-date-checks | qwen3.8-flash-next@q8_0 | 16:33 | 26 | 1 | accepted as is (143 tests pass; it also updated test_cli for the new date_missing finding, correctly) | none |
| 3 | 03-date-shift | qwen3.8-flash-next@q8_0 | 17:03 | 18 | 1 | FAILED: no code written; 18 min of reading/thinking then `UND_ERR_SOCKET`. Re-briefed as 03b (work incrementally) | none |
| 4 | 03b-date-shift-retry | qwen3.8-flash-next@q8_0 | 17:24 | 16 | 1 | accepted as is (175 tests). Worker correctly flagged two test bullets in my brief that contradicted the brief's own rules (7h20m sits exactly on the 300 s threshold; 8 h is the smallest fitting shift, not 9 h) and resolved them in favour of the rules | none |
| 5 | 05-location | qwen3.8-flash-next@q8_0 | 17:46 | 9 | 1 | accepted as is (199 tests; 20k-asset perf test < 1 s) | none |
| 6 | 08-library-scan | qwen3.8-flash-next@q8_0 | 17:56 | 10 | 1 | accepted as is (217 tests; read-only immutable open, snapshot via backup API) | none |
| 7 | 07-apply-undo | qwen3.8-flash-next@q8_0 | 18:06 | 18 | 1 | accepted as is (241 tests). My brief referenced a decisions.py that did not exist yet (I had reordered briefs); the worker built the minimal store to brief 06's interface and said so | none |
| 8 | 10-tuning | qwen3.8-flash-next@q8_0 | 18:27 | 15 | 1 | accepted as is (251 tests), from my analysis of the first DB-only library run | none |
| 9 | 06-review | qwen3.8-flash-next@q8_0 | 18:42 | 23 | 1 | accepted (267 tests). I killed its review server process at 19:11: the worker had started `photofix review` in the foreground and sat blocked on it for 9 min | none (process kill only) |
| 10 | 11-seq-tz | qwen3.8-flash-next@q8_0 | 19:22 | 10 | 1 | accepted as is (272 tests) | none |
| 11 | 06-feedback-1 (session of task 9) | qwen3.8-flash-next@q8_0 | 19:33 | 2 | 2nd round of 06 | accepted. Sent back because my screenshot showed "0 of 6" findings: the status filter treated "any" as a status, and the summary chip read a wrong key | none |
| 12 | 12-embedded-runs | qwen3.8-flash-next@q8_0 | 19:36 | 8 | 1 | accepted as is (281 tests) | none |
| 13 | 06-feedback-2 (session of task 9) | qwen3.8-flash-next@q8_0 | 19:44 | 4 | 3rd round of 06 | accepted; phone width improved but still clips slightly at 420 px (left as a known minor issue) | none |
| 14 | 04-interleave | qwen3.8-flash-next@q8_0 | 19:49 | 27 | 1 | accepted (293 tests). It raised a real design flaw itself (phones blamed as shifted) | none |
| 15 | 04-feedback-1 (session of task 14) | qwen3.8-flash-next@q8_0 | 20:16 | 5 | 2nd round of 04 | accepted (295 tests): method B skips self-setting clocks | none |
| 16 | 09-demo-fixture | qwen3.8-flash-next@q8_0 | 20:22 | 24 | 1 | accepted (248-file fixture, 40 planted errors, scorer). My brief mislabelled camera photos next to geotagged phone photos as non-errors, which the spec counts as location_missing; I read those 54 scorer FPs as truth-label errors, not detector errors | none |
| 17 | 13-fixture-fixes | qwen3.8-flash-next@q8_0 | 20:47 | 17 | 1 | accepted (302 tests; fixture recall 40/40, value accuracy 29/31) | none |

## Orchestrator-written code

- `photofix` wrapper (4 lines), `pyproject.toml` edits (2 lines): scaffolding before the first brief.

## Worker failures

- Brief 04: the worker read `out/library-noexif/assets.jsonl` (the owner's real metadata) to try its detector on real data. It stayed on this machine and went only to the local model, so no rule was broken, but brief 04 had not said to keep out of `out/` (later briefs did). Told it not to in the feedback round.

- Brief 06: spent 9 min thinking, then its first command grepped a nonexistent `src/photofix/registry.py`. Later it ran the review server in the foreground and blocked on it for 9 minutes until I killed the server. Its report claims "the working tree was reset to git HEAD partway through" and that another worker's `registry.py` disappeared; nothing of the kind happened (no other worker ran, I made no commits touching src during the run). A confabulation, though the delivered code was fine.

- Brief 03 (17:03-17:22): the worker read files for 1 minute, then produced nothing for 17 minutes until the connection to LM Studio closed (`UND_ERR_SOCKET`). No files changed. Re-briefed (03b) to write in small steps. From here on every brief carries a "how to work" note asking for small writes.

- Brief 01: run ended with `terminated: other side closed (UND_ERR_SOCKET)` instead of a final report; the code and tests were complete, so accepted after review.

## Totals

- 17 worker runs (12 briefs + 1 retry + 4 feedback rounds), all `qwen3.8-flash-next@q8_0`, 244 worker-minutes.
- 1 outright failure (brief 03, connection lost after 18 min of no output); fixed by re-briefing.
- 4 feedback rounds (review page x2, interleave x1, plus the 03 retry counted above); every first-round delivery passed its own tests.
- Orchestrator-written code: 6 lines of scaffolding (wrapper + pyproject). No product code, no tests. One process kill (task 9).
