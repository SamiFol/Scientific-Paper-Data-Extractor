import json
from pipeline import prompts
from pipeline.agents import auditor


def test_prompt_skeleton_has_all_audit_fields():
    text = prompts.load("auditor", global_rules="G")
    for f in ("audit", "major_weaknesses", "technical_inaccuracies", "missing_literature", "architecture",
              "hypotheses", "evaluation_design", "llm_use", "human_items"):
        assert f'"{f}"' in text


def test_render_marks_proposals_and_escapes_pipes():
    md = auditor.render({"audit": [{"question": "novelty", "verdict": "weak", "finding": "a|b", "evidence": "none"}],
                         "missing_literature": ["CBOM tools"]})
    assert "no results" in md and "a/b" in md and "CBOM tools" in md


def test_run_requires_manuscript():
    import pytest
    with pytest.raises(SystemExit):
        auditor.run(None)
