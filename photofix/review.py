"""The `review` step: record decisions on findings.

Two modes:
- non-interactive: `--approve ID` / `--reject ID` record and exit;
- interactive: a local web UI (stdlib http.server, 127.0.0.1 only).

Decisions are written only through `photofix.decisions`. Bulk actions are
explicit requests from the UI (a filter plus a decision); nothing is ever
approved automatically.
"""
from __future__ import annotations

import json
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from . import decisions
from .thumbs import PLACEHOLDER_SVG, thumbnail

STATIC_DIR = Path(__file__).parent / "review_static"
STATIC_TYPES = {"index.html": "text/html; charset=utf-8",
                "app.js": "text/javascript; charset=utf-8",
                "style.css": "text/css; charset=utf-8"}
PAGE_SIZE = 50
NEIGHBOURS = 5
STATES = ("undecided", "approved", "rejected")


# ---------------------------------------------------------------- loading

def load_findings(out_dir) -> list[dict]:
    p = Path(out_dir) / "findings.jsonl"
    out = []
    with open(p, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def load_assets(out_dir) -> list[dict]:
    """assets.jsonl is optional; returns [] when absent."""
    p = Path(out_dir) / "assets.jsonl"
    if not p.exists():
        return []
    out = []
    with open(p, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
    return out


# -------------------------------------------------------------- filtering

def bulk_select(findings: list[dict], issue: str | None = None,
                min_conf: float | None = None, max_conf: float | None = None,
                group: str | None = None) -> list[str]:
    """Ids of findings matching every given criterion (inclusive bounds)."""
    ids = []
    for f in findings:
        if issue is not None and f["issue"] != issue:
            continue
        if min_conf is not None and f["confidence"] < min_conf:
            continue
        if max_conf is not None and f["confidence"] > max_conf:
            continue
        if group is not None and f.get("group") != group:
            continue
        ids.append(f["id"])
    return ids


def _num(v):
    if v in (None, ""):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _state(f: dict, decided: dict) -> str:
    d = decided.get(f["id"])
    return d["decision"] if d else "undecided"


def _haystack(f: dict) -> str:
    return " ".join(str(x) for x in (f.get("path"), f.get("asset_id"),
                                     f.get("evidence"), f.get("id"))).lower()


def filter_findings(findings: list[dict], decided: dict, flt: dict,
                    skip: tuple = ()) -> list[dict]:
    """Apply the UI filter dict. `skip` names filter keys to ignore (used to
    compute per-issue counts that ignore the issue filter itself)."""
    def on(k):
        return k not in skip and flt.get(k) not in (None, "")
    q = str(flt["q"]).lower() if on("q") else None
    min_c = _num(flt.get("min_conf")) if on("min_conf") else None
    max_c = _num(flt.get("max_conf")) if on("max_conf") else None
    state = flt["state"] if on("state") and flt["state"] != "all" else None
    out = []
    for f in findings:
        if on("issue") and f["issue"] != flt["issue"]:
            continue
        if on("category") and f["category"] != flt["category"]:
            continue
        if min_c is not None and f["confidence"] < min_c:
            continue
        if max_c is not None and f["confidence"] > max_c:
            continue
        if on("group") and f.get("group") != flt["group"]:
            continue
        if state is not None and _state(f, decided) != state:
            continue
        if q is not None and q not in _haystack(f):
            continue
        out.append(f)
    return out


FILTER_KEYS = ("issue", "category", "min_conf", "max_conf", "state", "group", "q")


def _flt_from_query(qs: dict) -> dict:
    return {k: qs[k][0] for k in FILTER_KEYS if k in qs and qs[k][0] != ""}


def _flt_from_json(d: dict) -> dict:
    return {k: d[k] for k in FILTER_KEYS if d.get(k) not in (None, "")}


# -------------------------------------------------------------- app state

class ReviewApp:
    """Holds findings/assets in memory; decisions always go to disk."""

    def __init__(self, out_dir):
        self.out_dir = Path(out_dir)
        self.findings = load_findings(out_dir)
        self.by_id = {f["id"]: f for f in self.findings}
        self.assets = load_assets(out_dir)
        self.assets_by_id = {a["asset_id"]: a for a in self.assets}
        self._sorted_assets = sorted(
            self.assets, key=lambda a: (a.get("date") or "9999")[:19])
        self._asset_pos = {a["asset_id"]: i
                           for i, a in enumerate(self._sorted_assets)}
        self.lock = threading.Lock()

    def decorate(self, f: dict, decided: dict) -> dict:
        g = dict(f)
        g["state"] = _state(f, decided)
        return g

    def list_findings(self, flt: dict, page: int, per_page: int = PAGE_SIZE):
        decided = decisions.load(self.out_dir)
        matched = filter_findings(self.findings, decided, flt)
        matched.sort(key=lambda f: (-f["confidence"], f["id"]))
        total = len(matched)
        pages = max(1, -(-total // per_page))
        page = min(max(1, page), pages)
        items = [self.decorate(f, decided)
                 for f in matched[(page - 1) * per_page: page * per_page]]
        counts: dict[str, int] = {}
        for f in filter_findings(self.findings, decided, flt, skip=("issue",)):
            counts[f["issue"]] = counts.get(f["issue"], 0) + 1
        states = {s: 0 for s in STATES}
        for f in filter_findings(self.findings, decided, flt, skip=("state",)):
            states[_state(f, decided)] += 1
        categories = sorted({f["category"] for f in self.findings})
        return {"total": total, "page": page, "pages": pages,
                "per_page": per_page, "items": items, "counts": counts,
                "states": states, "categories": categories,
                "all_total": len(self.findings)}

    def neighbours(self, f: dict) -> dict:
        pos = self._asset_pos.get(f["asset_id"])
        if pos is not None and self.assets:
            lo = max(0, pos - NEIGHBOURS)
            items = self._sorted_assets[lo: pos + NEIGHBOURS + 1]
            return {"source": "assets", "items": [
                {"asset_id": a["asset_id"], "filename": a.get("filename"),
                 "date": a.get("date"), "lat": a.get("lat"),
                 "lon": a.get("lon"), "camera": a.get("camera"),
                 "current": a["asset_id"] == f["asset_id"]} for a in items]}
        if f.get("group"):
            peers = [g for g in self.findings if g.get("group") == f["group"]]
            peers.sort(key=lambda g: ((g["current"] or {}).get("date") or "",
                                      g["id"]))
            i = next((k for k, g in enumerate(peers) if g["id"] == f["id"]), 0)
            lo = max(0, i - NEIGHBOURS)
            return {"source": "group", "items": [
                {"asset_id": g["asset_id"], "finding_id": g["id"],
                 "filename": Path(g["path"]).name,
                 "date": (g["current"] or {}).get("date"),
                 "lat": (g["current"] or {}).get("lat"),
                 "lon": (g["current"] or {}).get("lon"),
                 "camera": None, "current": g["id"] == f["id"]}
                for g in peers[lo: i + NEIGHBOURS + 1]]}
        return {"source": "none", "items": []}

    def detail(self, fid: str) -> dict | None:
        f = self.by_id.get(fid)
        if f is None:
            return None
        decided = decisions.load(self.out_dir)
        d = self.decorate(f, decided)
        d["decided_at"] = (decided.get(fid) or {}).get("at")
        d["neighbours"] = self.neighbours(f)
        d["group_size"] = (sum(1 for g in self.findings
                               if g.get("group") == f["group"])
                           if f.get("group") else 0)
        return d

    def decide(self, ids: list[str], decision: str) -> dict:
        unknown = [i for i in ids if i not in self.by_id]
        if unknown:
            raise KeyError(unknown[0])
        with self.lock:
            decisions.record(self.out_dir, ids, decision)
        return {"ok": True, "count": len(ids), "decision": decision}

    def thumb_source(self, key: str) -> str | None:
        f = self.by_id.get(key)
        if f:
            return f["path"]
        a = self.assets_by_id.get(key)
        return a["path"] if a else None


# ------------------------------------------------------------- http layer

def _handler_class(app: ReviewApp, allowed_hosts: set[str]):
    class Handler(BaseHTTPRequestHandler):
        server_version = "photofix-review"

        def log_message(self, fmt, *args):  # quiet
            pass

        # -- helpers
        def _send(self, code, body: bytes, ctype: str, extra=None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code=200):
            self._send(code, json.dumps(obj).encode(), "application/json")

        def _host_ok(self) -> bool:
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
            return host in allowed_hosts

        # -- routes
        def do_GET(self):
            if not self._host_ok():
                return self._json({"error": "bad host"}, 403)
            u = urlparse(self.path)
            path, qs = u.path, parse_qs(u.query)
            try:
                if path == "/":
                    return self._static("index.html")
                if path.startswith("/static/"):
                    return self._static(path[len("/static/"):])
                if path == "/api/findings":
                    try:
                        page = int(qs.get("page", ["1"])[0])
                    except ValueError:
                        page = 1
                    return self._json(
                        app.list_findings(_flt_from_query(qs), page))
                if path.startswith("/api/finding/"):
                    d = app.detail(unquote(path[len("/api/finding/"):]))
                    if d is None:
                        return self._json({"error": "unknown id"}, 404)
                    return self._json(d)
                if path.startswith("/thumb/"):
                    return self._thumb(unquote(path[len("/thumb/"):]))
            except Exception as e:  # keep the server alive
                return self._json({"error": str(e)}, 500)
            self._json({"error": "not found"}, 404)

        def _static(self, name):
            if name not in STATIC_TYPES:
                return self._json({"error": "not found"}, 404)
            body = (STATIC_DIR / name).read_bytes()
            self._send(200, body, STATIC_TYPES[name])

        def _thumb(self, key):
            src = app.thumb_source(key)
            th = thumbnail(src, app.out_dir) if src else None
            if th is None:
                return self._send(200, PLACEHOLDER_SVG, "image/svg+xml")
            self._send(200, th.read_bytes(), "image/jpeg",
                       {"Cache-Control": "max-age=3600"})

        def do_POST(self):
            if not self._host_ok():
                return self._json({"error": "bad host"}, 403)
            if urlparse(self.path).path != "/api/decide":
                return self._json({"error": "not found"}, 404)
            # JSON content type forces a CORS preflight from other origins.
            if not (self.headers.get("Content-Type") or "").startswith(
                    "application/json"):
                return self._json({"error": "json required"}, 415)
            try:
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                decision = body.get("decision")
                if decision not in decisions.VALID:
                    return self._json({"error": "bad decision"}, 400)
                if "ids" in body:
                    ids = body["ids"]
                    if (not isinstance(ids, list)
                            or not all(isinstance(i, str) for i in ids)):
                        return self._json({"error": "bad ids"}, 400)
                elif isinstance(body.get("filter"), dict):
                    # Deliberate bulk action from the UI: every finding that
                    # matches the filter the user is looking at.
                    flt = _flt_from_json(body["filter"])
                    decided = decisions.load(app.out_dir)
                    ids = [f["id"] for f in
                           filter_findings(app.findings, decided, flt)]
                    exp = body.get("expect_count")
                    if exp is not None and exp != len(ids):
                        return self._json(
                            {"error": "count changed", "count": len(ids)}, 409)
                else:
                    return self._json({"error": "ids or filter required"}, 400)
                if not ids:
                    return self._json({"ok": True, "count": 0,
                                       "decision": decision})
                return self._json(app.decide(ids, decision))
            except KeyError as e:
                return self._json({"error": f"unknown id {e.args[0]}"}, 404)
            except ValueError:
                return self._json({"error": "bad json"}, 400)
            except Exception as e:
                return self._json({"error": str(e)}, 500)

    return Handler


def make_server(out_dir, port: int = 8765) -> ThreadingHTTPServer:
    """Build (not start) the review server, bound to 127.0.0.1 only."""
    app = ReviewApp(out_dir)
    srv = ThreadingHTTPServer(("127.0.0.1", port),
                              _handler_class(app, {"127.0.0.1", "localhost"}))
    srv.daemon_threads = True
    srv.app = app
    return srv


# ------------------------------------------------------------------ entry

def run_review(out_dir, approve: list[str], reject: list[str], port: int = 8765,
               open_browser: bool = True) -> int:
    out = Path(out_dir)
    if not (out / "findings.jsonl").exists():
        print(f"review: no findings.jsonl in {out}", file=sys.stderr)
        return 2
    approve, reject = list(approve or []), list(reject or [])
    if approve or reject:
        known = {f["id"] for f in load_findings(out)}
        unknown = [i for i in approve + reject if i not in known]
        if unknown:
            print("review: unknown finding id(s): " + ", ".join(unknown),
                  file=sys.stderr)
            return 2
        both = sorted(set(approve) & set(reject))
        if both:
            print("review: id both approved and rejected: " + ", ".join(both),
                  file=sys.stderr)
            return 2
        if approve:
            decisions.record(out, approve, "approved")
        if reject:
            decisions.record(out, reject, "rejected")
        print(f"review: approved {len(approve)}, rejected {len(reject)}")
        return 0

    try:
        srv = make_server(out, port)
    except OSError as e:
        print(f"review: cannot listen on 127.0.0.1:{port}: {e}", file=sys.stderr)
        return 1
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    print(f"review: serving {len(srv.app.findings)} findings at {url} "
          "(Ctrl-C to stop)")
    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nreview: stopped")
    finally:
        srv.server_close()
    return 0
