from pipeline import submission


def _rows(draft, **kw):
    base = dict(blockers=[], warnings=[], lint_res={}, limit=8, pages=7)
    base.update(kw)
    return submission.check(draft, **base)


GOOD = "## Abstract\n" + "word " * 150 + "\n## Introduction\nx\n## Review Method\nx\n## Approach\nx\n## Conclusion\nx\n## References\n"


def test_good_draft_has_no_fix():
    assert not [r for r in _rows(GOOD) if r[0] == "FIX"]


def test_missing_sections_page_limit_and_blockers_fail():
    rows = _rows("## Abstract\nshort\n## Introduction\nx\n", blockers=["lint: X: 1"], pages=12)
    fixes = {r[1] for r in rows if r[0] == "FIX"}
    assert "Quality gate (lint + review)" in fixes and "Page limit 8" in fixes and "Section present: Conclusion" in fixes


def test_render_verdict():
    assert "NOT READY" in submission.render([("FIX", "a", "b")])
    assert "READY" in submission.render([("OK", "a", "")]) and "NOT READY" not in submission.render([("OK", "a", "")])
