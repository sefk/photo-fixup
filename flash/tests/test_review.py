"""Tests for the review decisions store, CLI decisions and web server."""

import json
import os
import subprocess
import threading

import pytest

from photofix import decisions
from photofix.cli import main
from photofix.review_server import make_server


def write_jsonl(path, rows):
    with open(path, "w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row) + "\n")


@pytest.fixture
def out(tmp_path):
    root = tmp_path / "out"
    originals = root / "originals"
    originals.mkdir(parents=True)
    subprocess.run(
        ["magick", "-size", "64x48", "xc:gray", str(originals / "IMG_1007.JPG")],
        check=True, capture_output=True,
    )

    assets = [
        {"asset_id": "A1", "filename": "IMG_1005.JPG", "kind": "image",
         "path": str(originals / "IMG_1005.JPG"), "date": "2021-06-03T09:00:00+10:00",
         "lat": 37.4, "lon": -122.1, "orientation": 1, "model": "iPhone 12"},
        {"asset_id": "A2", "filename": "IMG_1006.JPG", "kind": "image",
         "path": str(originals / "IMG_1006.JPG"), "date": "2021-06-04T09:00:00+10:00",
         "lat": 37.5, "lon": -122.2, "orientation": 1, "model": "iPhone 12"},
        {"asset_id": "A3", "filename": "IMG_1007.JPG", "kind": "image",
         "path": str(originals / "IMG_1007.JPG"), "date": "2021-06-05T09:00:00+10:00",
         "lat": None, "lon": None, "orientation": 8, "model": "iPhone 13"},
        {"asset_id": "A4", "filename": "IMG_1008.JPG", "kind": "image",
         "path": str(originals / "IMG_1008.JPG"), "date": "2021-06-06T09:00:00+10:00",
         "lat": 37.6, "lon": -122.4, "orientation": 1, "model": "Pixel 6"},
    ]
    findings = [
        {"id": "F1", "asset_id": "A3", "issue": "rotate", "confidence": 0.95,
         "category": "portrait", "group": None,
         "current": {"orientation": 8}, "proposed": {"orientation": 1},
         "evidence": {"exif_orientation": 8}},
        {"id": "F2", "asset_id": "A3", "issue": "missing_date", "confidence": 0.9,
         "category": None, "group": None,
         "current": {"date": None}, "proposed": {"date": "2021-06-05T08:55:00+10:00"},
         "evidence": {"suspicious_categories": ["gps_timezone"]}},
        {"id": "F3", "asset_id": "A2", "issue": "sequence_shift", "confidence": 0.6,
         "category": None, "group": "G1",
         "current": {"date": "2024-01-02T10:00:00+11:00"},
         "proposed": {"date": "2023-11-03T09:15:00+11:00"},
         "evidence": {"suspicious_categories": ["camera_clock"]}},
        {"id": "F4", "asset_id": "A1", "issue": "sequence_shift", "confidence": 0.4,
         "category": None, "group": "G1",
         "current": {"date": "2024-01-03T10:00:00+11:00"}, "proposed": None,
         "evidence": {"suspicious_categories": ["camera_clock"]}},
    ]
    write_jsonl(root / "assets.jsonl", assets)
    write_jsonl(root / "findings.jsonl", findings)
    with open(root / "summary.json", "w", encoding="utf-8") as handle:
        json.dump({"mode": "folder", "source": str(tmp_path),
                   "assets_scanned": len(assets), "findings_total": len(findings),
                   "scan_seconds": 0.5, "by_issue": {"rotate": 1, "missing_date": 1,
                                                     "sequence_shift": 2}}, handle)
    return str(root)


# --- decisions store -------------------------------------------------

def test_record_persists_and_clears(out):
    assert decisions.load_decisions(out) == {}
    assert decisions.record(out, ["F1", "F2"], "approved", via="cli") == 2
    stored = json.loads(open(os.path.join(out, "decisions.json")).read())
    assert stored["F1"]["decision"] == "approved"
    assert stored["F1"]["via"] == "cli" and "at" in stored["F1"]

    assert decisions.clear(out, ["F1"]) == 1
    assert set(decisions.load_decisions(out)) == {"F2"}


def test_record_rejects_unknown_ids(out):
    with pytest.raises(ValueError) as excinfo:
        decisions.record(out, ["F1", "nope-1", "nope-2"], "approved")
    message = str(excinfo.value)
    assert "nope-1" in message and "nope-2" in message
    assert not os.path.exists(os.path.join(out, "decisions.json"))


def test_select_ids_filters(out):
    findings = decisions.load_findings(out)
    assert decisions.select_ids(findings, issue="sequence_shift") == ["F3", "F4"]
    assert decisions.select_ids(findings, min_confidence=0.9) == ["F1", "F2"]
    assert decisions.select_ids(findings, max_confidence=0.5) == ["F4"]
    assert decisions.select_ids(findings, group="G1") == ["F3", "F4"]
    assert decisions.select_ids(findings, category="gps_timezone") == ["F2"]
    both = decisions.select_ids(findings, issue="sequence_shift", min_confidence=0.5)
    assert both == ["F3"]


# --- CLI -------------------------------------------------------------

def test_cli_approve_and_reject(out, capsys):
    code = main(["review", "--out", out, "--approve", "F1", "--reject", "F2"])
    assert code == 0
    assert "approved 1, rejected 1" in capsys.readouterr().out
    stored = decisions.load_decisions(out)
    assert stored["F1"]["decision"] == "approved"
    assert stored["F2"]["decision"] == "rejected"


def test_cli_clear_returns_to_undecided(out, capsys):
    main(["review", "--out", out, "--approve", "F3"])
    capsys.readouterr()
    assert main(["review", "--out", out, "--clear", "F3"]) == 0
    assert decisions.load_decisions(out) == {}


def test_cli_unknown_id_exits_2_and_records_nothing(out, capsys):
    code = main(["review", "--out", out, "--approve", "F1", "--reject", "nope"])
    assert code == 2
    err = capsys.readouterr().err
    assert "nope" in err
    assert not os.path.exists(os.path.join(out, "decisions.json"))


def test_cli_approve_where_filters(out, capsys):
    code = main(["review", "--out", out, "--approve-where",
                 "--issue", "sequence_shift", "--min-confidence", "0.5"])
    assert code == 0
    assert "approved 1" in capsys.readouterr().out
    stored = decisions.load_decisions(out)
    assert list(stored) == ["F3"]


def test_cli_approve_where_needs_a_filter(out, capsys):
    assert main(["review", "--out", out, "--approve-where"]) == 2
    assert "filter" in capsys.readouterr().err
    assert not os.path.exists(os.path.join(out, "decisions.json"))


def test_cli_list(out, capsys):
    main(["review", "--out", out, "--reject", "F1"])
    capsys.readouterr()
    assert main(["review", "--out", out, "--list"]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 4
    by_id = {line.split()[0]: line for line in lines}
    assert "rotate" in by_id["F1"] and "rejected" in by_id["F1"]
    assert "-" in by_id["F2"].split()[3]              # undecided
    assert "IMG_1007.JPG" not in by_id["F1"]          # asset id, not filename
    assert "->" in by_id["F1"] and "unknown" in by_id["F4"]


# --- web review server ----------------------------------------------

@pytest.fixture
def client(out):
    import http.client

    httpd = make_server(out, port=0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    conn = http.client.HTTPConnection("127.0.0.1", httpd.server_address[1], timeout=5)

    def request(method, path, payload=None):
        body = None if payload is None else json.dumps(payload).encode("utf-8")
        headers = {"Content-Type": "application/json"} if body else {}
        conn.request(method, path, body=body, headers=headers)
        response = conn.getresponse()
        raw = response.read()
        return response.status, raw

    yield request
    conn.close()
    httpd.shutdown()
    thread.join(timeout=5)
    httpd.server_close()


def test_api_findings(client):
    status, body = client("GET", "/api/findings")
    assert status == 200
    payload = json.loads(body)
    assert len(payload["findings"]) == 4
    assert all(row["decision"] is None for row in payload["findings"])
    assert payload["summary"]["by_issue"]["rotate"] == 1


def test_api_neighbors(client):
    status, body = client("GET", "/api/neighbors?id=F3&n=2")
    assert status == 200
    payload = json.loads(body)
    assert payload["center"]["asset_id"] == "A2"
    assert [a["asset_id"] for a in payload["before"]] == ["A1"]
    assert [a["asset_id"] for a in payload["after"]] == ["A3", "A4"]
    assert payload["after"][0]["finding_ids"] == ["F1", "F2"]
    assert {"filename", "date", "lat", "lon", "model"} <= set(payload["center"])

    status, body = client("GET", "/api/neighbors?id=nope")
    assert status == 404


def test_thumb_makes_and_caches_jpeg(client, out):
    from photofix.review_server import thumb_path

    path = thumb_path(out, "A3")
    assert not os.path.exists(path)
    status, body = client("GET", "/thumb?asset=A3")
    assert status == 200
    assert body[:2] == b"\xff\xd8"
    assert os.path.isfile(path) and os.path.getsize(path) > 0

    status, body = client("GET", "/thumb?asset=A3")   # cached copy
    assert status == 200 and body[:2] == b"\xff\xd8"


def test_thumb_missing_source_still_returns_jpeg(client):
    status, body = client("GET", "/thumb?asset=A1")
    assert status == 200
    assert body[:2] == b"\xff\xd8"                    # grey placeholder


def test_thumb_unknown_asset_is_404(client):
    status, _body = client("GET", "/thumb?asset=ZZZ")
    assert status == 404


def test_api_decide_records_web_decision(client, out):
    status, body = client("POST", "/api/decide", {"ids": ["F1", "F2"], "decision": "approved"})
    assert status == 200
    assert json.loads(body) == {"ok": True, "count": 2}
    stored = decisions.load_decisions(out)
    assert stored["F1"] == {**stored["F1"], "decision": "approved", "via": "web"}

    status, _body = client("POST", "/api/decide", {"ids": ["F1"], "decision": "clear"})
    assert (status, json.loads(client("GET", "/api/findings")[1])["findings"][0]["decision"]) == (
        200, None)

    status, _body = client("POST", "/api/decide", {"ids": ["nope"], "decision": "approved"})
    assert status == 400


def test_default_view_shows_everything():
    """Regression: with all filters at their default nothing may be hidden.

    There is no browser here, so the filter logic is guarded textually: the
    status test must be behind `f.status &&`, and the old always-false form
    (comparing a decision against "") must be gone.
    """

    from photofix import review_server

    page_html = review_server.page_html()
    assert 'f.status === "undecided" ? finding.decision !== null' not in page_html
    assert "if (f.status && statusOf(finding) !== f.status) return false;" in page_html
    assert "suspicious_categories" not in page_html
    # the summary chip must read the key summary.json actually writes
    assert "assets_scanned" in page_html and "summary.assets ??" not in page_html


def test_null_proposal_only_marks_the_findings_own_fields():
    """Regression: `proposed: null` must not call every row a manual fix."""

    from photofix import review_server

    page = review_server.page_html()
    assert "CATEGORY_FIELDS" in page and 'date: ["date"]' in page
    assert 'location: ["lat", "lon"]' in page
    assert "affectedKeys(finding)" in page
    # rows outside the finding's category fall back to "unchanged"
    assert page.count('color:var(--muted)">unchanged</span>') >= 2


def test_narrow_layout_does_not_overflow():
    """Regression: the phone-width rules that stopped the sideways scroll."""

    from photofix import review_server

    page = review_server.page_html()
    for rule in ("table-layout: fixed", "word-break: break-word",
                 ".card > * { min-width: 0; }", "max-width: 100%"):
        assert rule in page, rule


def test_page_is_self_contained(client):
    status, body = client("GET", "/")
    html = body.decode("utf-8")
    assert status == 200
    assert "photofix review" in html and "Approve all" in html
    for token in ("http://", "https://", "//cdn", "<link"):
        assert token not in html
