from flakehunter.store import Store
from helpers import results


def test_ingest_is_idempotent_per_run_key(tmp_path):
    s = Store(tmp_path / "h.db")
    assert s.ingest("run-1", results("P"), "abc")
    assert not s.ingest("run-1", results("F"), "abc")
    assert s.run_count() == 1 and [a.outcome for a in s.history()["m::t"]] == ["pass"]


def test_repeated_test_in_one_run_becomes_attempts(tmp_path):
    s = Store(tmp_path / "h.db")
    s.ingest("r", results("FFP"), "abc")
    assert [(a.attempt, a.outcome) for a in s.history()["m::t"]] == [(1, "fail"), (2, "fail"), (3, "pass")]


def test_history_is_ordered_by_start_time_not_insert_order(tmp_path):
    s = Store(tmp_path / "h.db")
    s.ingest("late", results("F"), "c2", started_at="2026-02-02T00:00:00+00:00")
    s.ingest("early", results("P"), "c1", started_at="2026-01-01T00:00:00+00:00")
    assert [a.run_key for a in s.history()["m::t"]] == ["early", "late"]


def test_branch_filter_and_prune(tmp_path):
    s = Store(tmp_path / "h.db")
    for i in range(6):
        s.ingest(f"r{i}", results("P"), f"c{i}", "main" if i % 2 else "feature", f"2026-01-0{i + 1}T00:00:00+00:00")
    assert s.run_count("main") == 3 and len(s.history("feature")["m::t"]) == 3
    assert s.prune(4) == 2
    assert [a.run_key for a in s.history()["m::t"]] == ["r2", "r3", "r4", "r5"], "oldest runs and their results go"
    s.close()
    assert Store(tmp_path / "h.db").run_count() == 4, "persisted to disk"
