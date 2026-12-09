# Orchestrator brief: team `claude`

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
- Your workers: Claude Sonnet and Haiku subagents, via the Agent tool with `model: "sonnet"` or `model: "haiku"` set explicitly. Nothing else.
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

## Driving your workers

Use the Agent tool with `model` set explicitly to `sonnet` or `haiku` on
every call (otherwise the worker inherits your model, which breaks the
contest). Give each a written brief: goal, files, approach, done-when with
the exact test command, don'ts, and "do not commit". Independent pieces may
run in parallel if they touch different files. Choose Sonnet or Haiku per
task as you judge best, and log which.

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
