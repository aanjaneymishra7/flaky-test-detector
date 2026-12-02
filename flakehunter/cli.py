"""flakehunter command line.

  flakehunter ingest  --db history.db --run-key $GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT --commit $GITHUB_SHA reports/*.xml
  flakehunter analyze --db history.db --html flaky.html --md summary.md --quarantine quarantine.json --fail-on new-flaky
  flakehunter quarantine quarantine.json --format playwright
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__, quarantine, report
from .analyze import BROKEN, FLAKY, analyze
from .junit import parse
from .store import Store


def _xml_files(paths: list[str]) -> list[Path]:
    out = []
    for p in map(Path, paths):
        if p.is_dir():
            out += sorted(p.rglob("*.xml"))
        elif p.exists():
            out.append(p)
        else:
            raise FileNotFoundError(f"{p}: no such file or directory")
    if not out:
        raise FileNotFoundError("no JUnit XML files found")
    return out


def cmd_ingest(a) -> int:
    files = _xml_files(a.files)
    results = [r for f in files for r in parse(f)]
    store = Store(a.db)
    added = store.ingest(a.run_key, results, a.commit, a.branch, a.started_at)
    print(f"flakehunter: {'stored' if added else 'already had'} run {a.run_key}: {len(results)} results from {len(files)} file(s); "
          f"{store.run_count()} runs in {a.db}")
    if a.keep:
        store.prune(a.keep)
    store.close()
    return 0


def cmd_analyze(a) -> int:
    if not Path(a.db).exists():
        raise FileNotFoundError(f"{a.db}: no history database (run 'flakehunter ingest' first)")
    store = Store(a.db)
    r = analyze(store.history(a.branch), a.min_runs)
    store.close()
    new: list[str] = []
    if a.quarantine:
        previous = quarantine.load(a.quarantine)
        q = quarantine.build(r, a.quarantine_min_score, previous)
        new = quarantine.new_entries(q, previous)
        _write(a.quarantine, __import__("json").dumps(q, indent=2) + "\n")
    print(report.console(r, new))
    for path, render in ((a.html, lambda: report.to_html(r, new)), (a.md, lambda: report.markdown(r, new)), (a.json, lambda: report.to_json(r))):
        if path:
            _write(path, render())
    if a.fail_on == "flaky" and r.by_verdict(FLAKY):
        return 1
    if a.fail_on == "new-flaky" and new:
        print(f"flakehunter: new flaky tests: {', '.join(new)}", file=sys.stderr)
        return 1
    if a.fail_on == "broken" and r.by_verdict(BROKEN):
        return 1
    return 0


def cmd_quarantine(a) -> int:
    q = quarantine.load(a.file)
    if a.format == "playwright":
        pattern = quarantine.playwright_grep_invert(q)
        print(f"--grep-invert={pattern}" if pattern else "")
    elif a.format == "pytest-deselect":
        print(" ".join(quarantine.pytest_deselect_args(q)))
    else:
        for e in q["tests"]:
            print(f"{e['test_id']}\t{e['since']}\t{e['reason']}")
    return 0


def _write(path: str, text: str) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(text, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="flakehunter", description="Find flaky tests from JUnit XML history.")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    i = sub.add_parser("ingest", help="store one CI run's JUnit XML")
    i.add_argument("files", nargs="+", help="JUnit XML files or folders of them")
    i.add_argument("--db", default="flake-history.db")
    i.add_argument("--run-key", required=True, help="unique per CI run, e.g. $GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT")
    i.add_argument("--commit", default="", help="commit SHA the run tested")
    i.add_argument("--branch", default="")
    i.add_argument("--started-at", default=None, help="ISO timestamp (default: now); runs are ordered by it")
    i.add_argument("--keep", type=int, default=0, help="after ingesting, keep only the newest N runs")
    i.set_defaults(fn=cmd_ingest)

    n = sub.add_parser("analyze", help="classify every test and write reports")
    n.add_argument("--db", default="flake-history.db")
    n.add_argument("--branch", default=None, help="only use runs from this branch")
    n.add_argument("--min-runs", type=int, default=5, help="runs needed before judging a test without direct proof (default 5)")
    n.add_argument("--html"); n.add_argument("--md"); n.add_argument("--json")
    n.add_argument("--quarantine", help="read and update this quarantine file")
    n.add_argument("--quarantine-min-score", type=int, default=0)
    n.add_argument("--fail-on", choices=["never", "flaky", "new-flaky", "broken"], default="never")
    n.set_defaults(fn=cmd_analyze)

    q = sub.add_parser("quarantine", help="print the quarantine list for a test runner")
    q.add_argument("file")
    q.add_argument("--format", choices=["list", "playwright", "pytest-deselect"], default="list")
    q.set_defaults(fn=cmd_quarantine)

    a = ap.parse_args(argv)
    try:
        return a.fn(a)
    except (OSError, ValueError) as e:
        print(f"flakehunter: {e}", file=sys.stderr)
        return 2
