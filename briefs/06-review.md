# Brief 06: `review` — decisions store, CLI decisions, local web review page

**How to work:** start writing code within your first few steps; don't plan the whole task up front. Keep each file write short (under ~150 lines; add more with further edits) and run `uv run pytest -q` after each piece.

Python project managed by `uv`, package in `src/photofix/`. Read `SPEC.md`
(the `review` part of "Command-line contract", "Hard rules") and the existing
`cli.py`, `findings.py`, `asset.py`. Standard library only (`http.server`,
`json`, `subprocess`, ...); don't install packages or edit `pyproject.toml`.

SAFETY: never create, change or delete anything under
`/Volumes/ext1/Photos Library.photoslibrary` or any `*.photoslibrary`
directory. Review only *reads* originals (to make thumbnails) and writes only
inside the `--out` directory. Never open image files with a file-reading
tool; check thumbnails with `exiftool`/`magick identify` output instead.

## `src/photofix/decisions.py`

This file already exists (it was started for `apply`). Read it first; keep its
existing functions working (`apply.py` and `tests/test_apply.py` use them) and
add whatever below is missing.

- Decisions live in `OUT/decisions.json`: `{"<finding id>": {"decision": "approved"|"rejected", "at": "<ISO time>", "via": "cli"|"web"}}`.
- `load_decisions(out) -> dict`, `record(out, ids, decision, via) -> int` (returns
  how many were recorded; raises `ValueError` listing any id that is not in
  `findings.jsonl`; writes atomically with a temp file + `os.replace`).
- `clear(out, ids)` removes decisions (back to undecided).
- `select_ids(findings, *, issue=None, min_confidence=None, max_confidence=None, group=None, category=None) -> list[str]`:
  ids of findings matching every given filter (bulk selection).

## CLI (`cli.py`)

```
./photofix review --out DIR [--approve ID ...] [--reject ID ...] [--clear ID ...]
                  [--approve-where] [--reject-where] [--issue I] [--group G]
                  [--category C] [--min-confidence X] [--max-confidence X]
                  [--port 8765] [--no-browser]
```

- `--approve`/`--reject`/`--clear` are repeatable (`action="append"`). When any is
  given, record them, print `approved N, rejected M`, and exit 0 (exit 2 with a
  message for unknown ids, recording nothing).
- `--approve-where` / `--reject-where`: bulk decision on every finding matching
  the filters (`--issue`, `--group`, `--category`, `--min-confidence`,
  `--max-confidence`). Refuse (exit 2) if no filter is given, so there is no
  accidental approve-everything. Print the count and exit 0.
- `review --out DIR --list` prints one line per finding: id, issue, confidence,
  decision (or `-`), asset_id, current -> proposed. Exit 0.
- With none of the above, start the web review server (below) on
  127.0.0.1:PORT, print the URL, open it with `webbrowser.open` unless
  `--no-browser`, and serve until Ctrl-C.

## Web review (`src/photofix/review_server.py` + `src/photofix/review_page.html`)

Bind to `127.0.0.1` only. Use `http.server.ThreadingHTTPServer`. Load the page
with `importlib.resources.files("photofix") / "review_page.html"`.

Endpoints:
- `GET /` -> the page.
- `GET /api/findings` -> `{"findings": [... each finding dict plus "decision": "approved"|"rejected"|null], "summary": <summary.json>}`.
- `GET /api/neighbors?id=F&n=6` -> up to n assets before and n after the finding's
  asset, by date, from `OUT/assets.jsonl` (each: asset_id, filename, date, lat, lon,
  model, and `finding_ids` for any findings on that asset).
- `GET /thumb?asset=ASSET_ID` -> a JPEG thumbnail, max 320 px. Make it once with
  `magick "<path>[0]" -auto-orient -thumbnail 320x320 OUT/thumbs/<sha1 of asset_id>.jpg`
  for images, or for videos `ffmpeg -ss 1 -i <path> -frames:v 1 -vf scale=320:-1 OUT/thumbs/<sha1>.jpg`
  (fall back to `-ss 0`). Cache in `OUT/thumbs/`. If making it fails, return a
  small grey placeholder made with `magick -size 320x240 xc:#ccc`. Only serve
  assets listed in `assets.jsonl` (never arbitrary paths). Use argument lists
  with subprocess, never a shell string.
- `POST /api/decide` with JSON `{"ids": [...], "decision": "approved"|"rejected"|"clear"}`
  -> records via `decisions.record`/`clear` with `via="web"`; returns `{"ok": true, "count": N}`.

The page (plain HTML + CSS + vanilla JS, no external URLs or CDNs at all):
- Header with summary counts (by issue, approved/rejected/undecided).
- Filter bar: issue (select), category, decision status, min confidence (number),
  group (text), free-text search over asset_id/evidence.
- A list of finding cards for the filtered set (paginate, 50 per page). Each card:
  thumbnail (`<img loading="lazy" src="/thumb?asset=...">`), asset_id, issue,
  confidence, evidence, a small table of current vs proposed (date, lat, lon;
  proposed `null` shown as "unknown — needs manual fix"), decision badge, and
  Approve / Reject / Clear buttons.
- Clicking a card's "Neighbours" button shows a strip of neighbouring photos'
  thumbnails with their dates and models, highlighting the finding's photo.
- Bulk bar: "Approve all N shown" / "Reject all N shown" (the whole filtered set,
  not just the page), each behind a `confirm()` dialog stating the count and filters.
  Also on every card with a `group`: "Approve whole group (N)".
- Keyboard: `j`/`k` move between cards, `a` approve, `r` reject.
- Works in light and dark mode (`prefers-color-scheme`), readable at phone width.

## Tests: `tests/test_review.py`

Build an OUT dir by hand in `tmp_path` (write a `findings.jsonl` with 4 findings,
an `assets.jsonl`, a `summary.json`; make one real JPEG for a thumbnail with
`magick -size 64x48 xc:gray`). Cover: CLI `--approve`/`--reject` record decisions
and persist; unknown id -> exit 2 and nothing recorded; `--approve-where` with
`--issue` and `--min-confidence` approves exactly the matching ones;
`--approve-where` with no filter -> exit 2; `--list` output. Start the server on
port 0 in a thread and check `/api/findings`, `/api/neighbors`, `/thumb` (returns
JPEG bytes starting `\xff\xd8` and creates the cache file), `/thumb` for an
unknown asset -> 404, and `POST /api/decide`. Shut the server down at the end.

## Done when

`uv run pytest -q` passes (all tests, old and new). Report what you built and the
final test summary line.

## Don'ts

- No external network resources in the page (no CDN, fonts or map tiles).
- Don't change detectors, `Asset`, or the findings format.
- Don't install packages; don't write outside this repo and temp dirs.
