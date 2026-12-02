import json
import re

from flakehunter import quarantine
from flakehunter.analyze import analyze
from flakehunter.pytest_plugin import junit_id_to_nodeid, nodeid_to_junit_id
from flakehunter.store import Store
from helpers import history

pytest_plugins = ["pytester"]


def _report(tmp_path):
    s = Store(tmp_path / "h.db")
    history(s, ["P", "FP", "P", "P", "P"], test_id="tests.test_a::test_once")
    history(s, ["F", "P", "F", "P", "F", "P"], test_id="tests.test_b.TestB::test_often")
    history(s, ["P"] * 5, test_id="tests.test_c::test_fine")
    return analyze(s.history())


def test_build_keeps_original_since_and_filters_by_score(tmp_path):
    r = _report(tmp_path)
    q = quarantine.build(r)
    assert [e["test_id"] for e in q["tests"]] == ["tests.test_a::test_once", "tests.test_b.TestB::test_often"]
    prev = {"tests": [{"test_id": "tests.test_a::test_once", "since": "2025-01-01"}]}
    q2 = quarantine.build(r, previous=prev)
    assert q2["tests"][0]["since"] == "2025-01-01"
    assert quarantine.new_entries(q2, prev) == ["tests.test_b.TestB::test_often"]
    assert [e["test_id"] for e in quarantine.build(r, min_score=90)["tests"]] == ["tests.test_b.TestB::test_often"]


def test_load_missing_and_invalid(tmp_path):
    assert quarantine.load(tmp_path / "none.json") == {"version": 1, "tests": []}
    bad = tmp_path / "bad.json"; bad.write_text("[1, 2]")
    try:
        quarantine.load(bad)
        raise AssertionError("expected ValueError")
    except ValueError:
        pass


def test_playwright_pattern_escapes_titles():
    q = {"tests": [{"test_id": "cart.spec.ts::Cart › adds (2) items"}, {"test_id": "x.spec.ts::a.b"}]}
    pattern = quarantine.playwright_grep_invert(q)
    assert re.search(pattern, "Cart › adds (2) items") and re.search(pattern, "a.b")
    assert not re.search(pattern, "axb") and not re.search(pattern, "Cart › adds 2 items")


def test_nodeid_and_junit_id_round_trip():
    for nodeid in ["tests/test_cart.py::test_add", "tests/unit/test_cart.py::TestCart::test_add[2-x]", "test_x.py::TestA::TestB::test_y"]:
        assert junit_id_to_nodeid(nodeid_to_junit_id(nodeid)) == nodeid
    assert nodeid_to_junit_id("tests/test_cart.py::TestCart::test_add") == "tests.test_cart.TestCart::test_add"


def test_pytest_plugin_xfails_only_quarantined_tests(pytester):
    pytester.makepyfile(test_mod="""
        def test_quarantined(): assert False, "flaky"
        def test_real_failure(): assert False
        def test_ok(): pass
    """)
    q = pytester.path / "q.json"
    q.write_text(json.dumps({"tests": [{"test_id": "test_mod::test_quarantined", "since": "2026-01-01", "reason": "r"}]}))
    res = pytester.runpytest("--flake-quarantine", str(q))
    res.assert_outcomes(passed=1, failed=1, xfailed=1)
    pytester.makepyfile(test_mod="""
        def test_quarantined(): assert False, "flaky"
        def test_ok(): pass
    """)
    pytester.runpytest("--flake-quarantine", str(q)).assert_outcomes(passed=1, xfailed=1)
    assert pytester.runpytest("--flake-quarantine", str(q)).ret == 0, "quarantined failure keeps the build green"
    pytester.runpytest().assert_outcomes(passed=1, failed=1)


def test_quarantined_test_that_passes_does_not_fail_the_build(pytester):
    pytester.makepyfile(test_mod="def test_quarantined(): pass")
    q = pytester.path / "q.json"
    q.write_text(json.dumps({"tests": [{"test_id": "test_mod::test_quarantined", "since": "2026-01-01", "reason": "r"}]}))
    res = pytester.runpytest("--flake-quarantine", str(q))
    res.assert_outcomes(xpassed=1)
    assert res.ret == 0
