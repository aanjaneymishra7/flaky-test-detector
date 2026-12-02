"""The quarantine list: flaky tests that should not block a build until someone fixes them."""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

from .analyze import FLAKY, Report


def build(report: Report, min_score: int = 0, previous: dict | None = None) -> dict:
    """Flaky tests at or above min_score. Tests already quarantined keep their original 'since' date."""
    prev = {e["test_id"]: e for e in (previous or {}).get("tests", [])}
    entries = []
    for t in report.by_verdict(FLAKY):
        if t.score < min_score:
            continue
        entries.append({"test_id": t.test_id, "since": prev.get(t.test_id, {}).get("since", date.today().isoformat()),
                        "fail_rate": round(t.fail_rate, 3), "score": t.score, "reason": t.proof})
    return {"version": 1, "tests": sorted(entries, key=lambda e: e["test_id"])}


def load(path: str | Path) -> dict:
    p = Path(path)
    if not p.exists():
        return {"version": 1, "tests": []}
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("tests"), list):
        raise ValueError(f"{path}: not a flakehunter quarantine file")
    return data


def new_entries(current: dict, previous: dict) -> list[str]:
    old = {e["test_id"] for e in previous.get("tests", [])}
    return [e["test_id"] for e in current["tests"] if e["test_id"] not in old]


def playwright_grep_invert(q: dict) -> str:
    """A --grep-invert pattern that skips quarantined Playwright tests (matched on the test title)."""
    titles = [e["test_id"].split("::", 1)[-1] for e in q["tests"]]
    return "|".join(re.escape(t) for t in titles)


def pytest_deselect_args(q: dict) -> list[str]:
    """--deselect arguments for pytest, rebuilt from JUnit ids (classname 'pkg.mod.Class' + name)."""
    from .pytest_plugin import junit_id_to_nodeid
    return [f"--deselect={junit_id_to_nodeid(e['test_id'])}" for e in q["tests"]]
