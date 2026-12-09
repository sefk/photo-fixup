# B6 review

Goal: the `review` step: a local web UI plus a non-interactive mode.

Files you own: `photofix/review.py`, `photofix/thumbs.py`,
`photofix/review_static/` (html/css/js if you split them out),
`tests/test_review.py`.

Inputs in OUT dir: `findings.jsonl` (format in SPEC.md, one Finding dict per
line), `summary.json`, optional `assets.jsonl` (one line per scanned asset:
{"asset_id","path","filename","date","lat","lon","camera"} — written by
analyze, used to show neighbouring photos; handle it being absent).
Decisions: use ONLY `photofix/decisions.py` (`load`, `record`,
`approved_ids`) — do not write decisions.json any other way.

API:
- `run_review(out_dir, approve: list[str], reject: list[str], port=8765,
  open_browser=True) -> int`: if approve or reject given: validate every id
  exists in findings.jsonl (unknown id → message to stderr, exit code 2, record
  nothing), record them, print a one-line summary, return 0 — no server.
  Otherwise start the web UI on 127.0.0.1 only and serve until Ctrl-C.
- `bulk_select(findings, issue=None, min_conf=None, max_conf=None,
  group=None) -> list[str]` (pure) used by the UI's bulk actions.

Web UI (stdlib `http.server`, single page, no external assets/CDNs):
- Left: filters (issue, category, confidence band, decision state, group,
  text search over path/evidence) and counts by issue.
- Main: paged list of findings (50/page): thumbnail, file name, issue,
  confidence, current → proposed values (dates and lat/lon; a proposed of
  null shows "no fix proposed"), evidence, group, decision state,
  Approve / Reject buttons. Keyboard: j/k move, a approve, r reject.
- Detail panel for the selected finding: bigger thumbnail, all fields, and a
  strip of neighbouring photos (from assets.jsonl, ±5 by date; or the other
  findings in the same group) with their dates/locations.
- Bulk: "approve/reject all matching current filter" with a confirm dialog
  showing the count; "approve all in this group". Bulk is a deliberate user
  action, never automatic.
- JSON endpoints: GET /api/findings?..., GET /api/finding/<id>,
  POST /api/decide {ids:[...], decision}, GET /thumb/<id>.
- Location: show coordinates and a link text only; NO map tiles or any
  network fetch (rule: nothing leaves the machine).
- Thumbnails (`thumbs.py`): `thumbnail(src_path, out_dir) -> Path | None`
  makes a 256px JPEG under OUT/thumbs/<sha1 of path>.jpg with
  `magick "<src>[0]" -auto-orient -thumbnail 256x256 jpg:<dst>` (works for
  HEIC/RAW/most); for videos try `ffmpeg -ss 0 -i src -frames:v 1` if ffmpeg
  exists, else None; cache by file existence; never write next to the
  source. Placeholder SVG when None. The source may be under the Photos
  library: read-only access only.

Tests: run_review with approve/reject ids (decisions persisted, unknown id
rejected with exit 2), bulk_select filters, and an HTTP test that starts the
server on a free port in a thread and exercises /api/findings and
/api/decide. Use a tiny findings.jsonl written by the test. Don't open
images with your Read tool; you may make test images with magick.

Done when: `uv run pytest -q tests/test_review.py` passes. Also start the
server against your test data and fetch `/` with curl to confirm it serves.
