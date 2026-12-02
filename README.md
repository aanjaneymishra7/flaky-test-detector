# flakehunter: find, prove and quarantine flaky tests

![CI](https://github.com/aanjaneymishra7/flaky-test-detector/actions/workflows/ci.yml/badge.svg)

A flaky test passes and fails on the same code. It turns builds red for no reason, teaches the team to hit "re-run", and hides real regressions. `flakehunter` reads the JUnit XML your test runner already writes, keeps a history of every CI run in one SQLite file, and tells you which tests are flaky, how you know, and which ones are real regressions instead.

![Flaky test dashboard](docs/report.png)

It works with any runner that writes JUnit XML: pytest, Playwright, Jest (jest-junit), Maven Surefire, Cypress, Go (go-junit-report) and so on. It has no runtime dependencies.

## The verdicts

| Verdict | Rule |
|---|---|
| **flaky (proven)** | the test passed and failed **on the same commit**, or failed and then passed on a retry **within one run**. No code changed, so the test is nondeterministic. |
| **flaky (suspected)** | failures come and go in two or more separate streaks across different commits |
| **broken** | failing on every run since one commit: a real regression. The report names the commit where it started. |
| **recovered** | one streak of failures that ended: looks like a regression that was fixed |
| **insufficient** | failed, but there are fewer than `--min-runs` runs and no proof either way |
| **stable** / **skipped** | never failed / only ever skipped |

Telling "flaky" apart from "broken" is the core of the tool. A test that starts failing at commit `c0ffee06` and never passes again is not flaky, and quarantining it would hide a real bug.

For each test it also reports:

- **fail rate** across all attempts, with a 95% Wilson interval (a 1-in-3 failure over 3 runs is very different from 100-in-300);
- **score** (0–100): how often consecutive attempts flip between pass and fail. A test that alternates scores 100; a test that broke once scores near 0;
- **failure signatures**: messages with numbers, timestamps, UUIDs and memory addresses blanked, so "Timed out 5000ms" and "Timed out 7500ms" group together;
- **p95 duration** and a pass/fail **timeline** of every run.

For the suite as a whole it counts **red builds caused only by flaky tests** (every failing test in that run was flaky) and **builds that only went green after a retry**. This is the number that justifies fixing them.

## Quarantine

`flakehunter analyze --quarantine quarantine.json` writes the flaky tests to a JSON file (and keeps each test's original "since" date). Commit it, then:

- **pytest**: the bundled plugin is registered automatically. `pytest --flake-quarantine quarantine.json` still runs quarantined tests, so history keeps collecting, but marks them `xfail(strict=False)`. A quarantined failure cannot fail the build; a quarantined pass shows as `xpassed`. Other failures still fail the build.
- **Playwright**: `npx playwright test $(flakehunter quarantine quarantine.json --format playwright)` adds a `--grep-invert` pattern with each title regex-escaped.
- **Anything else**: `--format pytest-deselect` or `--format list`.

`--fail-on new-flaky` fails CI only when a test becomes flaky that is not already quarantined. That makes it a gate on *introducing* flakiness, not a punishment for flakiness the team already knows about.

## Using it in CI

```yaml
- uses: actions/cache@v4
  with:
    path: flake-history.db
    key: flake-history-${{ github.run_id }}
    restore-keys: flake-history-

- run: pytest --junitxml=reports/junit.xml --flake-quarantine quarantine.json || true

- run: |
    flakehunter ingest reports/ --run-key "$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT" \
      --commit "$GITHUB_SHA" --branch "$GITHUB_REF_NAME" --keep 300
    flakehunter analyze --branch main --quarantine quarantine.json \
      --html flaky.html --md flaky.md --fail-on new-flaky
    cat flaky.md >> "$GITHUB_STEP_SUMMARY"
```

`--run-key` makes ingestion idempotent, so a re-run CI job is not counted twice. `--keep` prunes old runs so the window follows the suite as it is now. A test that appears more than once in one JUnit file (Playwright with `retries`, pytest-rerunfailures) is stored as separate attempts, which is what makes "failed then passed on retry" detectable.

## The demo

`demo/suite` is a small pytest suite with three genuinely flaky tests and one real regression:

| Test | Why |
|---|---|
| `test_price_cache_ready` | a fixed 50 ms sleep races with a 0–60 ms background thread |
| `test_recommended_is_first_tag` | depends on `set` ordering, which changes with Python's per-process hash seed |
| `test_split_bill_random_group` | random test data occasionally picks 0 people |
| `test_free_shipping_over_500` | **not flaky**: from build 6 on the shipping threshold is changed by mistake |

`demo/run_history.sh` runs the suite twice for each of 10 simulated commits (20 runs), ingests every run and writes the reports to `out/`. The flaky tests are proven flaky by same-commit conflicts. The shipping test is reported as broken since `c0ffee06`, and is not quarantined. Because the flakes are real, which of them show up varies run to run, just as in a real CI history.

```bash
pip install -e ".[dev]"
bash demo/run_history.sh out
open out/flaky-report.html
```

## How it is tested

32 tests, all on deterministic synthetic histories:

- JUnit parsing for pytest and Playwright shapes, `<error>` vs `<failure>`, skips, retries, messages taken from the body, broken files;
- the store: idempotent ingest, retries as attempts, ordering by start time rather than insert order, branch filter, pruning;
- every verdict, `broken_since`, the min-runs rule, skip handling, flip score, Wilson interval, failure signatures, and the red-build counts;
- quarantine merging, the Playwright pattern, pytest node-id conversion, and the pytest plugin run in a real nested pytest session (via `pytester`);
- the CLI end to end, including the `new-flaky` gate failing once and passing after the test is quarantined.

The suite was mutation-checked: 16 deliberate bugs were planted (for example "same-commit conflicts ignored", "broken_since off by one", "history read in insert order", "quarantine made strict") and every one made the tests fail.

CI runs the tests on Python 3.10 and 3.12, then runs the demo history, checks the regression is classified as broken (since `c0ffee06`) and the stable tests as stable, posts the Markdown summary to the job page, and uploads the HTML report.

## Layout

```
flakehunter/
  junit.py          parse JUnit XML
  store.py          SQLite run history
  analyze.py        verdicts, scores, signatures, suite metrics
  quarantine.py     quarantine file, Playwright/pytest filters
  pytest_plugin.py  --flake-quarantine
  report.py         console, Markdown, JSON, HTML
  cli.py            ingest / analyze / quarantine
demo/               flaky demo suite + history script
tests/
```
