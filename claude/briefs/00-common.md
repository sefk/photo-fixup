# Common rules for every worker (read first)

Project: `photofix`, a Python 3.12 tool (managed with `uv`) that finds and
repairs photo metadata errors. Repo root: `/Users/sefk/src/photo-fixup/claude`.
Read `SPEC.md` there: it is the requirement. The shared data contract is
`photofix/model.py` (Asset, Finding, finding_id, iso, current_of) and
`photofix/decisions.py` — read both; **do not edit them** (ask in your report
if you think they need a change).

Hard rules (breaking one disqualifies the project):
- Nothing may ever write, create or delete anything under
  `/Volumes/ext1/Photos Library.photoslibrary`. Don't touch that path at all
  unless your brief says so, and then read-only.
- Never open an image, video or thumbnail file with your Read tool. Use
  `exiftool` / `magick identify` text output instead.
- No network calls. No new third-party dependencies (stdlib only; pytest is
  available for tests).
- Stay inside the repo root. Write only the files your brief names (plus temp
  files under `.tmp/` or pytest's tmp_path).
- **Do not commit**, do not run git commands that change state.

Conventions:
- Run tests with `uv run pytest -q <your test files>` from the repo root.
- Datetimes in Asset are naive local wall-clock unless the field says aware.
- Keep functions small and pure where possible; no global state.
- Your report back: files written, test command + result, and anything you
  were unsure about or left undone. Be candid about failures.
