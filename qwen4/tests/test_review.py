"""Decisions store, review CLI, and the local web UI."""
from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from datetime import datetime
from http.server import ThreadingHTTPServer

import pytest

from photofix import review
from photofix.cli import main
from photofix.findings import finding_id, write_assets, write_findings, write_summary
from photofix.model import Asset, Finding

from fixtures import make_image


def make_finding(asset_id="a1", issue="date_missing", confidence=0.9, **kw):
    defaults = dict(
        asset_id=asset_id,
        path=f"/photos/{asset_id}.jpg",
        category="date",
        issue=issue,
        current={"date": None, "lat": None, "lon": None},
        proposed={"date": "2011-07-04T03:12:09"},
        confidence=confidence,
        evidence="the file name says so",
        group="IMG-run-1",
    )
    defaults.update(kw)
    return Finding(**defaults)


def make_asset(asset_id="a1", date=None, **kw):
    defaults = dict(
        asset_id=asset_id,
        path=f"/photos/{asset_id}.jpg",
        kind="photo",
        filename=f"{asset_id}.jpg",
        date=date,
        tz_offset=None,
        date_source="exif" if date else "file",
        exif_date=None,
        gps_utc=None,
        lat=None,
        lon=None,
        make="Canon",
        model="PowerShot S95",
    )
    defaults.update(kw)
    return Asset(**defaults)


@pytest.fixture
def out(tmp_path):
    """An out dir with three findings and three assets."""
    d = tmp_path / "out"
    findings = [
        make_finding("a1"),
        make_finding("a2", issue="date_mismatch", confidence=0.4),
        make_finding("a3", issue="location_missing", category="location"),
    ]
    for f in findings:
        f.id = finding_id(f.asset_id, f.issue)
    write_findings(d / "findings.jsonl", findings)
    write_summary(d / "summary.json", {"assets_scanned": 3, "findings_total": 3})
    return d


def ids(out_dir):
    return [json.loads(line)["id"]
            for line in (out_dir / "findings.jsonl").read_text().splitlines() if line.strip()]


# ------------------------------------------------------------- decisions store

def test_record_approve_reject_clear(out):
    a1, a2, a3 = ids(out)
    assert review.record(out, [a1, a2], "approved") == 2
    assert review.record(out, [a3], "rejected") == 1
    decisions = review.load_decisions(out)
    assert decisions[a1]["decision"] == "approved"
    assert decisions[a3]["decision"] == "rejected"
    assert "at" in decisions[a1]
    # Re-recording the same decision changes nothing.
    assert review.record(out, [a1], "approved") == 0
    assert review.approved_ids(out) == {a1, a2}
    # clear removes.
    assert review.record(out, [a1], "clear") == 1
    assert a1 not in review.load_decisions(out)
    assert review.approved_ids(out) == {a2}


def test_decisions_survive_reload(out):
    a1, a2, _ = ids(out)
    review.record(out, [a1], "approved")
    review.record(out, [a2], "rejected")
    assert review.load_decisions(out) == review.load_decisions(out)
    assert review.approved_ids(out) == {a1}


def test_unknown_id_raises_and_writes_nothing(out):
    a1, _, _ = ids(out)
    review.record(out, [a1], "approved")
    before = (out / "decisions.json").read_bytes()
    with pytest.raises(ValueError) as excinfo:
        review.record(out, [a1, "f-nope0000"], "approved")
    assert "f-nope0000" in str(excinfo.value)
    assert (out / "decisions.json").read_bytes() == before


def test_bad_decision_value_raises(out):
    a1, _, _ = ids(out)
    with pytest.raises(ValueError):
        review.record(out, [a1], "maybe")


# ------------------------------------------------------------------------ CLI

def test_cli_approve_reject(out, capsys):
    a1, a2, a3 = ids(out)
    rc = main(["review", "--out", str(out), "--approve", a1, "--approve", a2,
               "--reject", a3])
    assert rc == 0
    assert capsys.readouterr().out.strip() == "review: approved 2, rejected 1"
    decisions = review.load_decisions(out)
    assert decisions[a1]["decision"] == "approved"
    assert decisions[a3]["decision"] == "rejected"


def test_cli_unknown_id_exits_2_records_nothing(out, capsys):
    a1, _, _ = ids(out)
    rc = main(["review", "--out", str(out), "--approve", a1, "--approve", "f-bad0000"])
    assert rc == 2
    assert "f-bad0000" in capsys.readouterr().err
    assert not (out / "decisions.json").exists()


def test_cli_id_in_both_lists_exits_2(out, capsys):
    a1, _, _ = ids(out)
    rc = main(["review", "--out", str(out), "--approve", a1, "--reject", a1])
    assert rc == 2
    assert "both" in capsys.readouterr().err
    assert not (out / "decisions.json").exists()


def test_cli_missing_findings_exits_2(tmp_path, capsys):
    rc = main(["review", "--out", str(tmp_path / "nothing")])
    assert rc == 2
    assert "findings" in capsys.readouterr().err


def test_cli_list(out, capsys):
    a1, _, _ = ids(out)
    review.record(out, [a1], "approved")
    rc = main(["review", "--out", str(out), "--list"])
    assert rc == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 3
    fields = [line.split() for line in lines]
    assert [f[0] for f in fields] == ids(out)
    assert {f[1] for f in fields} == {"approved", "-"}
    assert {f[2] for f in fields} == {"date_missing", "date_mismatch", "location_missing"}
    assert {f[4] for f in fields} == {"a1", "a2", "a3"}


# --------------------------------------------------------------------- server

def start_server(out_dir) -> ThreadingHTTPServer:
    """serve() in a thread on a random port; returns the bound server."""
    holder = {}
    ready = threading.Event()

    def on_ready(server):
        holder["server"] = server
        ready.set()

    thread = threading.Thread(
        target=review.serve,
        kwargs=dict(out_dir=out_dir, port=0, open_browser=False, ready=on_ready),
        daemon=True,
    )
    thread.start()
    assert ready.wait(10), "server did not start"
    return holder["server"]


@pytest.fixture
def server(out):
    srv = start_server(out)
    yield srv, f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


def get(url):
    with urllib.request.urlopen(url, timeout=10) as resp:
        return resp.status, resp.headers.get_content_type(), resp.read()


def test_server_serves_page_without_external_urls(server):
    srv, base = server
    status, ctype, body = get(base + "/")
    assert status == 200
    assert ctype == "text/html"
    text = body.decode()
    assert "<html" in text
    assert "http://" not in text
    assert "https://" not in text


def test_server_api_findings(server, out):
    _, base = server
    status, ctype, body = get(base + "/api/findings")
    assert status == 200
    assert ctype == "application/json"
    rows = json.loads(body)
    assert [r["id"] for r in rows] == ids(out)
    assert {r["decision"] for r in rows} == {None}
    assert {r["asset_id"] for r in rows} == {"a1", "a2", "a3"}


def test_server_summary(server):
    _, base = server
    status, _, body = get(base + "/api/summary")
    assert status == 200
    assert json.loads(body)["assets_scanned"] == 3


def test_server_post_decide_updates_file(server, out):
    _, base = server
    a1, a2, _ = ids(out)
    payload = json.dumps({"ids": [a1, a2], "decision": "approved"}).encode()
    request = urllib.request.Request(base + "/api/decide", data=payload,
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=10) as resp:
        assert resp.status == 200
        assert json.loads(resp.read()) == {"changed": 2}
    assert review.approved_ids(out) == {a1, a2}

    # An unknown id is a 400 with a message, and nothing is recorded.
    bad = urllib.request.Request(base + "/api/decide",
                                 data=json.dumps({"ids": ["f-zzz"], "decision": "approved"}).encode(),
                                 headers={"Content-Type": "application/json"})
    with pytest.raises(urllib.error.HTTPError) as excinfo:
        urllib.request.urlopen(bad, timeout=10)
    assert excinfo.value.code == 400
    assert "f-zzz" in excinfo.value.read().decode()
    assert review.approved_ids(out) == {a1, a2}


def test_server_thumb_for_real_jpeg(server, out, tmp_path):
    _, base = server
    src = tmp_path / "real.jpg"
    make_image(src, color="red")
    write_assets(out / "assets.jsonl",
                 [make_asset("real", date=None, path=str(src))])
    status, ctype, body = get(base + "/thumb?asset=real")
    assert status == 200
    assert ctype == "image/jpeg"
    assert body[:2] == b"\xff\xd8"  # JPEG magic


def test_server_thumb_rejects_unknown_asset(server):
    _, base = server
    with pytest.raises(urllib.error.HTTPError) as excinfo:
        get(base + "/thumb?asset=../../etc/passwd")
    assert excinfo.value.code == 404


def test_server_neighbors_in_time_order(out):
    write_assets(
        out / "assets.jsonl",
        [make_asset("a1", datetime(2011, 7, 4, 3, 0, 0)),
         make_asset("a0", datetime(2010, 1, 1, 0, 0, 0)),
         make_asset("a2", datetime(2012, 5, 5, 0, 0, 0)),
         make_asset("nodate", None),
         make_asset("a3", datetime(2013, 1, 1, 0, 0, 0), lat=1.0, lon=2.0)],
    )
    srv = start_server(out)
    try:
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        a1, _, _ = ids(out)
        _, _, body = get(base + "/api/neighbors?id=" + a1)
        data = json.loads(body)
        names = [n["asset_id"] for n in data["neighbors"]]
        assert names == ["a0", "a1", "a2", "a3"]
        dates = [n["date"] for n in data["neighbors"]]
        assert dates == sorted(dates)
        assert [n["own"] for n in data["neighbors"]] == [False, True, False, False]
        assert data["neighbors"][2]["thumb"].startswith("/thumb?asset=")
        assert data["neighbors"][3]["lat"] == 1.0
    finally:
        srv.shutdown()
        srv.server_close()