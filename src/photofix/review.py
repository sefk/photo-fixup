"""Decisions store, review CLI helpers, and the local web review UI.

Decisions live in `DIR/decisions.json`, mapping finding id ->
`{"decision": "approved"|"rejected", "at": <ISO local time>}`. Nothing here
ever writes outside `DIR`, and the web server binds 127.0.0.1 only.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
import threading
import urllib.parse
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from photofix.findings import read_assets, read_findings
from photofix.model import Asset, Finding

DECISIONS = ("approved", "rejected", "clear")


# ---------------------------------------------------------------- decisions

def _decisions_path(out_dir) -> Path:
    return Path(out_dir) / "decisions.json"


def load_decisions(out_dir) -> dict:
    """decisions.json as a dict; {} when the file does not exist yet."""
    path = _decisions_path(out_dir)
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def _write_decisions(out_dir, decisions: dict) -> None:
    """Atomic write: temp file in DIR, then os.replace."""
    path = _decisions_path(out_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / (path.name + f".tmp{os.getpid()}")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(decisions, fh, ensure_ascii=False, indent=2, sort_keys=True)
        fh.write("\n")
    os.replace(tmp, path)


def record(out_dir, ids, decision: str) -> int:
    """Record `decision` for every id in `ids`.

    `decision` is "approved", "rejected" or "clear" (clear removes). Every id
    must exist in DIR/findings.jsonl, otherwise ValueError naming the unknown
    ids and nothing is written. Returns the number of ids whose stored value
    changed.
    """
    if decision not in DECISIONS:
        raise ValueError(f"decision must be one of {DECISIONS}, not {decision!r}")

    ids = list(dict.fromkeys(ids))  # de-duplicate, keep order
    known = {f.id for f in read_findings(Path(out_dir) / "findings.jsonl")}
    unknown = sorted(i for i in ids if i not in known)
    if unknown:
        raise ValueError("unknown finding id(s): " + ", ".join(unknown))

    decisions = load_decisions(out_dir)
    at = datetime.now().astimezone().isoformat(timespec="seconds")
    changed = 0
    for fid in ids:
        previous = decisions.get(fid, {}).get("decision")
        if decision == "clear":
            if previous is not None:
                decisions.pop(fid, None)
                changed += 1
        else:
            if previous != decision:
                changed += 1
            decisions[fid] = {"decision": decision, "at": at}
    _write_decisions(out_dir, decisions)
    return changed


def approved_ids(out_dir) -> set[str]:
    """The finding ids currently marked approved."""
    return {k for k, v in load_decisions(out_dir).items()
            if isinstance(v, dict) and v.get("decision") == "approved"}


def rejected_ids(out_dir) -> set[str]:
    """The finding ids currently marked rejected."""
    return {k for k, v in load_decisions(out_dir).items()
            if isinstance(v, dict) and v.get("decision") == "rejected"}


# ---------------------------------------------------------------- thumbnails

_PLACEHOLDER = """<svg xmlns="http://www.w3.org/2000/svg" width="320" height="320">
<rect width="320" height="320" fill="#222"/>
<text x="160" y="160" fill="#aaa" font-family="sans-serif" font-size="20"
 text-anchor="middle">no preview</text></svg>"""


def _magick_thumb(src: str, cache: Path) -> bool:
    try:
        cache.unlink(missing_ok=True)
    except OSError:
        pass
    try:
        subprocess.run(
            ["magick", f"{src}[0]", "-auto-orient",
             "-thumbnail", "320x320", "-strip", str(cache)],
            capture_output=True, timeout=120,
        )
        return cache.exists() and cache.stat().st_size > 0
    except (OSError, subprocess.SubprocessError):
        return False


def _qlmanage_thumb(src: str, cache: Path) -> bool:
    """qlmanage renders a png; convert it to jpeg into the cache."""
    try:
        cache.unlink(missing_ok=True)
    except OSError:
        pass
    with tempfile.TemporaryDirectory() as td:
        try:
            subprocess.run(
                ["qlmanage", "-t", "-s", "320", "-o", td, src],
                capture_output=True, timeout=120,
            )
        except (OSError, subprocess.SubprocessError):
            return False
        pngs = sorted(Path(td).glob("*.png"))
        if not pngs:
            return False
        try:
            subprocess.run(
                ["magick", str(pngs[0]), "-background", "white",
                 "-flatten", "-quality", "85", str(cache)],
                capture_output=True, timeout=120,
            )
            return cache.exists() and cache.stat().st_size > 0
        except (OSError, subprocess.SubprocessError):
            return False


def make_thumb(out_dir, asset: Asset) -> bytes:
    """JPEG thumbnail bytes for an asset, cached in DIR/thumbs/."""
    asset_id = hashlib.sha1(asset.asset_id.encode()).hexdigest() + ".jpg"
    cache_dir = Path(out_dir) / "thumbs"
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache = cache_dir / asset_id
    if cache.exists() and cache.stat().st_size > 0:
        return cache.read_bytes()

    src = asset.path
    ok = False
    if src and Path(src).exists():
        if asset.kind != "video":
            ok = _magick_thumb(src, cache)
        if not ok:
            ok = _qlmanage_thumb(src, cache)
    if ok:
        return cache.read_bytes()

    cache.unlink(missing_ok=True)
    return _PLACEHOLDER.encode("utf-8")


# ---------------------------------------------------------------- web server

class _Context:
    """Shared state for the handler; caches findings/assets by file mtime."""

    def __init__(self, out_dir):
        self.out_dir = Path(out_dir)
        self._findings: list[Finding] = []
        self._assets: list[Asset] = []
        self._fstamp: float | None = None
        self._astamp: float | None = None
        self._lock = threading.Lock()

    def _stamp(self, path: Path) -> float | None:
        try:
            return path.stat().st_mtime
        except OSError:
            return None

    @property
    def findings(self) -> list[Finding]:
        with self._lock:
            path = self.out_dir / "findings.jsonl"
            stamp = self._stamp(path)
            if stamp != self._fstamp:
                self._findings = read_findings(path) if path.exists() else []
                self._fstamp = stamp
            return self._findings

    @property
    def assets(self) -> list[Asset]:
        with self._lock:
            path = self.out_dir / "assets.jsonl"
            stamp = self._stamp(path)
            if stamp != self._astamp:
                self._assets = read_assets(path) if path.exists() else []
                self._astamp = stamp
            return self._assets

    def asset_by_id(self) -> dict[str, Asset]:
        return {a.asset_id: a for a in self.assets}

    def decisions(self) -> dict:
        return load_decisions(self.out_dir)

    def summary(self) -> dict:
        path = self.out_dir / "summary.json"
        if not path.exists():
            return {}
        try:
            with path.open(encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return {}


class _Handler(BaseHTTPRequestHandler):
    server_version = "photofix-review"
    ctx: _Context = None  # set on the subclass built in serve()

    # -- helpers --------------------------------------------------------
    def _send(self, status: int, body: bytes, content_type: str,
              extra_headers: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for name, value in (extra_headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, obj) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    def log_message(self, fmt, *args):  # silence the default stderr logging
        pass

    # -- GET ----------------------------------------------------------------
    def do_GET(self):
        parts = urllib.parse.urlsplit(self.path)
        path = parts.path
        query = urllib.parse.parse_qs(parts.query)
        if path in ("/", ""):
            self._send(200, PAGE.encode("utf-8"), "text/html; charset=utf-8")
        elif path == "/api/findings":
            self._api_findings()
        elif path == "/api/summary":
            self._json(200, self.ctx.summary())
        elif path == "/api/neighbors":
            self._api_neighbors(query)
        elif path == "/thumb":
            self._thumb(query)
        else:
            self._send(404, b"not found", "text/plain; charset=utf-8")

    def do_HEAD(self):
        self.do_GET()

    # -- POST ---------------------------------------------------------------
    def do_POST(self):
        parts = urllib.parse.urlsplit(self.path)
        if parts.path != "/api/decide":
            self._send(404, b"not found", "text/plain; charset=utf-8")
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            payload = json.loads(self.rfile.read(length) or b"{}")
            ids = payload.get("ids") or []
            decision = payload.get("decision")
            if not isinstance(ids, list) or not isinstance(decision, str):
                raise ValueError("need {\"ids\": [...], \"decision\": ...}")
            changed = record(self.ctx.out_dir, ids, decision)
        except ValueError as exc:
            self._json(400, {"error": str(exc)})
            return
        except (json.JSONDecodeError, OSError) as exc:
            self._json(400, {"error": f"bad request: {exc}"})
            return
        self._json(200, {"changed": changed})

    # -- api ----------------------------------------------------------------
    def _api_findings(self):
        decisions = self.ctx.decisions()
        assets = self.ctx.asset_by_id()
        out = []
        for f in self.ctx.findings:
            d = f.to_dict()
            entry = decisions.get(f.id)
            d["decision"] = entry.get("decision") if isinstance(entry, dict) else None
            asset = assets.get(f.asset_id)
            d["filename"] = asset.filename if asset else Path(f.path).name
            d["device"] = asset.device if asset else "unknown"
            out.append(d)
        self._json(200, out)

    def _api_neighbors(self, query):
        fid = (query.get("id") or [""])[0]
        finding = next((f for f in self.ctx.findings if f.id == fid), None)
        if finding is None:
            self._json(404, {"error": f"unknown finding id: {fid}"})
            return

        dated = [a for a in self.ctx.assets if a.date is not None]
        dated.sort(key=lambda a: a.date)
        index = next((i for i, a in enumerate(dated)
                      if a.asset_id == finding.asset_id), None)
        if index is None:
            self._json(200, {"finding": fid, "neighbors": [], "self": None})
            return

        window = dated[max(0, index - 5): index + 6]
        items = []
        for a in window:
            items.append({
                "asset_id": a.asset_id,
                "filename": a.filename,
                "device": a.device,
                "date": a.date.isoformat(),
                "lat": a.lat,
                "lon": a.lon,
                "thumb": "/thumb?asset=" + urllib.parse.quote(a.asset_id, safe=""),
                "own": a.asset_id == finding.asset_id,
            })
        self._json(200, {"finding": fid, "neighbors": items})

    def _thumb(self, query):
        asset_id = (query.get("asset") or [""])[0]
        asset = self.ctx.asset_by_id().get(asset_id)
        if asset is None:
            self._send(404, b"unknown asset", "text/plain; charset=utf-8")
            return
        data = make_thumb(self.ctx.out_dir, asset)
        if data.startswith(b"<svg"):
            self._send(200, data, "image/svg+xml")
        else:
            self._send(200, data, "image/jpeg")


def serve(out_dir, port: int = 8765, open_browser: bool = True,
          ready=None) -> ThreadingHTTPServer:
    """Serve the review UI on 127.0.0.1 only. Blocks until Ctrl-C.

    `ready`, if given, is called with the server object right after it binds,
    so a test on port 0 can read the real port and shut it down.
    """
    ctx = _Context(Path(out_dir))
    handler = type("ReviewHandler", (_Handler,), {"ctx": ctx})
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    url = f"http://127.0.0.1:{server.server_address[1]}/"

    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()

    print(f"photofix review: {url}  (Ctrl-C to stop)")
    if ready is not None:
        ready(server)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return server


# ---------------------------------------------------------------- the page

PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>photofix review</title>
<style>
:root { color-scheme: dark; }
* { box-sizing: border-box; }
body { margin: 0; font: 14px/1.4 system-ui, sans-serif; background: #16181d; color: #e6e6e6; }
header { padding: 10px 14px; background: #1e2129; border-bottom: 1px solid #333; }
header h1 { font-size: 16px; margin: 0 0 6px; }
#totals span { margin-right: 14px; }
#totals b { color: #7fd1ff; }
#filters, #bulk { display: flex; flex-wrap: wrap; gap: 8px; align-items: center;
  padding: 8px 14px; background: #1a1d24; border-bottom: 1px solid #2a2d35; }
#filters label { display: flex; gap: 4px; align-items: center; color: #aaa; }
input, select, button { font: inherit; color: inherit; background: #23262f;
  border: 1px solid #3a3f4b; border-radius: 4px; padding: 3px 6px; }
button { cursor: pointer; }
button:hover { background: #2e323d; }
button.approve { border-color: #2f7d32; color: #9ae6a0; }
button.reject { border-color: #7d2f2f; color: #e69a9a; }
button.selected { outline: 2px solid #7fd1ff; }
#list { padding: 10px 14px; display: flex; flex-direction: column; gap: 10px; }
.card { display: flex; gap: 12px; background: #1c1f26; border: 1px solid #2a2d35;
  border-left: 4px solid #444; border-radius: 6px; padding: 8px; }
.card.sel { outline: 2px solid #7fd1ff; }
.card.approved { border-left-color: #2f7d32; }
.card.rejected { border-left-color: #7d2f2f; }
.card img { width: 120px; height: 120px; object-fit: cover; background: #111;
  border-radius: 4px; flex: none; }
.card .body { flex: 1; min-width: 0; }
.row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-bottom: 4px; }
.name { font-weight: 600; word-break: break-all; }
.badge { border-radius: 10px; padding: 1px 8px; font-size: 12px; border: 1px solid #3a3f4b; }
.badge.approved { background: #1d3a20; color: #9ae6a0; }
.badge.rejected { background: #3a1d1d; color: #e69a9a; }
.chip { background: #262a34; border-radius: 10px; padding: 1px 8px; font-size: 12px;
  color: #9ab; cursor: pointer; border: 1px solid #3a3f4b; }
.vals { display: flex; gap: 16px; flex-wrap: wrap; font-family: ui-monospace, monospace;
  font-size: 12px; color: #bbb; }
.vals .changed { color: #ffd479; }
.evidence { color: #9ab; font-size: 12px; }
.strip { display: flex; gap: 6px; overflow-x: auto; padding: 6px 0; }
.strip figure { margin: 0; flex: none; width: 110px; font-size: 11px; color: #9ab; }
.strip img { width: 110px; height: 110px; object-fit: cover; background: #111; border-radius: 4px; }
.strip figure.own { outline: 2px solid #7fd1ff; }
.muted { color: #888; }
</style>
</head>
<body>
<header>
  <h1>photofix review</h1>
  <div id="totals" class="muted">loading&hellip;</div>
</header>
<div id="filters">
  <label>issue <select id="f-issue"><option value="">all</option></select></label>
  <label>category
    <select id="f-category">
      <option value="">all</option><option value="date">date</option>
      <option value="location">location</option>
    </select></label>
  <label>min confidence <input id="f-conf" type="number" min="0" max="1" step="0.05" value="0"></label>
  <label>group <input id="f-group" type="search" placeholder="contains"></label>
  <label>decision
    <select id="f-decision">
      <option value="all">all</option><option value="undecided">undecided</option>
      <option value="approved">approved</option><option value="rejected">rejected</option>
    </select></label>
  <label>search <input id="f-text" type="search" placeholder="filename or evidence"></label>
  <span class="muted" id="count"></span>
</div>
<div id="bulk">
  <button id="b-approve" class="approve">Approve 0 shown</button>
  <button id="b-reject" class="reject">Reject 0 shown</button>
  <button id="b-clear">Clear 0 shown</button>
  <span class="muted">bulk acts on every finding matching the current filters</span>
</div>
<div id="list"></div>
<div id="more" style="padding: 0 14px 20px;"><button id="b-more" hidden>show more</button></div>
<script>
"use strict";
const PAGE_SIZE = 200;
let all = [];
let summary = {};
let shown = PAGE_SIZE;
let selected = -1;

const $ = (id) => document.getElementById(id);
const el = (tag, cls, text) => {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined && text !== null) n.textContent = String(text);
  return n;
};

function filters() {
  return {
    issue: $("f-issue").value,
    category: $("f-category").value,
    conf: parseFloat($("f-conf").value) || 0,
    group: $("f-group").value.trim().toLowerCase(),
    decision: $("f-decision").value,
    text: $("f-text").value.trim().toLowerCase(),
  };
}

function describe(f) {
  const p = [];
  if (f.issue) p.push("issue=" + f.issue);
  if (f.category) p.push("category=" + f.category);
  if (f.conf > 0) p.push("min confidence=" + f.conf);
  if (f.group) p.push('group contains "' + f.group + '"');
  if (f.decision !== "all") p.push("decision=" + f.decision);
  if (f.text) p.push('text "' + f.text + '"');
  return p.length ? p.join(", ") : "no filters";
}

function matches(f, ft) {
  if (ft.issue && f.issue !== ft.issue) return false;
  if (ft.category && f.category !== ft.category) return false;
  if ((f.confidence || 0) < ft.conf) return false;
  if (ft.group && !String(f.group || "").toLowerCase().includes(ft.group)) return false;
  if (ft.decision !== "all" && (f.decision || "undecided") !== ft.decision) return false;
  if (ft.text) {
    const hay = ((f.filename || "") + " " + (f.evidence || "")).toLowerCase();
    if (!hay.includes(ft.text)) return false;
  }
  return true;
}

function filtered() {
  const ft = filters();
  return all.filter((f) => matches(f, ft));
}

function decide(ids, decision) {
  return fetch("/api/decide", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ids: ids, decision: decision }),
  }).then((r) => r.json().then((j) => ({ ok: r.ok, body: j })))
    .then(({ ok, body }) => {
      if (!ok) { alert(body.error || "error"); return; }
      applyLocal(ids, decision);
      render();
    });
}

function applyLocal(ids, decision) {
  const set = new Set(ids);
  all.forEach((f) => { if (set.has(f.id)) f.decision = decision === "clear" ? null : decision; });
}

function valueRow(label, cur, prop) {
  const wrap = el("div");
  wrap.appendChild(el("span", "muted", label + ": "));
  const changed = prop !== undefined && prop !== null && String(prop) !== String(cur);
  wrap.appendChild(el("span", changed ? "changed" : "", changed ? cur + " -> " + prop : String(cur)));
  return wrap;
}

function card(f, index) {
  const c = el("div", "card" + (f.decision ? " " + f.decision : "") + (index === selected ? " sel" : ""));
  c.dataset.index = String(index);

  const img = el("img");
  img.loading = "lazy";
  img.alt = f.filename || f.asset_id;
  img.src = "/thumb?asset=" + encodeURIComponent(f.asset_id);
  c.appendChild(img);

  const body = el("div", "body");
  const head = el("div", "row");
  head.appendChild(el("span", "name", f.filename || f.asset_id));
  head.appendChild(el("span", "muted", f.device || "unknown"));
  head.appendChild(el("span", "chip", f.issue));
  head.addEventListener("click", () => { $("f-issue").value = f.issue || ""; render(); });
  head.appendChild(el("span", "muted", "confidence " + (f.confidence === undefined ? "?" : f.confidence)));
  if (f.group) {
    const g = el("span", "chip", "group: " + f.group);
    g.addEventListener("click", () => { $("f-group").value = f.group; render(); });
    head.appendChild(g);
  }
  if (f.decision) head.appendChild(el("span", "badge " + f.decision, f.decision));
  body.appendChild(head);

  const vals = el("div", "vals");
  const cur = f.current || {}, prop = f.proposed || {};
  vals.appendChild(valueRow("date", cur.date, prop.date));
  const cl = cur.lat, clon = cur.lon;
  const pl = prop.lat, plon = prop.lon;
  const curLL = (cl === null || cl === undefined) ? "-" : cl + ", " + clon;
  const propLL = (pl === null || pl === undefined) ? null : pl + ", " + plon;
  vals.appendChild(valueRow("lat/lon", curLL, propLL));
  body.appendChild(vals);

  if (f.evidence) body.appendChild(el("div", "evidence", f.evidence));

  const actions = el("div", "row");
  const ap = el("button", "approve", "Approve");
  ap.addEventListener("click", () => decide([f.id], "approved"));
  const rj = el("button", "reject", "Reject");
  rj.addEventListener("click", () => decide([f.id], "rejected"));
  const nb = el("button", "", "neighbours");
  nb.addEventListener("click", () => showNeighbors(f.id, body));
  actions.appendChild(ap); actions.appendChild(rj); actions.appendChild(nb);
  body.appendChild(actions);

  c.appendChild(body);
  return c;
}

function showNeighbors(fid, body) {
  const old = body.querySelector(".strip");
  if (old) { old.remove(); return; }
  fetch("/api/neighbors?id=" + encodeURIComponent(fid)).then((r) => r.json())
    .then((data) => {
      const strip = el("div", "strip");
      (data.neighbors || []).forEach((n) => {
        const fig = el("figure", n.own ? "own" : "");
        const img = el("img");
        img.loading = "lazy";
        img.alt = n.filename;
        img.src = n.thumb;
        fig.appendChild(img);
        fig.appendChild(el("figcaption", "", (n.date || "").replace("T", " ")));
        fig.appendChild(el("figcaption", "", n.device || ""));
        fig.appendChild(el("figcaption", "",
          (n.lat === null || n.lat === undefined) ? "-" : n.lat + ", " + n.lon));
        strip.appendChild(fig);
      });
      body.appendChild(strip);
    });
}

function updateTotals() {
  const t = $("totals");
  t.textContent = "";
  const items = [
    ["assets scanned", summary.assets_scanned],
    ["findings", summary.findings_total !== undefined ? summary.findings_total : all.length],
    ["approved", all.filter((f) => f.decision === "approved").length],
    ["rejected", all.filter((f) => f.decision === "rejected").length],
    ["undecided", all.filter((f) => !f.decision).length],
  ];
  items.forEach(([label, value]) => {
    const span = el("span", null);
    span.appendChild(el("b", null, value === undefined ? "?" : value));
    span.appendChild(document.createTextNode(" " + label));
    t.appendChild(span);
  });
}

function render() {
  updateTotals();
  const rows = filtered();
  const list = $("list");
  list.textContent = "";
  rows.slice(0, shown).forEach((f, i) => list.appendChild(card(f, i)));
  $("count").textContent = rows.length + " of " + all.length + " findings";
  $("b-approve").textContent = "Approve " + rows.length + " shown";
  $("b-reject").textContent = "Reject " + rows.length + " shown";
  $("b-clear").textContent = "Clear " + rows.length + " shown";
  $("b-more").hidden = rows.length <= shown;
  if (selected >= rows.length) selected = rows.length - 1;
}

function fillIssues() {
  const counts = {};
  all.forEach((f) => { counts[f.issue] = (counts[f.issue] || 0) + 1; });
  const sel = $("f-issue");
  Object.keys(counts).sort().forEach((issue) => {
    const o = el("option", null, issue + " (" + counts[issue] + ")");
    o.value = issue;
    sel.appendChild(o);
  });
}

function move(delta) {
  const rows = filtered();
  if (!rows.length) return;
  selected = Math.max(0, Math.min(rows.length - 1, selected + delta));
  const node = $("list").querySelector('[data-index="' + selected + '"]');
  if (node) node.scrollIntoView({ block: "center" });
  $("list").querySelectorAll(".card.sel").forEach((n) => n.classList.remove("sel"));
  if (node) node.classList.add("sel");
}

function actSelected(fn) {
  const rows = filtered();
  if (selected < 0 || selected >= rows.length) return;
  fn([rows[selected].id]);
}

function bulk(decision) {
  const rows = filtered();
  const label = decision === "approved" ? "approve" : decision === "rejected" ? "reject" : "clear";
  if (!rows.length) return;
  if (!confirm(label + " " + rows.length + " findings (" + describe(filters()) + ")?")) return;
  decide(rows.map((f) => f.id), decision);
}

["f-issue", "f-category", "f-decision", "f-conf", "f-group", "f-text"].forEach((id) => {
  $(id).addEventListener("input", () => { shown = PAGE_SIZE; selected = -1; render(); });
  $(id).addEventListener("change", () => { shown = PAGE_SIZE; selected = -1; render(); });
});
$("b-approve").addEventListener("click", () => bulk("approved"));
$("b-reject").addEventListener("click", () => bulk("rejected"));
$("b-clear").addEventListener("click", () => bulk("clear"));
$("b-more").addEventListener("click", () => { shown += PAGE_SIZE; render(); });

document.addEventListener("keydown", (e) => {
  if (e.target.tagName === "INPUT" || e.target.tagName === "SELECT" || e.metaKey || e.ctrlKey) return;
  const k = e.key.toLowerCase();
  if (k === "j") { e.preventDefault(); move(1); }
  else if (k === "k") { e.preventDefault(); move(-1); }
  else if (k === "a") { e.preventDefault(); actSelected((ids) => decide(ids, "approved")); }
  else if (k === "r") { e.preventDefault(); actSelected((ids) => decide(ids, "rejected")); }
  else if (k === "n") {
    e.preventDefault();
    const rows = filtered();
    if (selected >= 0 && selected < rows.length) {
      const node = $("list").querySelector('[data-index="' + selected + '"]');
      if (node) showNeighbors(rows[selected].id, node.querySelector(".body"));
    }
  }
});

fetch("/api/findings").then((r) => r.json()).then((data) => {
  all = data; fillIssues(); render();
}).catch((e) => { $("totals").textContent = "could not load findings: " + e; });
fetch("/api/summary").then((r) => r.json()).then((s) => { summary = s; updateTotals(); });
</script>
</body>
</html>
"""