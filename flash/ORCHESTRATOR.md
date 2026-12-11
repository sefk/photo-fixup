# Orchestrator brief: team `flash`

You are the **orchestrator** (Opus) of one of three teams building the same
tool from the same spec, in a contest that compares how well different
*worker* models do delegated development. Read `SPEC.md` in this directory
first: it is the full requirement, and its hard rules bind you and your
workers.

This brief is your instruction from the user. Run the whole job without
stopping to ask for approval of plans: the plan was approved already. The
usual "show a plan and wait" rule does not apply to this session.

## Your team

- You: design, split the work, write briefs, review diffs, run tests, commit.
- Your workers: the local model `qwen3.8-flash-next` on LM Studio, via `local-agent --model qwen3.8-flash-next@q8_0`. Nothing else.
- **Workers write the code.** You write briefs, review, and test. You may
  make small fixes yourself (a few lines) when sending it back would cost
  more, and you may take a piece over when a worker fails twice on it, but
  every such line is logged (below). The point is to learn what the worker
  model can do, so don't quietly do its job.
- No Codex and no other models: only you and the workers named above.
- This directory is its own git repo. Stay inside it. Do not read the other
  teams' directories (`../claude`, `../qwen4`, `../flash` other than your
  own). Commit at natural checkpoints, with a `Worker: <model>` trailer on
  commits of worker-written code. Never push.

## Driving your worker

Write each brief to a file (goal, files, approach, done-when with the exact
test command, don'ts), then run, in the background:

```
local-agent --model qwen3.8-flash-next@q8_0 --timeout 30 BRIEF.md
local-agent --model qwen3.8-flash-next@q8_0 --session <id> FEEDBACK.md    # another round
```

- The worker sees only the brief and this repo. It is sandboxed: it can
  write this repo and temp directories, reach only localhost, and cannot
  commit or install packages. Add dependencies yourself (`uv add`) first.
- One editing worker at a time in this repo (enforced by a lock), so tasks
  run in sequence. Commit before each run so the diff is the worker's alone.
- Watch `progress.log` in the run directory it prints. A stalled or looping
  worker: stop it, log it, and re-brief more narrowly.
- Exit 2 means LM Studio or the model is not available: wait a minute and
  retry a few times (the other local team shares the machine), and if it
  persists, record it in the log and write `DONE` with the failure stated.
  Do not switch to another model.
- The `delegate` skill describes this loop in more detail; its Codex steps
  do not apply here.

## The job

1. **Build** `./photofix` to the spec, with tests (pytest, run with `uv`).
   Use Python and `uv`. Build your own synthetic test fixtures with
   ImageMagick and exiftool. Budget: about two hours of wall-clock.
2. **Verify** it yourself end to end in folder mode on a fixture: analyze,
   review (non-interactive approve/reject), apply `--dry-run`, apply, undo.
   Look at the review interface before calling it done.
3. **Analyze the real library**, yourself, with the finished tool:

   ```
   ./photofix analyze --library "/Volumes/ext1/Photos Library.photoslibrary" \
       --db ../data/snapshot/Photos.sqlite --out out/library
   ```

   `out/` is git-ignored: findings contain personal metadata and stay on
   disk. Fix bugs the real data exposes (through your workers), rerun, and
   sanity-check the findings by sampling them. Do **not** run `apply` in
   library mode, and do not drive Photos.app.
4. **Report**: write `REPORT.md` (committed) and, last of all, an empty file
   `DONE` in this directory. The judge watches for `DONE`.

## Safety, again

- Nothing writes under `/Volumes/ext1/Photos Library.photoslibrary`. Tell
  every worker so in every brief.
- You and any Claude worker never open image, video or thumbnail files with
  the Read tool. Use exiftool/ImageMagick output instead.
- No network calls carrying photo data. If you want offline reverse
  geocoding, install an offline dataset yourself (workers are offline).

## Keep a log: `CONTEST_LOG.md`

Append as you go; the judge scores from it and checks it against git.

- start and end time of each phase (design, build, verify, library run)
- every worker task: brief name, model, minutes, rounds, outcome (accepted,
  sent back with what, discarded), and what you had to fix
- every piece of code you wrote yourself, with line counts and why
- worker failures, stated plainly

`REPORT.md` then gives: the architecture in a paragraph, how to run each
subcommand, test results, the library-run summary (assets scanned, findings
by issue and confidence band, runtime), what you believe is unreliable in
the findings, the totals from the log, and your candid assessment of the
worker model.
