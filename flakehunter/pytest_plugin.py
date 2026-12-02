"""pytest plugin: run quarantined tests but never let them fail the build.

    pytest --flake-quarantine quarantine.json

A quarantined test is marked xfail(strict=False): if it fails the build stays green and the report shows it as
xfailed; if it passes it shows as xpassed. It still runs, so the history keeps collecting data on it.
"""
from __future__ import annotations

import pytest


def nodeid_to_junit_id(nodeid: str) -> str:
    """tests/test_cart.py::TestCart::test_add[2] -> tests.test_cart.TestCart::test_add[2] (what --junitxml writes)."""
    parts = nodeid.split("::")
    module = parts[0][:-3] if parts[0].endswith(".py") else parts[0]
    classname = ".".join([module.replace("/", ".")] + parts[1:-1])
    return f"{classname}::{parts[-1]}"


def junit_id_to_nodeid(test_id: str) -> str:
    """Best-effort inverse of nodeid_to_junit_id. Assumes classes start with an upper-case letter."""
    classname, name = test_id.rsplit("::", 1)
    bits = classname.split(".")
    mod = [b for b in bits if not b[:1].isupper()]
    cls = [b for b in bits if b[:1].isupper()]
    return "::".join(["/".join(mod) + ".py", *cls, name])


def pytest_addoption(parser):
    parser.addoption("--flake-quarantine", default=None, help="flakehunter quarantine.json; listed tests cannot fail the run")


def pytest_collection_modifyitems(config, items):
    path = config.getoption("--flake-quarantine")
    if not path:
        return
    from .quarantine import load
    entries = {e["test_id"]: e for e in load(path)["tests"]}
    hits = 0
    for item in items:
        e = entries.get(nodeid_to_junit_id(item.nodeid))
        if e:
            hits += 1
            item.add_marker(pytest.mark.xfail(strict=False, reason=f"quarantined flaky test since {e['since']}: {e['reason']}"))
    config._flake_quarantined = hits


def pytest_report_header(config):
    if config.getoption("--flake-quarantine"):
        return f"flakehunter quarantine: {config.getoption('--flake-quarantine')}"
