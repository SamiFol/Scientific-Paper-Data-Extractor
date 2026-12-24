import json
import shutil
from pathlib import Path

import pytest
from pipeline import cache, config, decision, export_latex, final, fixloop, limits, llm, method, verify
from pipeline.agents import extractor, reviewer, writer

ROOT = Path(__file__).resolve().parent.parent
SHEET = {"cite_key": "[Yao et al., 2023]", "title": "T", "authors": ["A Yao", "B", "C"], "year": 2023, "results": "Scheme A takes 71 ms on the board. Scheme B takes 35.7 ms."}


def project(tmp_path, monkeypatch, intro="Scheme A takes 71 ms on the board [Yao et al., 2023]."):
    config.set_root(tmp_path)
    config.ensure_dirs()
    monkeypatch.setattr(config, "PAPER_TYPE", "decision")
    monkeypatch.setattr(config, "KEEP_SECTIONS", "")
    (config.EXTRACTED_DIR / "y.json").write_text(json.dumps(SHEET))
    (config.SECTIONS_DIR / "00_abstract.md").write_text("## Abstract\n\nA short text about the choice.\n")
    (config.SECTIONS_DIR / "01_introduction.md").write_text(f"## Introduction\n\n{intro}\n")
    (config.SECTIONS_DIR / "08_conclusion.md").write_text("## Conclusion\n\nThe choice depends on the table.\n")
    fixloop.rebuild(extractor.load_all())


def answer(verdict, evidence, correction=""):
    return json.dumps({"verdicts": [{"id": 1, "verdict": verdict, "evidence": evidence, "correction": correction}]})


def test_sentence_check_needs_a_real_quote_and_blocks_only_contradictions(tmp_path, monkeypatch):
    project(tmp_path, monkeypatch, "Scheme A takes 35.7 ms on the board [Yao et al., 2023].")
    calls = []
    reply = {"text": answer("contradicted", "Scheme A takes 71 ms on the board", "Scheme A takes 71 ms.")}
    monkeypatch.setattr(verify.llm, "call", lambda *a, **k: calls.append(1) or reply["text"])
    rows = verify.check(extractor.load_all())
    assert [r["verdict"] for r in rows] == ["contradicted"] and verify.as_claims(rows)[0]["status"] == "unsupported"
    verify.check(extractor.load_all())
    assert len(calls) == 1                                                       # unchanged sentence: no second call
    (config.OUT_DIR / "sentence_check.json").unlink()
    reply["text"] = answer("contradicted", "Scheme A was never measured anywhere by anyone")
    rows = verify.check(extractor.load_all())
    assert rows[0]["verdict"] == "unconfirmed" and not verify.as_claims(rows)    # an invented quote does not block


def test_sentence_check_survives_a_model_that_fails(tmp_path, monkeypatch):
    project(tmp_path, monkeypatch)
    monkeypatch.setattr(verify.llm, "call", lambda *a, **k: "no json")
    assert verify.check(extractor.load_all())[0]["verdict"] == "unchecked" and (config.OUT_DIR / "sentence_check.md").exists()


def test_review_contains_contradicted_sentences_and_the_fix_loop_finds_the_section(tmp_path, monkeypatch):
    bad = "Scheme A takes 35.7 ms on the board [Yao et al., 2023]."
    project(tmp_path, monkeypatch, bad)
    monkeypatch.setattr(reviewer.llm, "call", lambda m, c, s, **k: answer("contradicted", "Scheme A takes 71 ms on the board") if "FACT CHECKER" in s else json.dumps({"claims": []}))
    data = reviewer.run()
    assert data["claims"][0]["claim"] == bad
    files = sorted(config.SECTIONS_DIR.glob("*.md"))
    todo = fixloop.collect(data, files)
    assert [f.name for f in todo] == ["01_introduction.md"] and "71 ms" in str(todo)


def test_fresh_makes_a_backup_and_keeps_named_sections(tmp_path, monkeypatch):
    project(tmp_path, monkeypatch)
    config.KEEP_SECTIONS = "introduction"
    cache.fresh()
    assert [f.name for f in config.SECTIONS_DIR.glob("*.md")] == ["01_introduction.md"]
    saved = list((config.OUT_DIR / "backups").glob("*/sections/*.md"))
    assert {f.name for f in saved} == {"00_abstract.md", "01_introduction.md", "08_conclusion.md"}
    writer._drop_stale_sections([{"level": 2, "title": "Introduction"}])
    assert (config.SECTIONS_DIR / "01_introduction.md").exists()


def test_final_step_uses_only_the_named_model_and_refuses_changed_facts(tmp_path, monkeypatch):
    project(tmp_path, monkeypatch)
    monkeypatch.setattr(config, "MODEL_FINAL", "")
    with pytest.raises(RuntimeError, match="MODEL_FINAL"):
        final.run()
    monkeypatch.setattr(config, "MODEL_FINAL", "anthropic:x")
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "k")
    seen = []

    def call(model, prompt, system, **k):
        seen.append((model, k.get("only")))
        if "Scheme A" in prompt:
            return "## Introduction\n\nScheme A takes 99 ms on the board [Yao et al., 2023]."
        return "## Conclusion\n\nThe table decides the choice.\n" if "## Conclusion" in prompt.split("SECTION:")[-1] else "## Abstract\n\nA text about the choice.\n"
    monkeypatch.setattr(final.llm, "call", call)
    assert final.run() == 2 and set(seen) == {("anthropic:x", True)}
    assert "71 ms" in (config.SECTIONS_DIR / "01_introduction.md").read_text() and "decides" in config.DRAFT_FILE.read_text()


def test_only_one_model_is_tried_when_asked(monkeypatch):
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", None)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(config, "GEMINI_API_KEY", "g")
    with pytest.raises(RuntimeError, match="No API key"):
        llm.call("anthropic:x", "p", "s", only=True)
    monkeypatch.setattr(config, "FALLBACK_MODELS", ["gemini:g1"])
    assert llm.effective("anthropic:x") == "gemini:g1"


def test_every_model_written_section_has_its_own_rules(tmp_path, monkeypatch):
    project(tmp_path, monkeypatch)
    for t in ("Abstract", "Introduction", "Background and Related Work", "Comparative Analysis", "Discussion and Limitations", "Conclusion"):
        assert writer.section_rules(t).startswith(f"RULES FOR THIS SECTION ({t})")
    assert writer.section_rules("Evaluation") == "" and "Conclusion" not in writer.section_rules("Introduction").split("\n", 1)[1]


def test_published_limits(tmp_path):
    shutil.copytree(ROOT / "papers" / "limits", tmp_path / "limits")
    lim = limits.load(tmp_path)
    assert [x["bytes"] for x in lim] == [3600, 7200, 14600]
    rows = [("ML-KEM-512", 1, 1, 1, 1, 800, 768), ("FALCON-512", 1, 1, 1, 1, 897, 752), ("ML-DSA-44", 2, 1, 1, 1, 1312, 2420)]
    r = limits.analyse(decision.algorithms(rows, {"203", "204"}), lim, levels=(1,), depths=(1,))
    row = r["rows"][0]
    assert row["bytes"] == 768 + 897 + 2 * 752 and row["fits"] == ["QUIC-1", "QUIC-2", "TCP"]
    assert row["fips_bytes"] == 768 + 1312 + 2 * 2420 and row["fips_fits"] == ["QUIC-2", "TCP"]
    assert r["lost_with_fips"] == {"QUIC-1": 1, "QUIC-2": 0, "TCP": 0} and limits.load(tmp_path / "x") == []


def test_standards_are_citable_but_not_counted_as_reviewed_sources():
    f = [dict(SHEET), {"cite_key": "[S, 2021]", "kind": "standard", "title": "x"}]
    t = method.review_method(f, "", "paper", table=False, cited=1)
    assert "fixed set of 1 sources" in t and "1 protocol standards" in t


def test_code_tables_are_not_sent_to_a_model():
    a, b = method.split_tables("## Comparative Analysis\n\nText.\n\n### Measured performance of the algorithms\n\n| a |\n")
    assert a.strip().endswith("Text.") and b.startswith("### Measured")


def test_a_cut_off_answer_is_not_a_shorter_text(monkeypatch):
    long = "word " * 200
    monkeypatch.setattr(writer.llm, "call", lambda *a, **k: "word")
    assert writer._shorten(long, 185) == long
    monkeypatch.setattr(writer.llm, "call", lambda *a, **k: "word " * 180)
    assert len(writer._shorten(long, 185).split()) == 180


def test_every_shortening_still_matches_and_keeps_the_numbers():
    """COMPACT works on the text that sections() writes: a rule that no longer matches would silently bring back the long text (and page 7)."""
    import re
    src = (ROOT / "pipeline" / "decision.py").read_text(encoding="utf-8")
    assert len(decision.COMPACT) >= 10 and "_compact(" in src
    t = decision._compact("with 1,000 draws. These distributions are assumptions that show sensitivity, not estimates of the probability of a choice on real hardware; with 1,000 draws the standard error is at most 0.016, and the seed is fixed (20270110).")
    assert "0.016" in t and "20270110" in t and "sensitivity" not in t


class _Err(Exception):
    def __init__(self, code):
        super().__init__(f"code {code}")
        self.status_code = code


def test_a_model_without_access_is_asked_only_once(monkeypatch):
    monkeypatch.setattr(llm, "DEAD", {})
    monkeypatch.setattr(llm, "_api_errors", lambda: (_Err,))
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    monkeypatch.setattr(config, "MISTRAL_API_KEY", "m")
    monkeypatch.setattr(config, "GEMINI_API_KEY", "g")
    monkeypatch.setattr(config, "FALLBACK_MODELS", ["gemini:g1"])
    asked = []

    def refuse(*a):
        asked.append(1)
        raise _Err(402)
    monkeypatch.setattr(llm, "_call_openai", refuse)
    monkeypatch.setattr(llm, "_call_gemini", lambda *a: "text")
    assert [llm.call("mistral:x", "p", "s") for _ in range(3)] == ["text"] * 3 and len(asked) == 1
    assert llm.effective("mistral:x") == "gemini:g1"
    with pytest.raises(RuntimeError, match="without paying"):
        llm.call("mistral:x", "p", "s", only=True)


def test_openrouter_names_keep_their_free_suffix():
    assert llm._parse("openrouter:z-ai/glm-5.3:free") == ("openrouter", "z-ai/glm-5.3:free")


def test_gemini_requests_have_a_timeout(monkeypatch):
    pytest.importorskip("google.genai")
    monkeypatch.setattr(llm, "_clients", {})
    monkeypatch.setattr(config, "GEMINI_API_KEY", "g")
    assert llm._client("gemini")._api_client._http_options.timeout == llm.CALL_TIMEOUT * 1000


def test_a_sentence_repeated_as_evidence_is_asked_again(tmp_path, monkeypatch):
    s = "Scheme A takes 71 ms on every board of the family [Yao et al., 2023]."
    project(tmp_path, monkeypatch, s)
    replies = [answer("supported", s), answer("supported", "Scheme A takes 71 ms on the board")]
    seen = []
    monkeypatch.setattr(verify.llm, "call", lambda m, p, *a, **k: seen.append(p) or replies[len(seen) - 1])
    assert verify.check(extractor.load_all())[0]["verdict"] == "supported" and "repeated the sentence" in seen[1]


def test_code_written_tables_are_not_checked_by_the_model():
    assert verify.sentences("## Comparative Analysis\n\nA source reports 5 ms here [A, 2020].\n\n### Measured performance of the algorithms\n\nEach operation ran for at least 1 s here.") == ["A source reports 5 ms here [A, 2020]."]


def test_errors_of_the_third_draft_are_caught():
    from pipeline import lint
    res = {"fips_effect": {"became_infeasible": 24}, "strategies": {"time_first_swaps": {"FALCON-512 -> ML-DSA-44": 24}}}
    bad = ["In 60 cells the requirement forces a switch, and in 24 of those cells, it leaves no feasible option.",
           "While these studies provide valuable performance data, they often lack a unified framework."]
    assert all(lint.overclaims(s, res) for s in bad)
    assert not lint.overclaims("Of the 88 signature cells, 60 move to ML-DSA with FIPS and 24 keep no choice.", res)
    md = "# T\n\n## Abstract\n\nWe select algorithms under budgets and compare byte priority with time priority here.\n\n## Introduction\n\nText.\n\n## References\n\n- x\n"
    assert any("does not name FALCON and ML-DSA" in x for x in lint.lint(md, [], "decision", results_text=json.dumps(res))[lint.OVERCLAIMS])
    t = method.section_rules("Disagreements in reported performance frequently stem from optimization levels.", "comparative")
    assert "performance may reflect" in t


def test_restore_brings_the_prose_back_and_saves_the_present_text(tmp_path, monkeypatch):
    project(tmp_path, monkeypatch, "GOOD text about the choice of a scheme.")
    first = cache.backup()
    (config.SECTIONS_DIR / "01_introduction.md").write_text("## Introduction\n\nBAD text.\n")
    (config.SECTIONS_DIR / "06_evaluation.md").write_text("## Evaluation\n\nNEW numbers.\n")
    assert cache.restore(first.name) == first
    assert "GOOD" in (config.SECTIONS_DIR / "01_introduction.md").read_text() and "NEW" in (config.SECTIONS_DIR / "06_evaluation.md").read_text()
    assert any("BAD" in f.read_text() for f in (config.OUT_DIR / "backups").glob("*/sections/01_introduction.md"))
    with pytest.raises(RuntimeError, match="no backup"):
        cache.restore("nothing")


def test_openrouter_gets_room_and_low_effort_for_thinking(monkeypatch):
    from types import SimpleNamespace as N
    sent = {}

    def create(**k):
        sent.update(k)
        return N(choices=[N(message=N(content="ok"), finish_reason="stop")])
    monkeypatch.setattr(llm, "_client", lambda p: N(chat=N(completions=N(create=create))))
    assert llm._call_openai("openrouter", "m:free", "p", "s", False, 2000, 0.1) == "ok"
    assert sent["max_tokens"] == llm.REASONING_ROOM and sent["extra_body"]["reasoning"]["effort"] == "low"
    sent.clear()
    llm._call_openai("groq", "m", "p", "s", False, 20000, 0.1)
    assert sent["max_tokens"] <= 12000 and "extra_body" not in sent


def test_a_privacy_refusal_is_not_called_a_missing_model():
    assert "privacy" in llm.account_reason(404, "No endpoints found matching your data policy")
    assert "does not exist" in llm.account_reason(404, "No endpoints found for x")


def test_the_case_study_is_added_only_when_asked(monkeypatch):
    sheets = lambda: [s["cite_key"] for s in limits.standards(ROOT / "papers")]
    assert sheets()                                                              # the standards are in the project ...
    monkeypatch.setattr(config, "PAPER_TYPE", "decision")
    monkeypatch.setattr(config, "PAPERS_DIR", ROOT / "papers")
    monkeypatch.setattr(config, "CASE_STUDY", False)
    assert not {f["cite_key"] for f in extractor.load_all()} & set(sheets())     # ... but no source of the paper by default
    monkeypatch.setattr(config, "CASE_STUDY", True)
    assert set(sheets()) <= {f["cite_key"] for f in extractor.load_all()}


def test_a_citation_that_is_part_of_the_sentence_gets_the_name():
    who = {"Song et al., 2026": "Min-Ho Song", "Chhetri et al., 2025": "Gaurab Chhetri", "Chhetri et al., 2026": "Rojin Chhetri", "Shor, 1996": "Peter W. Shor"}
    f = lambda t: export_latex.name_textual_citations(t, who).replace("\u00a0", " ")
    assert f("[Song et al., 2026] rank algorithms.") == "Song et al. [Song et al., 2026] rank algorithms."
    assert f("The review of [Shor, 1996] covers it.") == "The review of Shor [Shor, 1996] covers it."
    assert f("The tables of [Chhetri et al., 2025] and [Chhetri et al., 2026] differ.").count("G. Chhetri et al. [") == 1
    assert "R. Chhetri et al. [Chhetri et al., 2026] differ" in f("The tables of [Chhetri et al., 2025] and [Chhetri et al., 2026] differ.")
    for same in ("Shor breaks RSA [Shor, 1996].", "| [Shor, 1996] | 3 |", "The correlations are [Shor, 1996] 1.00 and 0.62.", "Song et al. [Song et al., 2026] rank."):
        assert f(same) == same


def test_export_writes_one_form_of_percent_pages_and_quotes():
    tex = export_latex.inline("It grows by 17.6 % (p. 7-8) in 'Web handshake' of Shor's text, $S \\ge 1$.", {})
    assert tex == "It grows by 17.6\\% (pp.~7--8) in `Web handshake' of Shor's text, $S \\ge 1$."
