"""End to end: build the synthetic fixture, run the real ./photofix command."""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

import make_fixture  # noqa: E402

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(not (shutil.which("exiftool") and shutil.which("magick")),
                       reason="exiftool and ImageMagick are required"),
]

MIN_PRECISION = 0.8
MIN_RECALL = 0.8


def photofix(*args, cwd) -> subprocess.CompletedProcess:
    return subprocess.run([str(ROOT / "photofix"), *map(str, args)], cwd=cwd,
                          capture_output=True, text=True)


def sha_tree(root: Path) -> dict[str, str]:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def exif_values(paths: list[Path]) -> dict[str, dict]:
    """Embedded tag values per file, ignoring file-system tags."""
    res = subprocess.run(["exiftool", "-j", "-a", "-G1", "-charset", "filename=UTF8",
                          *map(str, paths)], capture_output=True, text=True, check=True)
    out = {}
    for row in json.loads(res.stdout):
        src = row.pop("SourceFile")
        out[src] = {k: v for k, v in row.items()
                    if not k.startswith(("System:", "File:", "ExifTool:"))}
    return out


def read_jsonl(p: Path) -> list[dict]:
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()]


def print_table(planted: set, found: set) -> tuple[float, float]:
    issues = sorted({i for _, i in planted | found})
    rows = [("issue", "planted", "found", "true+", "false+", "missed")]
    for issue in issues:
        p = {x for x in planted if x[1] == issue}
        f = {x for x in found if x[1] == issue}
        rows.append((issue, len(p), len(f), len(p & f), len(f - p), len(p - f)))
    tp = len(planted & found)
    rows.append(("TOTAL", len(planted), len(found), tp, len(found - planted),
                 len(planted - found)))
    widths = [max(len(str(r[i])) for r in rows) for i in range(6)]
    print()
    for r in rows:
        print("  ".join(str(c).ljust(widths[i]) for i, c in enumerate(r)))
    precision = tp / len(found) if found else 0.0
    recall = tp / len(planted) if planted else 1.0
    print(f"precision {precision:.3f}  recall {recall:.3f}")
    for a, i in sorted(planted - found):
        print(f"  MISSED  {i:18} {a}")
    for a, i in sorted(found - planted):
        print(f"  FALSE+  {i:18} {a}")
    return precision, recall


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    base = tmp_path_factory.mktemp("e2e")
    fx = base / "fx"
    truth = make_fixture.build(fx)
    out = base / "out"
    res = photofix("analyze", "--folder", fx, "--out", out, cwd=base)
    return {"base": base, "fx": fx, "out": out, "truth": truth, "analyze": res}


def test_analyze_precision_recall(world):
    res, out, truth = world["analyze"], world["out"], world["truth"]
    assert res.returncode == 0, res.stderr
    assert "scanning" in res.stderr  # progress goes to stderr
    findings = read_jsonl(out / "findings.jsonl")
    summary = json.loads((out / "summary.json").read_text())
    assert summary["findings_total"] == len(findings)
    assert summary["assets_scanned"] == truth["files"]
    assert summary["errors"] == []
    assert (out / "assets.jsonl").exists()
    ids = [f["id"] for f in findings]
    assert len(ids) == len(set(ids))

    planted = {(e["asset_id"], e["issue"]) for e in truth["planted"]}
    found = {(f["asset_id"], f["issue"]) for f in findings}
    precision, recall = print_table(planted, found)
    assert recall >= MIN_RECALL, f"recall {recall:.3f}"
    assert precision >= MIN_PRECISION, f"precision {precision:.3f}"

    # proposed values: report how many of the true positives got the planted fix
    by_key = {(f["asset_id"], f["issue"]): f for f in findings}
    right = wrong = 0
    for e in truth["planted"]:
        f = by_key.get((e["asset_id"], e["issue"]))
        if f is None or not e["proposed"]:
            continue
        ok = all(f["proposed"] and f["proposed"].get(k) == v
                 for k, v in e["proposed"].items())
        right, wrong = right + ok, wrong + (not ok)
    print(f"proposed values matching the plant: {right} right, {wrong} different")


def test_rerun_uses_cache_and_keeps_ids(world):
    out, base = world["out"], world["base"]
    first = read_jsonl(out / "findings.jsonl")
    assert (out / "cache.sqlite").exists()
    res = photofix("analyze", "--folder", world["fx"], "--out", out, cwd=base)
    assert res.returncode == 0, res.stderr
    assert read_jsonl(out / "findings.jsonl") == first
    res = photofix("analyze", "--folder", world["fx"], "--out", out, "--no-cache", cwd=base)
    assert res.returncode == 0, res.stderr
    assert read_jsonl(out / "findings.jsonl") == first


def test_review_apply_undo(world, tmp_path):
    # work on a private copy so the module-level fixture stays pristine
    fx, out = tmp_path / "fx", tmp_path / "out"
    shutil.copytree(world["fx"], fx)
    res = photofix("analyze", "--folder", fx, "--out", out, cwd=tmp_path)
    assert res.returncode == 0, res.stderr
    findings = read_jsonl(out / "findings.jsonl")

    pick = []
    for cat in ("date", "location"):
        c = [f for f in findings if f["category"] == cat and f["proposed"]
             and f["confidence"] >= 0.7
             and all(f["asset_id"] != p["asset_id"] for p in pick)]
        assert c, f"no usable {cat} finding on the fixture"
        pick.append(c[0])
    ids = [f["id"] for f in pick]
    paths = [Path(f["path"]) for f in pick]

    r = photofix("review", "--out", out, "--approve", ids[0], "--approve", ids[1],
                 "--no-browser", cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    assert json.loads((out / "decisions.json").read_text()).keys() >= set(ids)

    # dry run changes nothing, anywhere
    before_fx, before_out = sha_tree(fx), sha_tree(out)
    r = photofix("apply", "--out", out, "--dry-run", cwd=tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.count("WOULD CHANGE") >= 2
    assert sha_tree(fx) == before_fx
    assert sha_tree(out) == before_out

    # real apply
    exif_before = exif_values(paths)
    r = photofix("apply", "--out", out, cwd=tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.count("APPLIED") == 2, r.stdout
    exif_after = exif_values(paths)
    for p in paths:
        assert exif_after[str(p)] != exif_before[str(p)]
    only_touched = {k for k in sha_tree(fx) if sha_tree(fx)[k] != before_fx[k]}
    assert only_touched == {str(p.relative_to(fx)) for p in paths}

    # applying again is a no-op
    after_fx, after_out = sha_tree(fx), sha_tree(out)
    r = photofix("apply", "--out", out, cwd=tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "APPLIED" not in r.stdout
    assert sha_tree(fx) == after_fx
    assert sha_tree(out) == after_out

    # undo restores the embedded values
    r = photofix("undo", "--out", out, cwd=tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.count("RESTORED") == 2, r.stdout
    assert exif_values(paths) == exif_before

    # unapproved findings were never touched
    untouched = {k: v for k, v in before_fx.items()
                 if k not in {str(p.relative_to(fx)) for p in paths}}
    now = sha_tree(fx)
    assert {k: now[k] for k in untouched} == untouched


def test_cli_usage_errors(tmp_path):
    r = photofix("analyze", "--out", tmp_path / "o", cwd=tmp_path)
    assert r.returncode == 2 and "--library" in r.stderr
    r = photofix("analyze", "--folder", tmp_path / "nope", "--out", tmp_path / "o",
                 cwd=tmp_path)
    assert r.returncode == 2
    r = photofix("apply", "--out", tmp_path / "missing", cwd=tmp_path)
    assert r.returncode == 2
