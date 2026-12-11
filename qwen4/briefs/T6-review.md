# Task T6: `review` — decisions store, CLI approvals, local web UI

## Goal

`./photofix review --out DIR` lets the owner inspect findings and record
approve/reject decisions, one at a time or in bulk. It must also work with
no person for tests:
`./photofix review --out DIR --approve ID [--approve ID ...] --reject ID`
records those decisions and exits.

## Read first

`DESIGN.md` (output directory table), `SPEC.md` (review bullet), and
`src/photofix/cli.py`, `findings.py`, `model.py`. `DIR` holds
`findings.jsonl`, `assets.jsonl`, `summary.json` from `analyze`.

## Files

### `src/photofix/review.py`

Decisions store:
- `load_decisions(out_dir) -> dict` from `decisions.json` (missing -> {}).
- `record(out_dir, ids, decision) -> int`: decision is "approved",
  "rejected" or "clear" (removes). Every id must exist in `findings.jsonl`,
  else raise `ValueError` naming the unknown ids and record nothing. Value
  stored: `{"decision": ..., "at": <ISO local time>}`. Write atomically
  (temp file in DIR + `os.replace`). Returns the count changed.
- `approved_ids(out_dir) -> set[str]`.

Web server: `serve(out_dir, port=8765, open_browser=True)` with
`http.server.ThreadingHTTPServer` bound to **127.0.0.1 only**. Routes:
- `GET /` -> the single-page app (HTML+CSS+JS in one Python string, no CDN,
  no external URLs of any kind, no map tiles, no links to online maps).
- `GET /api/findings` -> JSON list: each finding dict plus `decision`
  (or null), `filename`, `device`, `kind`.
- `GET /api/summary` -> summary.json.
- `GET /api/neighbors?id=FINDING_ID` -> up to 5 assets before and 5 after
  the finding's asset in time (from assets.jsonl, sorted by date; skip
  dateless), each `{asset_id, filename, device, date, lat, lon, thumb}`
  where `thumb` is the thumbnail URL; mark the finding's own asset.
- `GET /thumb?asset=ASSET_ID` -> JPEG thumbnail. Only for asset ids present
  in assets.jsonl (look up the path there; never take a path from the
  request). Cache in `DIR/thumbs/<sha1(asset_id)>.jpg`. Make it with
  `magick <path>[0] -auto-orient -thumbnail 320x320 -strip <cache>`; for
  videos or if magick fails, try `qlmanage -t -s 320 -o <tmpdir> <path>`
  and move the png's converted jpeg into the cache; if everything fails,
  return a small SVG placeholder (`image/svg+xml`) saying "no preview".
  These commands only read the original.
- `POST /api/decide` with JSON `{"ids": [...], "decision": "approved"|"rejected"|"clear"}`
  -> calls `record`; returns `{"changed": n}`; 400 with message on error.

The page:
- Header: totals from summary (assets scanned, findings, approved, rejected, undecided).
- Filter bar: issue (select, with counts), category, minimum confidence
  (number input 0–1, step 0.05), group (text contains), decision status
  (all/undecided/approved/rejected), text search on filename/evidence.
- Bulk bar: "Approve N shown" / "Reject N shown" / "Clear N shown" acting on
  every finding matching the current filters (confirm() first, naming N and
  the filters). This is how bulk by issue type, confidence, or group works.
- List of cards (render at most 200, with a "show more" button): thumbnail,
  filename, device, issue, confidence, current vs proposed values side by
  side (date, lat/lon, highlighting the changed fields), evidence, group
  (click to filter by that group), Approve / Reject buttons, and current
  decision as a coloured badge.
- Clicking a card's "neighbours" button shows a strip of the neighbour
  thumbnails with their dates, devices and coordinates, the finding's own
  asset highlighted.
- Keyboard: j/k move the selection, a approve, r reject, n neighbours.
- Escape all text inserted into the DOM (file names come from disk).

### `src/photofix/cli.py`

Replace the `review` stub: `review --out DIR [--approve ID]... [--reject ID]...
[--list] [--port 8765] [--no-browser]`.
- With `--approve`/`--reject`: record them (an id in both -> error), print
  `review: approved 2, rejected 1`, exit 0. Unknown id -> message to stderr,
  exit 2, nothing recorded.
- `--list`: print one line per finding: id, decision, issue, confidence,
  asset_id; exit 0.
- Otherwise: start the server, print the URL, serve until Ctrl-C.
- Missing `DIR/findings.jsonl` -> message, exit 2.

## Tests: `tests/test_review.py`

Write findings/assets into `tmp_path` with the `findings` module writers.
- record approve/reject/clear; unknown id raises and writes nothing;
  decisions survive reload; CLI approve+reject exit codes and output; id in
  both -> exit 2; `--list` output.
- Server: start `serve(..., port=0, open_browser=False)` in a thread (make
  `serve` accept a `ready` callback or return the server so tests can get the
  real port and shut it down), then with `urllib.request`: `/` returns HTML
  containing no "http://" or "https://" except none at all (assert neither
  substring appears); `/api/findings` returns the findings; POST
  `/api/decide` changes decisions.json; `/thumb?asset=<id>` for a real
  fixture JPEG (make it with `magick -size 64x48 xc:red`) returns
  `image/jpeg`; `/thumb?asset=../../etc/passwd` returns 404;
  `/api/neighbors` returns the neighbours in time order.

## Done when

`uv run pytest -q` passes in full. Then start the server yourself on a tmp
DIR with a few fixture findings, fetch `/` and `/api/findings` with curl,
stop it, and put that output in your report.

## Don't

- No external URLs, CDNs, fonts, or map services in the page. Bind 127.0.0.1 only.
- Don't change detectors or scanners. No third-party packages, no network,
  no git commands that change state.
- Never write under `/Volumes/ext1/Photos Library.photoslibrary` or `../data`.
