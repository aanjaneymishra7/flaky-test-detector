import pytest

from flakehunter.junit import parse
from helpers import junit


def test_outcomes_ids_durations_and_messages(tmp_path):
    f = tmp_path / "r.xml"
    f.write_text(junit([("tests.test_a.TestX", "test_ok", "pass"), ("tests.test_a", "test_bad", "fail", "assert 1 == 2"),
                        ("tests.test_a", "test_err", "error", "fixture blew up"), ("tests.test_a", "test_skip", "skip")]))
    r = parse(f)
    assert [(x.test_id, x.outcome, x.kind) for x in r] == [
        ("tests.test_a.TestX::test_ok", "pass", ""), ("tests.test_a::test_bad", "fail", "failure"),
        ("tests.test_a::test_err", "fail", "error"), ("tests.test_a::test_skip", "skip", "")]
    assert r[1].message == "assert 1 == 2" and r[0].duration == 0.25


def test_playwright_style_nested_suites_and_message_from_body(tmp_path):
    f = tmp_path / "pw.xml"
    f.write_text('''<testsuites><testsuite name="cart.spec.ts"><testsuite name="nested">
      <testcase name="Cart › adds an item" classname="cart.spec.ts" time="1.5">
        <failure type="FAILURE">
          Error: Timed out 5000ms waiting for expect(locator).toBeVisible()
          at cart.spec.ts:12
        </failure></testcase>
      <testcase name="Cart › adds an item" classname="cart.spec.ts" time="1.1"/>
    </testsuite></testsuite></testsuites>''')
    r = parse(f)
    assert [x.outcome for x in r] == ["fail", "pass"], "a retried test is kept once per attempt"
    assert r[0].message.startswith("Error: Timed out 5000ms") and r[0].test_id == "cart.spec.ts::Cart › adds an item"


def test_single_testsuite_root_and_missing_attributes(tmp_path):
    f = tmp_path / "s.xml"
    f.write_text('<testsuite><testcase name="t" time="abc"/><testcase/></testsuite>')
    assert [(x.test_id, x.duration) for x in parse(f)] == [("t", 0.0), ("<unnamed>", 0.0)]


def test_bad_files_are_rejected_with_a_clear_message(tmp_path):
    bad = tmp_path / "bad.xml"; bad.write_text("<testsuites><oops>")
    with pytest.raises(ValueError, match="not valid XML"):
        parse(bad)
    html = tmp_path / "x.xml"; html.write_text("<html/>")
    with pytest.raises(ValueError, match="expected <testsuites>"):
        parse(html)
