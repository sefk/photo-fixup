"""Local web review UI: http://127.0.0.1:PORT, bound to loopback only.

Serves the findings in an out dir, thumbnails made on demand from the
originals (cached in OUT/thumbs/), and records decisions into
OUT/decisions.json with via="web". Read-only apart from those two places; no
external resources are loaded by the page.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from urllib.parse import parse_qs, urlparse

from . import decisions as decisions_mod

HOST = "127.0.0.1"
THUMB_EDGE = 320
NEIGHBOURS = 6

_thumb_lock = threading.Lock()


def thumb_path(out_dir: str, asset_id: str) -> str:
    digest = hashlib.sha1(str(asset_id).encode("utf-8")).hexdigest()
    return os.path.join(out_dir, "thumbs", f"{digest}.jpg")


def _run(argv: list[str]) -> bool:
    try:
        result = subprocess.run(
            argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def make_placeholder(path: str) -> bool:
    """A small grey JPEG so the page always has something to show."""

    os.makedirs(os.path.dirname(path), exist_ok=True)
    if _run(["magick", "-size", "320x240", "xc:#ccc", path]) and os.path.isfile(path):
        return True
    return False


def make_thumb(source: str, path: str, kind: str | None = None) -> bool:
    """Cache a max 320px JPEG for an asset's original; False when impossible."""

    if os.path.isfile(path) and os.path.getsize(path) > 0:
        return True
    os.makedirs(os.path.dirname(path), exist_ok=True)
    media = kind or ("video" if _looks_like_video(source) else "image")
    made = _make_image(source, path) if media == "image" else _make_frame(source, path)
    if made and os.path.isfile(path):
        return True
    return make_placeholder(path)


def _looks_like_video(path: str) -> bool:
    return os.path.splitext(str(path))[1].lower() in {
        ".mov", ".mp4", ".m4v", ".avi", ".mts", ".m2ts", ".3gp"
    }


def _make_image(source: str, path: str) -> bool:
    # magick reads "<path>[0]" itself; the brackets stay out of any shell.
    return _run(
        ["magick", f"{source}[0]", "-auto-orient",
         "-thumbnail", f"{THUMB_EDGE}x{THUMB_EDGE}", path]
    )


def _make_frame(source: str, path: str) -> bool:
    for offset in ("1", "0"):
        if _run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
             "-ss", offset, "-i", source, "-frames:v", "1",
             "-vf", f"scale={THUMB_EDGE}:-1", path]
        ) and os.path.isfile(path):
            return True
    return False


class Store:
    """The out dir's findings, assets and summary, re-read on demand."""

    def __init__(self, out_dir: str) -> None:
        self.out = out_dir

    # -- files ---------------------------------------------------------
    def _json_lines(self, name: str) -> list[dict]:
        path = os.path.join(self.out, name)
        rows: list[dict] = []
        try:
            with open(path, encoding="utf-8") as handle:
                for line in handle:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        row = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(row, dict):
                        rows.append(row)
        except OSError:
            return []
        return rows

    def findings(self) -> list[dict]:
        return self._json_lines("findings.jsonl")

    def assets(self) -> list[dict]:
        return self._json_lines("assets.jsonl")

    def summary(self) -> dict:
        try:
            with open(os.path.join(self.out, "summary.json"), encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def decisions(self) -> dict:
        return decisions_mod.load_decisions(self.out)

    # -- derived views -------------------------------------------------
    def findings_with_decisions(self) -> list[dict]:
        dec = self.decisions()
        rows = []
        for finding in self.findings():
            entry = dec.get(str(finding.get("id"))) or {}
            value = entry.get("decision")
            row = dict(finding)
            row["decision"] = value if value in ("approved", "rejected") else None
            row["decided_at"] = entry.get("at")
            row["via"] = entry.get("via")
            rows.append(row)
        return rows

    def asset_index(self) -> dict[str, dict]:
        return {str(a["asset_id"]): a for a in self.assets() if a.get("asset_id")}

    def finding_ids_by_asset(self) -> dict[str, list[str]]:
        index: dict[str, list[str]] = {}
        for finding in self.findings():
            asset = str(finding.get("asset_id") or "")
            if asset:
                index.setdefault(asset, []).append(str(finding.get("id")))
        return index

    def neighbors(self, finding_id: str, n: int = NEIGHBOURS) -> dict:
        """Up to n assets before and after the finding's asset, ordered by date."""

        assets = self.assets()
        order = sorted(assets, key=lambda a: (_sort_date(a), str(a.get("asset_id") or "")))
        ids = [str(a.get("asset_id") or "") for a in order]
        target = next(
            (f for f in self.findings() if str(f.get("id")) == str(finding_id)), None
        )
        asset_id = str((target or {}).get("asset_id") or "")
        try:
            pos = ids.index(asset_id)
        except ValueError:
            return {"error": "unknown finding or asset", "center": None,
                    "before": [], "after": []}

        n = max(0, min(int(n), 50))
        before = [a for a in order[max(0, pos - n):pos]]
        after = [a for a in order[pos + 1:pos + 1 + n]]
        finding_ids = self.finding_ids_by_asset()

        def row(asset: dict) -> dict:
            ident = str(asset.get("asset_id") or "")
            return {
                "asset_id": ident,
                "filename": asset.get("filename"),
                "date": asset.get("date"),
                "lat": asset.get("lat"),
                "lon": asset.get("lon"),
                "model": asset.get("model"),
                "finding_ids": finding_ids.get(ident, []),
            }

        return {
            "center": row(order[pos]),
            "before": [row(a) for a in before],
            "after": [row(a) for a in after],
        }


def _sort_date(asset: dict):
    """Sortable key for an asset's date; unknown dates sort last."""

    value = str(asset.get("date") or "")
    return (1, "") if not value else (0, value)


def page_html() -> str:
    return (resources.files("photofix") / "review_page.html").read_text(encoding="utf-8")


class ReviewHandler(BaseHTTPRequestHandler):
    server_version = "photofix-review/0.1"
    store: Store  # set per-server by serve()

    def log_message(self, *args) -> None:  # keep pytest output clean
        pass

    # -- plumbing ------------------------------------------------------
    def _send(self, status: int, body: bytes, content_type: str) -> None:
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, payload: object, status: int = 200) -> None:
        body = json.dumps(payload).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    def _error(self, message: str, status: int = 400) -> None:
        self._json({"error": message}, status=status)

    # -- routes --------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802 (http.server API)
        parsed = urlparse(self.path)
        route = parsed.path
        query = parse_qs(parsed.query)
        if route == "/":
            self._send(200, page_html().encode("utf-8"), "text/html; charset=utf-8")
        elif route == "/api/findings":
            self._json({"findings": self.store.findings_with_decisions(),
                        "summary": self.store.summary()})
        elif route == "/api/neighbors":
            ident = (query.get("id") or [""])[0]
            if not ident:
                self._error("id is required")
                return
            try:
                count = int((query.get("n") or [str(NEIGHBOURS)])[0])
            except ValueError:
                count = NEIGHBOURS
            payload = self.store.neighbors(ident, n=count)
            self._json(payload, status=404 if "error" in payload else 200)
        elif route == "/thumb":
            self._thumb((query.get("asset") or [""])[0])
        else:
            self._error("not found", status=404)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path != "/api/decide":
            self._error("not found", status=404)
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        raw = self.rfile.read(length) if length > 0 else b""
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            self._error("invalid JSON body")
            return
        if not isinstance(payload, dict):
            self._error("expected a JSON object")
            return
        ids = payload.get("ids")
        decision = str(payload.get("decision") or "")
        if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
            self._error("ids must be a list of finding ids")
            return
        try:
            if decision == "clear":
                count = decisions_mod.clear(self.store.out, ids)
            elif decision in ("approved", "rejected"):
                count = decisions_mod.record(self.store.out, ids, decision, via="web")
            else:
                self._error("decision must be approved, rejected or clear")
                return
        except ValueError as exc:
            self._error(str(exc), status=400)
            return
        self._json({"ok": True, "count": count})

    # -- thumbnails ----------------------------------------------------
    def _thumb(self, asset_id: str) -> None:
        if not asset_id:
            self._error("asset is required")
            return
        asset = self.store.asset_index().get(asset_id)
        if asset is None:
            self._error("unknown asset", status=404)
            return
        path = thumb_path(self.store.out, asset_id)
        source = str(asset.get("path") or "")
        if not (os.path.isfile(path) and os.path.getsize(path) > 0):
            with _thumb_lock:  # one magick per asset, even with parallel <img> tags
                if not (os.path.isfile(path) and os.path.getsize(path) > 0):
                    if not source or not os.path.isfile(source):
                        make_placeholder(path)
                    elif not make_thumb(source, path, asset.get("kind")):
                        self._error("no thumbnail available", status=404)
                        return
        try:
            with open(path, "rb") as handle:
                body = handle.read()
        except OSError:
            self._error("no thumbnail available", status=500)
            return
        self._send(200, body, "image/jpeg")


def make_server(out_dir: str, port: int = 8765, host: str = HOST) -> ThreadingHTTPServer:
    """A review server for out_dir; port 0 picks a free one."""

    store = Store(out_dir)

    class Handler(ReviewHandler):
        pass

    Handler.store = store
    return ThreadingHTTPServer((host, port), Handler)


def url_for(httpd) -> str:
    """The loopback URL a server is actually listening on (any port)."""

    host, port = httpd.server_address[0], httpd.server_address[1]
    return f"http://{host}:{port}/"


def serve(
    out_dir: str, port: int = 8765, host: str = HOST, show_url: bool = True
) -> int:
    """Serve the review page until Ctrl-C. Returns a process exit code."""

    httpd = make_server(out_dir, port=port, host=host)
    if show_url:
        print(f"review at {url_for(httpd)}", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        httpd.server_close()
    return 0
