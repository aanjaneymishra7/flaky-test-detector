import pytest

from flakehunter.analyze import (BROKEN, FLAKY, INSUFFICIENT, RECOVERED, SKIPPED, STABLE, analyze, analyze_test, signature,
                                 wilson)
from flakehunter.store import Store
from helpers import history


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "h.db")
    yield s
    s.close()


def stats(store, runs, commits=None, min_runs=5, message="boom"):
    history(store, runs, commits=commits, message=message)
    return analyze_test("m::t", store.history()["m::t"], min_runs)


def test_never_failing_is_stable(store):
    t = stats(store, ["P"] * 8)
    assert (t.verdict, t.fail_rate, t.flips, t.score, t.timeline) == (STABLE, 0, 0, 0, "........")


def test_fail_then_pass_in_one_run_proves_flaky_even_with_little_history(store):
    t = stats(store, ["P", "FP"])
    assert t.verdict == FLAKY and t.retry_runs == 1 and "within the same run in 1 run" in t.proof
    assert t.timeline == ".R"


def test_pass_and_fail_on_the_same_commit_proves_flaky(store):
    t = stats(store, ["P", "F", "P", "P", "P", "P"], commits=["a", "a", "b", "c", "d", "e"])
    assert t.verdict == FLAKY and t.conflicting_commits == ["a"] and "same commit (a)" in t.proof


def test_failing_every_run_since_a_commit_is_broken_not_flaky(store):
    t = stats(store, ["P", "P", "P", "F", "F", "F"], commits=["a", "b", "c", "d", "e", "f"])
    assert (t.verdict, t.broken_since, t.timeline, t.proof) == (BROKEN, "d", "...FFF", "")


def test_always_failing_is_broken_since_the_first_run(store):
    t = stats(store, ["F"] * 5, commits=list("abcde"))
    assert (t.verdict, t.broken_since) == (BROKEN, "a")


def test_one_failing_streak_that_ended_is_recovered(store):
    assert stats(store, ["P", "P", "F", "F", "P", "P"]).verdict == RECOVERED


def test_separate_failure_streaks_on_different_commits_are_suspected_flaky(store):
    t = stats(store, ["P", "F", "P", "P", "F", "P"])
    assert t.verdict == FLAKY and "2 separate streaks" in t.proof and "suspected" in t.proof


def test_too_few_runs_without_proof_is_insufficient(store):
    assert stats(store, ["P", "F", "P"]).verdict == INSUFFICIENT
    assert stats(store, ["P", "F", "P"], min_runs=3).verdict != INSUFFICIENT


def test_skips_are_ignored_and_only_skips_is_skipped(store):
    t = stats(store, ["S", "P", "S", "P", "P", "P", "P"])
    assert (t.verdict, t.runs, t.timeline) == (STABLE, 5, "s.s....")
    s2 = Store(store.db.execute("PRAGMA database_list").fetchone()[2] + "2")
    history(s2, ["S", "S"])
    assert analyze_test("m::t", s2.history()["m::t"]).verdict == SKIPPED


def test_rates_and_score(store):
    t = stats(store, ["P", "F", "P", "F", "P"], commits=list("abcde"))
    assert t.fail_rate == pytest.approx(0.4) and t.flips == 4 and t.score == 100, "alternating = maximally unpredictable"
    lo, hi = t.fail_rate_ci
    assert lo < 0.4 < hi


def test_failure_signatures_group_messages_that_differ_only_in_numbers(store):
    t = stats(store, ["F", "P", "F", "P", "F"], message="x")
    assert t.signatures == [("x", 3)]
    assert signature("Timed out 5000ms at 2026-01-02T03:04:05Z, obj 0x7f3a, id 123e4567-e89b-42d3-a456-426614174000") == \
        "Timed out Nms at <time>, obj <addr>, id <uuid>"
    assert signature("Timed out 3000ms") == signature("Timed out 7500ms")
    assert signature("") == "<no message>"


def test_wilson_interval():
    assert wilson(0, 0) == (0, 0)
    lo, hi = wilson(1, 10)
    assert 0.01 < lo < 0.1 < hi < 0.45
    assert wilson(10, 10)[1] == pytest.approx(1.0)


def test_report_counts_red_builds_caused_only_by_flakes(tmp_path):
    s = Store(tmp_path / "h.db")
    # run0 green; run1 red only because of the flake; runs 2-4 red because of the real break (run3's flake passed on retry)
    rows = {"a::flaky": ["P", "F", "F", "FP", "P"], "a::broken": ["P", "P", "F", "F", "F"], "a::fine": ["P"] * 5}
    for i in range(5):
        from helpers import results
        res = [r for tid, runs in rows.items() for r in results(runs[i], tid)]
        s.ingest(f"run{i}", res, "same" if i < 2 else f"c{i}", "main", f"2026-01-01T00:00:0{i}+00:00")
    r = analyze(s.history())
    assert [t.verdict for t in r.tests] == [FLAKY, BROKEN, STABLE], "sorted: flaky, broken, stable"
    assert (r.runs, r.red_runs, r.flaky_red_runs, r.retried_runs) == (5, 4, 1, 1)
