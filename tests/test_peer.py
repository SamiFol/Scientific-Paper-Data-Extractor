import json
from pipeline import config, peer, fixloop
from tests.test_fixloop import project, SHEET


def fake_reviewer(scores, issues_first):
    calls = {"n": 0}

    def call(model, contents, system, **k):
        if "REVISER" in system or "revise one section" in system:
            return "## Intro\n\nIt reaches 71% [Yao et al., 2023]. Clearer now."
        calls["n"] += 1
        i = calls["n"] - 1
        return json.dumps({"overall": scores[min(i, len(scores) - 1)], "recommendation": "weak reject", "summary": "s",
                           "scores": [{"criterion": "clarity", "score": 5, "reason": "r"}],
                           "issues": issues_first if i == 0 else []})
    return call


ISSUES = [{"section": "Intro", "severity": "major", "problem": "unclear", "fix": "clarify", "instruction": "clarify it"},
          {"section": "Whole paper", "severity": "major", "problem": "no new method", "fix": "needs_new_work",
           "instruction": "add an evaluated contribution"}]


def run_peer(tmp_path, monkeypatch, scores, issues):
    project(tmp_path)
    config.DRAFT_FILE.write_text(config.DRAFT_FILE.read_text().replace("93%", "71%"))
    (config.SECTIONS_DIR / "01_intro.md").write_text("## Intro\n\nIt reaches 71% [Yao et al., 2023].")
    fixloop.rebuild([dict(SHEET)])
    monkeypatch.setattr(peer.llm, "call", fake_reviewer(scores, issues))
    monkeypatch.setattr(peer.reviewer, "run", lambda: None)
    monkeypatch.setattr(peer, "load_all", lambda: [dict(SHEET)])
    return peer.run("V", rounds=1, target=8)


def test_peer_revises_flagged_section_and_sends_new_work_to_human(tmp_path, monkeypatch):
    hist = run_peer(tmp_path, monkeypatch, [5, 6], ISSUES)
    assert [h["overall"] for h in hist] == [5, 6]
    assert "Clearer now" in (config.SECTIONS_DIR / "01_intro.md").read_text()
    assert "Clearer now" in config.DRAFT_FILE.read_text()
    assert "needs_new_work" in config.HUMAN_FILE.read_text() and (config.OUT_DIR / "peer_review.md").exists()


def test_peer_stops_when_target_reached_and_reverts_bad_revision(tmp_path, monkeypatch):
    hist = run_peer(tmp_path, monkeypatch, [9], ISSUES)
    assert len(hist) == 1 and "Clearer now" not in (config.SECTIONS_DIR / "01_intro.md").read_text()


def test_map_issues_by_heading():
    from pathlib import Path
    import tempfile
    d = Path(tempfile.mkdtemp()); f = d / "01.md"; f.write_text("## 1. Introduction\n\ntext")
    todo, human = peer.map_issues([{"section": "Introduction", "severity": "minor", "problem": "p", "fix": "cut", "instruction": "i"},
                                   {"section": "Nowhere", "severity": "minor", "problem": "q", "fix": "cut", "instruction": "i"}], [f])
    assert list(todo) == [f] and len(human) == 1


def test_bad_revision_with_invented_number_is_reverted(tmp_path, monkeypatch):
    project(tmp_path)
    (config.SECTIONS_DIR / "01_intro.md").write_text("## Intro\n\nIt reaches 71% [Yao et al., 2023].")
    fixloop.rebuild([dict(SHEET)])
    base = fake_reviewer([5, 5], ISSUES)

    def call(model, contents, system, **k):
        if "revise one section" in system:
            return "## Intro\n\nIt reaches 93% [Yao et al., 2023]."      # 93 is not in the sheet
        return base(model, contents, system, **k)
    monkeypatch.setattr(peer.llm, "call", call)
    monkeypatch.setattr(peer.reviewer, "run", lambda: None)
    monkeypatch.setattr(peer, "load_all", lambda: [dict(SHEET)])
    peer.run("V", rounds=1, target=8)
    assert "71%" in (config.SECTIONS_DIR / "01_intro.md").read_text() and "93%" not in config.DRAFT_FILE.read_text()
