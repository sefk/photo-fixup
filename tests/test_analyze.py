"""run_analyze with a fake scanner and fake detectors (no exiftool needed)."""
from __future__ import annotations

import json
from datetime import datetime

import pytest

from photofix import analyze, decisions
from photofix.model import Asset, Finding

NOW = datetime(2026, 12, 8, 12, 0, 0)


def asset(name, date=None, **kw) -> Asset:
    return Asset(asset_id=name, path=f"/photos/{name}", filename=name,
                 date=date, **kw)


def F(name, issue, conf, proposed="auto", date="2011-07-04T03:12:09", **kw) -> Finding:
    cat_loc = issue.startswith("location")
    if proposed == "auto":
        proposed = {"lat": 1.0, "lon": 2.0} if cat_loc else {"date": "2012-01-01T00:00:00"}
    return Finding(asset_id=name, path=f"/photos/{name}", issue=issue,
                   current={"date": date, "lat": None, "lon": None},
                   proposed=proposed, confidence=conf, evidence="e", **kw)


ASSETS = [
    asset("a.jpg", datetime(2011, 7, 4, 3, 12, 9), make="Canon", model="S95",
          date_from_metadata=True, lat=1.5, lon=2.5),
    asset("b.jpg", None),
    asset("c.mov", datetime(2015, 1, 1), kind="video"),
]


@pytest.fixture
def patched(monkeypatch):
    def install(findings_by_detector, assets=None):
        monkeypatch.setattr(analyze, "scan_folder",
                            lambda root, out, progress=None: list(assets or ASSETS))
        dets = []
        for name, res in findings_by_detector.items():
            if isinstance(res, Exception):
                def d(a, n, _e=res):
                    raise _e
            else:
                def d(a, n, _r=res):
                    return list(_r)
            dets.append((name, d))
        monkeypatch.setattr(analyze, "DETECTORS", dets)
    return install


def read_jsonl(p):
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()]


def run(tmp_path):
    return analyze.run_analyze("folder", str(tmp_path / "photos"), None,
                               tmp_path / "out", now=NOW)


def test_dedupe_one_date_finding_implausible_wins(patched, tmp_path):
    patched({
        "dates": [F("a.jpg", "date_implausible", 0.6), F("b.jpg", "date_missing", 0.7)],
        "shifted": [F("a.jpg", "date_shifted", 0.95), F("b.jpg", "date_shifted", 0.5)],
    })
    s = run(tmp_path)
    rows = read_jsonl(tmp_path / "out" / "findings.jsonl")
    by_asset = {r["asset_id"]: r["issue"] for r in rows}
    assert by_asset == {"a.jpg": "date_implausible", "b.jpg": "date_missing"}
    assert s["findings_total"] == 2


def test_dedupe_tie_prefers_shifted(patched, tmp_path):
    patched({"dates": [F("a.jpg", "date_mismatch", 0.8)],
             "shifted": [F("a.jpg", "date_shifted", 0.8)]})
    run(tmp_path)
    rows = read_jsonl(tmp_path / "out" / "findings.jsonl")
    assert [r["issue"] for r in rows] == ["date_shifted"]


def test_dedupe_one_location_finding_and_keeps_date_and_location(patched, tmp_path):
    patched({"location": [F("a.jpg", "location_missing", 0.6),
                          F("a.jpg", "location_outlier", 0.9),
                          F("b.jpg", "location_invalid", 0.7)],
             "dates": [F("a.jpg", "date_missing", 0.7)]})
    s = run(tmp_path)
    rows = read_jsonl(tmp_path / "out" / "findings.jsonl")
    got = {(r["asset_id"], r["category"]): r["issue"] for r in rows}
    assert got == {("a.jpg", "location"): "location_outlier",
                   ("a.jpg", "date"): "date_missing",
                   ("b.jpg", "location"): "location_invalid"}
    assert s["by_category"] == {"date": 1, "location": 2}


def test_sorted_by_category_issue_date_asset(patched, tmp_path):
    patched({"dates": [
        F("c.mov", "date_missing", 0.7, date="2015-01-01T00:00:00"),
        F("b.jpg", "date_missing", 0.7, date=None),
        F("a.jpg", "date_missing", 0.7, date="2011-07-04T03:12:09"),
        F("a.jpg2", "date_implausible", 0.9, date="2000-01-01T00:00:00"),
    ], "location": [F("a.jpg", "location_missing", 0.7)]})
    run(tmp_path)
    rows = read_jsonl(tmp_path / "out" / "findings.jsonl")
    assert [(r["category"], r["issue"], r["asset_id"]) for r in rows] == [
        ("date", "date_implausible", "a.jpg2"),
        ("date", "date_missing", "b.jpg"),
        ("date", "date_missing", "a.jpg"),
        ("date", "date_missing", "c.mov"),
        ("location", "location_missing", "a.jpg"),
    ]


def test_summary_counts(patched, tmp_path):
    patched({"dates": [
        F("a.jpg", "date_missing", 0.4, date="2011-07-04T03:12:09"),
        F("b.jpg", "date_missing", 0.6, date=None),
        F("c.mov", "date_shifted", 0.85, date="2015-01-01T00:00:00"),
    ], "location": [F("a.jpg", "location_invalid", 0.95)]})
    s = run(tmp_path)
    assert (s["mode"], s["root"]) == ("folder", str(tmp_path / "photos"))
    assert s["assets_scanned"] == 3 and s["photos"] == 2 and s["videos"] == 1
    assert s["findings_total"] == 4
    assert s["by_issue"] == {"date_missing": 2, "date_shifted": 1, "location_invalid": 1}
    assert s["by_category"] == {"date": 3, "location": 1}
    assert s["by_year"] == {"2011": 2, "2015": 1, "unknown": 1}
    assert s["by_confidence_band"] == {"0.0-0.5": 1, "0.5-0.7": 1,
                                       "0.7-0.85": 0, "0.85-1.0": 2}
    assert s["errors"] == []
    assert set(s["timings_s"]) >= {"dates", "location", "scan"}
    assert s["duration_s"] >= 0 and s["started_at"]
    assert json.loads((tmp_path / "out" / "summary.json").read_text()) == s


def test_assets_jsonl(patched, tmp_path):
    patched({})
    s = run(tmp_path)
    rows = read_jsonl(tmp_path / "out" / "assets.jsonl")
    assert [r["asset_id"] for r in rows] == ["a.jpg", "b.jpg", "c.mov"]
    assert set(rows[0]) == {"asset_id", "path", "filename", "date", "lat", "lon",
                            "camera", "kind", "date_from_metadata"}
    assert rows[0]["date"] == "2011-07-04T03:12:09"
    assert rows[0]["camera"] == "Canon S95" and rows[0]["lat"] == 1.5
    assert rows[1]["date"] is None and rows[2]["kind"] == "video"
    assert s["findings_total"] == 0
    assert (tmp_path / "out" / "findings.jsonl").read_text() == ""


def test_detector_error_is_isolated(patched, tmp_path, capsys):
    patched({"dates": RuntimeError("boom"),
             "location": [F("a.jpg", "location_missing", 0.7)]})
    s = run(tmp_path)
    assert s["findings_total"] == 1
    assert len(s["errors"]) == 1 and "dates" in s["errors"][0] and "boom" in s["errors"][0]
    err = capsys.readouterr().err
    assert "Traceback" in err and "boom" in err
    assert (tmp_path / "out" / "findings.jsonl").exists()


def test_decisions_preserved_and_ids_stable_on_rerun(patched, tmp_path):
    fs = {"dates": [F("a.jpg", "date_missing", 0.7)],
          "location": [F("b.jpg", "location_missing", 0.7)]}
    patched(fs)
    run(tmp_path)
    out = tmp_path / "out"
    first = read_jsonl(out / "findings.jsonl")
    decisions.record(out, [first[0]["id"]], "approved")
    saved = (out / "decisions.json").read_text()
    run(tmp_path)
    second = read_jsonl(out / "findings.jsonl")
    assert [r["id"] for r in second] == [r["id"] for r in first]
    assert (out / "decisions.json").read_text() == saved
    assert decisions.approved_ids(out) == {first[0]["id"]}
    assert not list(out.glob("*.tmp"))


def test_changed_proposal_after_rerun_is_stale(patched, tmp_path):
    patched({"dates": [F("a.jpg", "date_missing", 0.7)]})
    run(tmp_path)
    out = tmp_path / "out"
    fid = read_jsonl(out / "findings.jsonl")[0]["id"]
    decisions.record(out, [fid], "approved")
    patched({"dates": [F("a.jpg", "date_missing", 0.7,
                         proposed={"date": "2013-03-03T00:00:00"})]})
    run(tmp_path)
    new = read_jsonl(out / "findings.jsonl")[0]
    assert new["id"] == fid
    assert decisions.fingerprint(new) != decisions.load(out)[fid]["fp"]


def test_bad_mode(tmp_path):
    with pytest.raises(ValueError):
        analyze.run_analyze("cloud", "x", None, tmp_path)


def test_band_edges():
    assert [analyze.band(c) for c in (0, 0.49, 0.5, 0.69, 0.7, 0.84, 0.85, 1.0)] == [
        "0.0-0.5", "0.0-0.5", "0.5-0.7", "0.5-0.7", "0.7-0.85", "0.7-0.85",
        "0.85-1.0", "0.85-1.0"]
