import json
import shutil
import subprocess
import threading
import urllib.error
import urllib.request

import pytest

from photofix import decisions
from photofix.review import bulk_select, make_server, run_review
from photofix.thumbs import thumbnail, thumb_path


def _f(i, issue, conf, group=None, cat=None, proposed="same", path=None):
    cat = cat or ("location" if issue.startswith("location") else "date")
    return {
        "id": f"f-{i:03d}", "asset_id": f"a{i}.jpg",
        "path": path or f"/nowhere/a{i}.jpg", "category": cat, "issue": issue,
        "current": {"date": f"2020-01-0{i % 9 + 1}T10:00:00", "lat": None, "lon": None},
        "proposed": {"date": "2020-02-01T10:00:00"} if proposed == "same" else proposed,
        "confidence": conf, "evidence": f"evidence number {i}", "group": group,
    }


FINDINGS = [
    _f(1, "date_shifted", 0.95, group="g1"),
    _f(2, "date_shifted", 0.80, group="g1"),
    _f(3, "date_missing", 0.60, proposed=None),
    _f(4, "location_missing", 0.90, group="g2", proposed={"lat": 1.0, "lon": 2.0}),
    _f(5, "date_implausible", 0.99),
]


@pytest.fixture
def out(tmp_path):
    (tmp_path / "findings.jsonl").write_text(
        "\n".join(json.dumps(f) for f in FINDINGS) + "\n")
    return tmp_path


# ------------------------------------------------------------ bulk_select

def test_bulk_select_filters():
    assert bulk_select(FINDINGS) == [f["id"] for f in FINDINGS]
    assert bulk_select(FINDINGS, issue="date_shifted") == ["f-001", "f-002"]
    assert bulk_select(FINDINGS, min_conf=0.9) == ["f-001", "f-004", "f-005"]
    assert bulk_select(FINDINGS, max_conf=0.8) == ["f-002", "f-003"]
    assert bulk_select(FINDINGS, min_conf=0.8, max_conf=0.9) == ["f-002", "f-004"]
    assert bulk_select(FINDINGS, group="g1") == ["f-001", "f-002"]
    assert bulk_select(FINDINGS, issue="date_shifted", min_conf=0.9,
                       group="g1") == ["f-001"]
    assert bulk_select(FINDINGS, group="nope") == []


# ------------------------------------------------------- non-interactive

def test_run_review_records_decisions(out, capsys):
    rc = run_review(out, ["f-001", "f-002"], ["f-003"], open_browser=False)
    assert rc == 0
    assert "approved 2, rejected 1" in capsys.readouterr().out
    d = decisions.load(out)
    assert d["f-001"]["decision"] == "approved"
    assert d["f-003"]["decision"] == "rejected"
    assert decisions.approved_ids(out) == {"f-001", "f-002"}


def test_run_review_stores_fingerprint_of_reviewed_finding(out):
    run_review(out, ["f-001"], [], open_browser=False)
    d = decisions.load(out)
    assert d["f-001"]["fp"] == decisions.fingerprint(FINDINGS[0])
    other = dict(FINDINGS[0], proposed={"date": "2021-01-01T00:00:00"})
    assert decisions.fingerprint(other) != d["f-001"]["fp"]
    # confidence/evidence changes do not invalidate an approval
    same = dict(FINDINGS[0], confidence=0.1, evidence="reworded")
    assert decisions.fingerprint(same) == d["f-001"]["fp"]


def test_run_review_unknown_id_records_nothing(out, capsys):
    rc = run_review(out, ["f-001", "f-999"], ["f-003"], open_browser=False)
    assert rc == 2
    assert "f-999" in capsys.readouterr().err
    assert not decisions.path(out).exists()


def test_run_review_conflicting_ids(out):
    assert run_review(out, ["f-001"], ["f-001"], open_browser=False) == 2
    assert not decisions.path(out).exists()


def test_run_review_missing_findings(tmp_path):
    assert run_review(tmp_path, ["f-001"], [], open_browser=False) == 2


# ------------------------------------------------------------------ http

@pytest.fixture
def server(out):
    (out / "assets.jsonl").write_text("\n".join(json.dumps(a) for a in [
        {"asset_id": f"a{i}.jpg", "path": f"/nowhere/a{i}.jpg",
         "filename": f"a{i}.jpg", "date": f"2020-01-0{i}T10:00:00",
         "lat": None, "lon": None, "camera": "Cam"} for i in range(1, 7)]) + "\n")
    srv = make_server(out, 0)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    yield base
    srv.shutdown()
    srv.server_close()
    t.join(5)


def get(base, path):
    with urllib.request.urlopen(base + path, timeout=10) as r:
        return r.status, r.headers.get("Content-Type"), r.read()


def post(base, path, body, ctype="application/json"):
    req = urllib.request.Request(base + path, data=json.dumps(body).encode(),
                                 headers={"Content-Type": ctype}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_server_binds_loopback_only(server):
    assert server.startswith("http://127.0.0.1:")


def test_index_and_static(server):
    code, ctype, body = get(server, "/")
    assert code == 200 and ctype.startswith("text/html")
    assert b"photofix review" in body
    assert get(server, "/static/app.js")[0] == 200
    assert get(server, "/static/style.css")[0] == 200
    with pytest.raises(urllib.error.HTTPError) as e:
        get(server, "/static/../review.py")
    assert e.value.code == 404


def test_api_findings_filters_and_counts(server):
    _, _, b = get(server, "/api/findings")
    d = json.loads(b)
    assert d["total"] == 5 and d["all_total"] == 5
    assert [i["id"] for i in d["items"]][:2] == ["f-005", "f-001"]  # by confidence
    assert d["counts"]["date_shifted"] == 2
    d = json.loads(get(server, "/api/findings?issue=date_shifted")[2])
    assert d["total"] == 2
    assert d["counts"]["location_missing"] == 1  # counts ignore the issue filter
    d = json.loads(get(server, "/api/findings?min_conf=0.9&category=date")[2])
    assert {i["id"] for i in d["items"]} == {"f-001", "f-005"}
    d = json.loads(get(server, "/api/findings?q=NUMBER%203")[2])
    assert [i["id"] for i in d["items"]] == ["f-003"]
    d = json.loads(get(server, "/api/findings?group=g2")[2])
    assert d["total"] == 1


def test_api_paging(server, out):
    many = [_f(i, "date_missing", 0.5) for i in range(100, 220)]
    (out / "findings.jsonl").write_text(
        "\n".join(json.dumps(f) for f in many) + "\n")
    srv = make_server(out, 0)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        d = json.loads(get(base, "/api/findings?page=3")[2])
        assert d["pages"] == 3 and len(d["items"]) == 20 and d["page"] == 3
        d = json.loads(get(base, "/api/findings")[2])
        assert len(d["items"]) == 50
    finally:
        srv.shutdown()
        srv.server_close()


def test_api_finding_detail_with_neighbours(server):
    d = json.loads(get(server, "/api/finding/f-003")[2])
    assert d["id"] == "f-003" and d["state"] == "undecided"
    assert d["neighbours"]["source"] == "assets"
    names = [n["filename"] for n in d["neighbours"]["items"]]
    assert names == [f"a{i}.jpg" for i in range(1, 7)]
    assert [n["current"] for n in d["neighbours"]["items"]].count(True) == 1
    d = json.loads(get(server, "/api/finding/f-001")[2])
    assert d["group_size"] == 2
    with pytest.raises(urllib.error.HTTPError) as e:
        get(server, "/api/finding/nope")
    assert e.value.code == 404


def test_api_decide_ids(server, out):
    code, r = post(server, "/api/decide",
                   {"ids": ["f-001", "f-002"], "decision": "approved"})
    assert code == 200 and r["count"] == 2
    assert decisions.approved_ids(out) == {"f-001", "f-002"}
    d = json.loads(get(server, "/api/findings?state=approved")[2])
    assert {i["id"] for i in d["items"]} == {"f-001", "f-002"}
    assert all(i["state"] == "approved" for i in d["items"])
    d = json.loads(get(server, "/api/findings?state=undecided")[2])
    assert d["total"] == 3
    post(server, "/api/decide", {"ids": ["f-001"], "decision": "rejected"})
    assert decisions.load(out)["f-001"]["decision"] == "rejected"


def test_api_decide_rejects_bad_requests(server, out):
    assert post(server, "/api/decide",
                {"ids": ["f-999"], "decision": "approved"})[0] == 404
    assert post(server, "/api/decide",
                {"ids": ["f-001"], "decision": "maybe"})[0] == 400
    assert post(server, "/api/decide", {"decision": "approved"})[0] == 400
    assert post(server, "/api/decide", {"ids": ["f-001"], "decision": "approved"},
                ctype="text/plain")[0] == 415
    assert not decisions.path(out).exists()


def test_api_decide_bulk_filter(server, out):
    code, r = post(server, "/api/decide", {
        "filter": {"issue": "date_shifted", "min_conf": "0.9"},
        "decision": "approved", "expect_count": 1})
    assert code == 200 and r["count"] == 1
    assert decisions.approved_ids(out) == {"f-001"}
    # stale count from the UI: nothing recorded
    code, r = post(server, "/api/decide", {
        "filter": {"group": "g1"}, "decision": "rejected", "expect_count": 5})
    assert code == 409
    assert decisions.load(out)["f-001"]["decision"] == "approved"
    code, r = post(server, "/api/decide", {
        "filter": {"group": "g1"}, "decision": "rejected", "expect_count": 2})
    assert code == 200
    assert decisions.load(out)["f-002"]["decision"] == "rejected"


def test_bad_host_header_refused(server):
    req = urllib.request.Request(server + "/api/findings",
                                 headers={"Host": "evil.example.com"})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req, timeout=10)
    assert e.value.code == 403


def test_thumb_placeholder_when_missing(server):
    code, ctype, body = get(server, "/thumb/f-001")
    assert code == 200 and ctype == "image/svg+xml" and b"<svg" in body


# ---------------------------------------------------------------- thumbs

@pytest.mark.skipif(not shutil.which("magick"), reason="needs ImageMagick")
def test_thumbnail_made_cached_and_served(tmp_path):
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    src = src_dir / "p.jpg"
    subprocess.run(["magick", "-size", "800x600", "xc:red", str(src)], check=True)
    out = tmp_path / "out"
    out.mkdir()
    t = thumbnail(src, out)
    assert t is not None and t == thumb_path(src, out)
    assert t.parent == out / "thumbs"
    ident = subprocess.run(["magick", "identify", "-format", "%w %h", str(t)],
                           capture_output=True, text=True, check=True).stdout
    assert ident == "256 192"
    mtime = t.stat().st_mtime_ns
    assert thumbnail(src, out) == t and t.stat().st_mtime_ns == mtime
    assert sorted(p.name for p in src_dir.iterdir()) == ["p.jpg"]  # nothing next to source

    (out / "findings.jsonl").write_text(
        json.dumps(_f(1, "date_missing", 0.5, path=str(src))) + "\n")
    srv = make_server(out, 0)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        code, ctype, body = get(f"http://127.0.0.1:{srv.server_address[1]}",
                                "/thumb/f-001")
        assert ctype == "image/jpeg" and body[:2] == b"\xff\xd8"
    finally:
        srv.shutdown()
        srv.server_close()


def test_thumbnail_missing_source(tmp_path):
    assert thumbnail(tmp_path / "gone.jpg", tmp_path) is None
    assert thumbnail(tmp_path / "gone.mov", tmp_path) is None
