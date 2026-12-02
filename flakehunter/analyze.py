"""Turn raw run history into a verdict per test.

Verdicts
  stable        never failed in the window
  flaky         proven: failed and passed on the same commit (or failed then passed on a retry in one run),
                or suspected: failures come and go in two or more separate streaks
  broken        failing in every run since a given commit (a real regression, not flakiness)
  recovered     failed for one streak, then passed again (looks like a regression that was fixed)
  insufficient  fewer runs than --min-runs and no proof either way
  skipped       only ever skipped
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field

from .junit import FAIL, PASS, SKIP
from .store import Attempt

STABLE, FLAKY, BROKEN, RECOVERED, INSUFFICIENT, SKIPPED = "stable", "flaky", "broken", "recovered", "insufficient", "skipped"
RETRY = "retry"   # a run in which the test failed and then passed on a retry

_NORMALIZERS = [
    (re.compile(r"0x[0-9a-fA-F]+"), "<addr>"),
    (re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I), "<uuid>"),
    (re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:?\d{2})?"), "<time>"),
    (re.compile(r"(?<![A-Za-z])\d+(\.\d+)?"), "N"),
    (re.compile(r"\s+"), " "),
]


def signature(message: str) -> str:
    """Failure message with the parts that change run to run (numbers, ids, timestamps) blanked, so similar failures group."""
    s = message.strip()
    for rx, rep in _NORMALIZERS:
        s = rx.sub(rep, s)
    return s[:160] or "<no message>"


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson score interval for a rate of k in n (better than k/n for small n)."""
    if n == 0:
        return 0.0, 0.0
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


def _p95(xs: list[float]) -> float:
    if not xs:
        return 0.0
    xs = sorted(xs)
    return xs[min(len(xs) - 1, math.ceil(0.95 * len(xs)) - 1)]


@dataclass
class TestStats:
    test_id: str
    verdict: str
    runs: int                       # runs where the test ran (not only skipped)
    passed_runs: int
    failed_runs: int                # failed on every attempt in the run
    retry_runs: int                 # failed, then passed on a retry
    attempts: int
    failed_attempts: int
    fail_rate: float                # failed attempts / attempts
    fail_rate_ci: tuple[float, float]
    flips: int                      # pass<->fail changes along the attempt sequence
    score: int                      # flip rate as 0-100: how unpredictable the test is
    proof: str                      # why it is flaky, if it is
    conflicting_commits: list[str]
    broken_since: str               # commit of the first failure of the current failing streak
    timeline: str                   # one char per run, oldest first: . pass, F fail, R retry, s skip
    signatures: list[tuple[str, int]] = field(default_factory=list)
    mean_duration: float = 0.0
    p95_duration: float = 0.0


def _run_outcomes(attempts: list[Attempt]) -> list[tuple[str, str, list[str]]]:
    """(run_key, commit, [outcomes of attempts]) per run, oldest first."""
    runs: dict[str, tuple[str, list[str]]] = {}
    for a in attempts:
        runs.setdefault(a.run_key, (a.commit, []))[1].append(a.outcome)
    return [(k, c, outs) for k, (c, outs) in runs.items()]


def _collapse(outs: list[str]) -> str:
    real = [o for o in outs if o != SKIP]
    if not real:
        return SKIP
    if all(o == PASS for o in real):
        return PASS
    if all(o == FAIL for o in real):
        return FAIL
    return RETRY if real[-1] == PASS else FAIL


def _streaks(seq: list[str]) -> int:
    """How many separate streaks of failing runs there are."""
    n, inside = 0, False
    for s in seq:
        if s == FAIL and not inside:
            n += 1
        inside = s == FAIL
    return n


def analyze_test(test_id: str, attempts: list[Attempt], min_runs: int = 5) -> TestStats:
    per_run = _run_outcomes(attempts)
    collapsed = [(key, commit, _collapse(outs)) for key, commit, outs in per_run]
    ran = [(key, commit, o) for key, commit, o in collapsed if o != SKIP]
    seq = [o for _, _, o in ran]
    timeline = "".join({PASS: ".", FAIL: "F", RETRY: "R", SKIP: "s"}[o] for _, _, o in collapsed)

    real_attempts = [a for a in attempts if a.outcome != SKIP]
    attempt_seq = [a.outcome for a in real_attempts]
    flips = sum(1 for x, y in zip(attempt_seq, attempt_seq[1:]) if x != y)
    failed_attempts = attempt_seq.count(FAIL)

    by_commit: dict[str, set[str]] = {}
    for a in real_attempts:
        if a.commit:
            by_commit.setdefault(a.commit, set()).add(a.outcome)
    conflicts = sorted(c for c, outs in by_commit.items() if outs == {PASS, FAIL})

    retry_runs = seq.count(RETRY)
    failed_runs = seq.count(FAIL)
    mixed_runs = sum(1 for _, _, outs in per_run if PASS in outs and FAIL in outs)
    proof, broken_since = "", ""
    if not seq:
        verdict = SKIPPED
    elif failed_attempts == 0:
        verdict = STABLE
    elif mixed_runs or conflicts:
        verdict = FLAKY
        parts = []
        if mixed_runs:
            parts.append(f"passed and failed within the same run in {mixed_runs} run{'s' * (mixed_runs > 1)}")
        if conflicts:
            parts.append(f"passed and failed on the same commit ({', '.join(c[:8] for c in conflicts[:3])})")
        proof = "; ".join(parts)
    elif len(ran) < min_runs:
        verdict = INSUFFICIENT
    elif seq[-1] == FAIL and _streaks(seq) == 1:
        verdict = BROKEN
        first = len(seq) - 1
        while first > 0 and seq[first - 1] == FAIL:
            first -= 1
        broken_since = ran[first][1] or ran[first][0]
    elif _streaks(seq) == 1:
        verdict = RECOVERED
    else:
        verdict = FLAKY
        proof = f"failed in {_streaks(seq)} separate streaks across different commits (suspected)"

    durations = [a.duration for a in real_attempts]
    sigs = Counter(signature(a.message) for a in real_attempts if a.outcome == FAIL).most_common(3)
    return TestStats(
        test_id=test_id, verdict=verdict, runs=len(seq), passed_runs=seq.count(PASS), failed_runs=failed_runs,
        retry_runs=retry_runs, attempts=len(attempt_seq), failed_attempts=failed_attempts,
        fail_rate=failed_attempts / len(attempt_seq) if attempt_seq else 0.0,
        fail_rate_ci=wilson(failed_attempts, len(attempt_seq)), flips=flips,
        score=round(100 * flips / (len(attempt_seq) - 1)) if len(attempt_seq) > 1 else 0,
        proof=proof, conflicting_commits=conflicts, broken_since=broken_since, timeline=timeline, signatures=sigs,
        mean_duration=sum(durations) / len(durations) if durations else 0.0, p95_duration=_p95(durations))


@dataclass
class Report:
    tests: list[TestStats]
    runs: int
    red_runs: int            # runs with at least one test failing on every attempt
    flaky_red_runs: int      # ...where every such test is flaky: the build went red for no real reason
    retried_runs: int        # runs that needed a retry to go green

    def by_verdict(self, verdict: str) -> list[TestStats]:
        return [t for t in self.tests if t.verdict == verdict]


ORDER = {FLAKY: 0, BROKEN: 1, RECOVERED: 2, INSUFFICIENT: 3, STABLE: 4, SKIPPED: 5}


def analyze(history: dict[str, list[Attempt]], min_runs: int = 5) -> Report:
    tests = [analyze_test(t, a, min_runs) for t, a in history.items()]
    tests.sort(key=lambda t: (ORDER[t.verdict], -t.fail_rate, -t.score, t.test_id))
    flaky = {t.test_id for t in tests if t.verdict == FLAKY}

    failing_by_run: dict[str, set[str]] = {}
    retried: set[str] = set()
    for test_id, attempts in history.items():
        for key, _, outs in _run_outcomes(attempts):
            failing_by_run.setdefault(key, set())
            o = _collapse(outs)
            if o == FAIL:
                failing_by_run[key].add(test_id)
            elif o == RETRY:
                retried.add(key)
    red = [ids for ids in failing_by_run.values() if ids]
    return Report(tests, len(failing_by_run), len(red), sum(1 for ids in red if ids <= flaky), len(retried))
