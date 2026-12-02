import json

from flakehunter.cli import main
from helpers import junit


def write_runs(tmp_path, runs):
    """runs: list of {test_name: outcome}; one JUnit file per run."""
    paths = []
    for i, run in enumerate(runs):
        p = tmp_path / "junit" / f"r{i}.xml"
        p.parent.mkdir(exist_ok=True)
        p.write_text(junit([("tests.test_x", name, outcome, "Timed out 5000ms") for name, outcome in run.items()]))
        paths.append(p)
    return paths


def ingest_all(tmp_path, runs, commits):
    db = tmp_path / "h.db"
    for i, (p, c) in enumerate(zip(write_runs(tmp_path, runs), commits)):
        assert main(["ingest", str(p), "--db", str(db), "--run-key", f"k{i}", "--commit", c, "--branch", "main",
                     "--started-at", f"2026-01-01T00:00:{i:02d}+00:00"]) == 0
    return db


RUNS = [{"test_flaky": "pass", "test_broken": "pass", "test_ok": "pass"},
        {"test_flaky": "fail", "test_broken": "pass", "test_ok": "pass"},
        {"test_flaky": "pass", "test_broken": "fail", "test_ok": "pass"},
        {"test_flaky": "pass", "test_broken": "fail", "test_ok": "skip"},
        {"test_flaky": "pass", "test_broken": "fail", "test_ok": "pass"}]


def test_full_flow_reports_and_new_flaky_gate(tmp_path, capsys):
    db = ingest_all(tmp_path, RUNS, ["a", "a", "b", "c", "d"])
    q, html, md, js = (tmp_path / n for n in ("q.json", "out/r.html", "out/s.md", "out/r.json"))
    args = ["analyze", "--db", str(db), "--quarantine", str(q), "--html", str(html), "--md", str(md), "--json", str(js),
            "--fail-on", "new-flaky"]
    assert main(args) == 1, "a flaky test nobody has quarantined yet fails the gate"
    out = capsys.readouterr()
    assert "FLAKY NEW  tests.test_x::test_flaky" in out.out and "BROKEN tests.test_x::test_broken  failing since b" in out.out
    assert "new flaky tests: tests.test_x::test_flaky" in out.err
    assert [e["test_id"] for e in json.loads(q.read_text())["tests"]] == ["tests.test_x::test_flaky"]
    assert main(args) == 0, "once it is in the quarantine file the same flake no longer fails the gate"

    data = json.loads(js.read_text())
    assert data["counts"] == {"flaky": 1, "broken": 1, "recovered": 0, "insufficient": 0, "stable": 1}
    assert (data["runs"], data["flaky_red_runs"]) == (5, 1)
    page = html.read_text()
    assert page.startswith("<!DOCTYPE html>") and 'class="strip"' in page and "tests.test_x::test_flaky" in page
    assert 'title="run 2: failed"' in page and "Timed out Nms" in page
    text = md.read_text()
    assert "| `tests.test_x::test_flaky` | 20% |" in text and "`.F...`" in text and "### Broken" in text


def test_fail_on_modes(tmp_path):
    db = ingest_all(tmp_path, RUNS, ["a", "a", "b", "c", "d"])
    assert main(["analyze", "--db", str(db)]) == 0
    assert main(["analyze", "--db", str(db), "--fail-on", "flaky"]) == 1
    assert main(["analyze", "--db", str(db), "--fail-on", "broken"]) == 1
    clean = ingest_all(tmp_path / "c", [{"t": "pass"}] * 5, list("abcde")) if (tmp_path / "c").mkdir() is None else None
    assert main(["analyze", "--db", str(clean), "--fail-on", "flaky"]) == 0


def test_ingest_folder_and_duplicate_run(tmp_path, capsys):
    write_runs(tmp_path, RUNS[:2])
    db = tmp_path / "h.db"
    assert main(["ingest", str(tmp_path / "junit"), "--db", str(db), "--run-key", "k"]) == 0
    assert "6 results from 2 file(s)" in capsys.readouterr().out
    assert main(["ingest", str(tmp_path / "junit"), "--db", str(db), "--run-key", "k"]) == 0
    assert "already had run k" in capsys.readouterr().out


def test_quarantine_command_formats(tmp_path, capsys):
    q = tmp_path / "q.json"
    q.write_text(json.dumps({"tests": [{"test_id": "tests.test_x.TestY::test_z", "since": "2026-01-01", "reason": "r"}]}))
    main(["quarantine", str(q), "--format", "pytest-deselect"])
    assert capsys.readouterr().out.strip() == "--deselect=tests/test_x.py::TestY::test_z"
    main(["quarantine", str(q), "--format", "playwright"])
    assert capsys.readouterr().out.strip() == "--grep-invert=test_z"


def test_errors_exit_2(tmp_path, capsys):
    assert main(["analyze", "--db", str(tmp_path / "missing.db")]) == 2
    assert main(["ingest", str(tmp_path / "nope.xml"), "--db", str(tmp_path / "h.db"), "--run-key", "k"]) == 2
    bad = tmp_path / "bad.xml"; bad.write_text("<nope")
    assert main(["ingest", str(bad), "--db", str(tmp_path / "h.db"), "--run-key", "k"]) == 2
    assert "not valid XML" in capsys.readouterr().err
