"""Build JUnit XML and run histories for tests."""
from __future__ import annotations

from flakehunter.junit import TestResult


def junit(cases: list[tuple], suite: str = "pytest") -> str:
    """cases: (classname, name, outcome[, message]) with outcome in pass/fail/error/skip."""
    body = []
    for c in cases:
        cls, name, outcome, msg = (*c, "boom")[:4]
        inner = {"pass": "", "fail": f'<failure message="{msg}">trace</failure>', "error": f'<error message="{msg}"/>',
                 "skip": '<skipped message="nope"/>'}[outcome]
        body.append(f'<testcase classname="{cls}" name="{name}" time="0.25">{inner}</testcase>')
    return f'<?xml version="1.0"?><testsuites><testsuite name="{suite}">{"".join(body)}</testsuite></testsuites>'


def results(spec: str, test_id: str = "m::t", message: str = "boom") -> list[TestResult]:
    """'PF' -> one attempt passing then one failing (attempts of the same test in one run)."""
    return [TestResult(test_id, {"P": "pass", "F": "fail", "S": "skip"}[ch], 0.1, message if ch == "F" else "") for ch in spec]


def history(store, runs: list[str], test_id: str = "m::t", commits: list[str] | None = None, message: str = "boom"):
    """runs: one string per run, e.g. ['P', 'F', 'FP'] (FP = failed then passed on retry)."""
    for i, spec in enumerate(runs):
        commit = commits[i] if commits else f"c{i:03d}"
        store.ingest(f"run{i}-{test_id}", results(spec, test_id, message), commit, "main", f"2026-01-01T00:{i // 60:02d}:{i % 60:02d}+00:00")
