"""Read JUnit XML as written by pytest, Playwright, Jest (jest-junit), Maven Surefire and most CI tools."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree as ET

PASS, FAIL, SKIP = "pass", "fail", "skip"


@dataclass
class TestResult:
    test_id: str          # "<classname>::<name>", stable across runs
    outcome: str          # pass | fail | skip
    duration: float       # seconds
    message: str = ""     # failure/error message, first line of the body if there is no message attribute
    kind: str = ""        # "failure" or "error" for fails


def _message(el: ET.Element) -> str:
    msg = (el.get("message") or "").strip()
    if not msg and el.text:
        msg = next((ln.strip() for ln in el.text.splitlines() if ln.strip()), "")
    return msg[:500]


def parse(source: str | Path) -> list[TestResult]:
    """Every <testcase> in the file, in document order. A test that appears more than once (retries) is kept each time."""
    try:
        root = ET.parse(source).getroot()
    except ET.ParseError as e:
        raise ValueError(f"{source}: not valid XML ({e})") from None
    if root.tag not in ("testsuites", "testsuite"):
        raise ValueError(f"{source}: root element is <{root.tag}>, expected <testsuites> or <testsuite>")
    out = []
    for case in root.iter("testcase"):
        name = case.get("name") or "<unnamed>"
        classname = case.get("classname") or case.get("file") or ""
        test_id = f"{classname}::{name}" if classname else name
        try:
            duration = float(case.get("time") or 0)
        except ValueError:
            duration = 0.0
        failed = case.find("failure")
        errored = case.find("error")
        if failed is not None or errored is not None:
            el = failed if failed is not None else errored
            out.append(TestResult(test_id, FAIL, duration, _message(el), el.tag))
        elif case.find("skipped") is not None:
            out.append(TestResult(test_id, SKIP, duration))
        else:
            out.append(TestResult(test_id, PASS, duration))
    return out
