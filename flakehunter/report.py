"""Console, Markdown (for GitHub job summaries / PR comments), JSON and a self-contained HTML dashboard."""
from __future__ import annotations

import html
import json
from dataclasses import asdict

from .analyze import BROKEN, FLAKY, INSUFFICIENT, RECOVERED, STABLE, Report, TestStats


def headline(r: Report) -> str:
    flaky = len(r.by_verdict(FLAKY))
    if not r.runs:
        return "No runs recorded yet."
    if not flaky:
        return f"No flaky tests across {r.runs} runs."
    s = f"{flaky} flaky test{'s' * (flaky != 1)} across {r.runs} runs"
    if r.flaky_red_runs:
        s += f"; they alone turned {r.flaky_red_runs} build{'s' * (r.flaky_red_runs != 1)} red"
    if r.retried_runs:
        s += f", and {r.retried_runs} more only went green after a retry"
    return s + "."


def counts(r: Report) -> dict[str, int]:
    return {v: len(r.by_verdict(v)) for v in (FLAKY, BROKEN, RECOVERED, INSUFFICIENT, STABLE)}


def console(r: Report, new: list[str] | None = None) -> str:
    c = counts(r)
    lines = [f"flakehunter: {len(r.tests)} tests, {r.runs} runs | " + ", ".join(f"{n} {v}" for v, n in c.items()), headline(r)]
    for t in r.by_verdict(FLAKY):
        tag = " NEW" if new and t.test_id in new else ""
        lines.append(f"  FLAKY{tag}  {t.test_id}")
        lines.append(f"      fails {t.fail_rate:.0%} of attempts, score {t.score}, {t.proof}")
        lines.append(f"      history {t.timeline}")
        if t.signatures:
            lines.append(f"      most common failure: {t.signatures[0][0]}")
    for t in r.by_verdict(BROKEN):
        lines.append(f"  BROKEN {t.test_id}  failing since {t.broken_since[:12]}  history {t.timeline}")
    return "\n".join(lines)


def markdown(r: Report, new: list[str] | None = None) -> str:
    c = counts(r)
    out = ["## Flaky test report", "", headline(r), "",
           "| Flaky | Broken | Recovered | Not enough data | Stable |", "|---|---|---|---|---|",
           f"| {c[FLAKY]} | {c[BROKEN]} | {c[RECOVERED]} | {c[INSUFFICIENT]} | {c[STABLE]} |", ""]
    flaky = r.by_verdict(FLAKY)
    if flaky:
        out += ["### Flaky", "", "| Test | Fails | Score | Why | History (oldest → newest) |", "|---|---|---|---|---|"]
        for t in flaky:
            name = f"`{t.test_id}`" + (" **new**" if new and t.test_id in new else "")
            out.append(f"| {name} | {t.fail_rate:.0%} | {t.score} | {t.proof} | `{t.timeline}` |")
        out.append("")
    broken = r.by_verdict(BROKEN)
    if broken:
        out += ["### Broken (real regressions)", "", "| Test | Failing since | Failure |", "|---|---|---|"]
        for t in broken:
            out.append(f"| `{t.test_id}` | `{t.broken_since[:12]}` | {t.signatures[0][0] if t.signatures else ''} |")
        out.append("")
    out.append("History: `.` pass, `F` fail, `R` passed on retry, `s` skipped.")
    return "\n".join(out)


def to_json(r: Report) -> str:
    return json.dumps({"runs": r.runs, "red_runs": r.red_runs, "flaky_red_runs": r.flaky_red_runs,
                       "retried_runs": r.retried_runs, "counts": counts(r), "tests": [asdict(t) for t in r.tests]}, indent=2)


_CELL = {".": ("p", "passed"), "F": ("f", "failed"), "R": ("r", "failed, then passed on retry"), "s": ("s", "skipped")}


def _strip(t: TestStats) -> str:
    cells = "".join(f'<i class="{_CELL[ch][0]}" title="run {i + 1}: {_CELL[ch][1]}"></i>' for i, ch in enumerate(t.timeline))
    return f'<span class="strip" role="img" aria-label="history: {html.escape(t.timeline)}">{cells}</span>'


def _row(t: TestStats, new: list[str]) -> str:
    e = html.escape
    sig = "".join(f"<li><code>{e(s)}</code> <span class=n>×{n}</span></li>" for s, n in t.signatures)
    detail = t.proof or (f"failing since {t.broken_since[:12]}" if t.broken_since else "")
    badge = ' <span class="new">new</span>' if t.test_id in new else ""
    lo, hi = t.fail_rate_ci
    return (f'<tr class="{t.verdict}"><td class="name"><code>{e(t.test_id)}</code>{badge}'
            f'<div class="why">{e(detail)}</div>{f"<ul>{sig}</ul>" if sig else ""}</td>'
            f'<td class="num" title="95% interval {lo:.0%}–{hi:.0%}">{t.fail_rate:.0%}</td>'
            f'<td class="num">{t.score}</td><td class="num">{t.p95_duration:.2f}s</td><td>{_strip(t)}</td></tr>')


def to_html(r: Report, new: list[str] | None = None) -> str:
    new = new or []
    c = counts(r)
    sections = []
    for verdict, title, blurb in [
        (FLAKY, "Flaky", "Passed and failed without a code change. Quarantine or fix these first."),
        (BROKEN, "Broken", "Failing on every run since a specific commit. These are real regressions, not flakes."),
        (RECOVERED, "Recovered", "Failed for one stretch of runs and then passed again."),
        (INSUFFICIENT, "Not enough data", "Failed at least once, but there are too few runs to tell why."),
    ]:
        rows = r.by_verdict(verdict)
        if rows:
            sections.append(f'<section><h2>{title} <span class=count>{len(rows)}</span></h2><p class=blurb>{blurb}</p>'
                            f'<table><thead><tr><th>Test</th><th class="num c">Fails</th><th class="num c">Score</th>'
                            f'<th class="num c">p95</th><th class=h>History, oldest first</th></tr></thead>'
                            f'<tbody>{"".join(_row(t, new) for t in rows)}</tbody></table></section>')
    stable = r.by_verdict(STABLE)
    if stable:
        items = "".join(f"<li><code>{html.escape(t.test_id)}</code></li>" for t in stable)
        sections.append(f"<section><details><summary>{len(stable)} stable tests</summary><ul class=plain>{items}</ul></details></section>")
    stats = "".join(f"<div><b>{n}</b><span>{label}</span></div>" for n, label in [
        (r.runs, "runs analysed"), (c[FLAKY], "flaky tests"), (r.flaky_red_runs, "red builds caused only by flakes"),
        (r.retried_runs, "builds saved by a retry"), (c[BROKEN], "broken tests")])
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Flaky test report</title>
<style>
:root{{--ink:#1c2430;--muted:#5d6878;--line:#e2e5ea;--bg:#f6f7f9;--card:#fff;--pass:#3a9a64;--fail:#cf3f2e;--retry:#e0a21b;--skip:#c4cad3;--accent:#2b4c9b}}
*{{box-sizing:border-box}}body{{margin:0;font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;color:var(--ink);background:var(--bg)}}
main{{max-width:1100px;margin:0 auto;padding:40px 24px 64px}}
h1{{font-size:28px;line-height:1.2;margin:0 0 6px;font-weight:650;max-width:30ch}}
.sub{{color:var(--muted);margin:0 0 28px}}
.stats{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:1px;background:var(--line);border:1px solid var(--line);border-radius:6px;overflow:hidden;margin-bottom:36px}}
.stats div{{background:var(--card);padding:14px 16px}}.stats b{{display:block;font-size:26px;font-weight:650}}.stats span{{color:var(--muted);font-size:13px}}
h2{{font-size:19px;margin:0 0 2px}}.count{{color:var(--muted);font-weight:400}}.blurb{{color:var(--muted);margin:0 0 12px;font-size:14px}}
section{{margin-bottom:36px}}table{{width:100%;table-layout:fixed;border-collapse:collapse;background:var(--card);border:1px solid var(--line)}}
th,td{{text-align:left;padding:10px 12px;border-bottom:1px solid var(--line);vertical-align:top}}th{{font-size:12px;color:var(--muted);font-weight:600}}
.num{{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}}
code{{font:13px/1.4 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;overflow-wrap:anywhere}}
.why{{color:var(--muted);font-size:13px;margin-top:2px}}td ul{{margin:6px 0 0;padding-left:18px;font-size:12px;color:var(--muted)}}.n{{color:var(--muted)}}
.new{{background:var(--fail);color:#fff;border-radius:3px;font-size:11px;padding:1px 5px;margin-left:6px;font-weight:600}}
.strip{{display:flex;gap:2px;overflow-x:auto;padding-bottom:2px}}.strip i{{flex:0 0 auto}}th.h{{width:250px}}th.c{{width:72px}}.strip i{{width:9px;height:18px;border-radius:1.5px;display:block}}
.strip .p{{background:var(--pass)}}.strip .f{{background:var(--fail)}}.strip .r{{background:var(--retry)}}.strip .s{{background:var(--skip)}}
tr.flaky td.name{{box-shadow:inset 3px 0 var(--retry)}}tr.broken td.name{{box-shadow:inset 3px 0 var(--fail)}}
.legend{{display:flex;gap:16px;font-size:13px;color:var(--muted);margin:-20px 0 32px;flex-wrap:wrap}}.legend i{{display:inline-block;width:9px;height:14px;border-radius:1.5px;vertical-align:-2px;margin-right:5px}}
details summary{{cursor:pointer;font-weight:600}}ul.plain{{columns:2;font-size:13px}}
@media (max-width:700px){{th:nth-child(3),td:nth-child(3),th:nth-child(4),td:nth-child(4){{display:none}}ul.plain{{columns:1}}}}
</style></head><body><main>
<h1>{html.escape(headline(r))}</h1>
<p class=sub>{len(r.tests)} tests, {r.runs} runs. A test is flaky when it passes and fails on the same code; broken when it fails every run since one commit.</p>
<div class=stats>{stats}</div>
<div class=legend><span><i style="background:var(--pass)"></i>passed</span><span><i style="background:var(--fail)"></i>failed</span><span><i style="background:var(--retry)"></i>passed on retry</span><span><i style="background:var(--skip)"></i>skipped</span></div>
{"".join(sections)}
</main></body></html>"""
