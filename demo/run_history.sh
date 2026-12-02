#!/usr/bin/env bash
# Simulates CI history: 10 builds (commits), each run twice, then analyses it.
# Usage: demo/run_history.sh [out-dir]
set -euo pipefail
OUT="${1:-out}"
rm -rf "$OUT"; mkdir -p "$OUT"
DB="$OUT/history.db"
for build in $(seq 1 10); do
  for attempt in 1 2; do
    DEMO_BUILD=$build python -m pytest demo/suite -q -p no:cacheprovider -p no:flakehunter \
      --junitxml "$OUT/junit/b$build-a$attempt.xml" >/dev/null || true
    flakehunter ingest "$OUT/junit/b$build-a$attempt.xml" --db "$DB" --run-key "b$build-a$attempt" \
      --commit "$(printf 'c0ffee%02d' "$build")" --branch main --started-at "2026-11-$(printf '%02d' "$build")T10:0${attempt}:00+00:00" >/dev/null
  done
done
flakehunter analyze --db "$DB" --html "$OUT/flaky-report.html" --md "$OUT/summary.md" --json "$OUT/report.json" \
  --quarantine "$OUT/quarantine.json"
