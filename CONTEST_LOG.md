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
