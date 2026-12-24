import json

import pytest
from pipeline import chat, config

SHEET = {"cite_key": "[Yao et al., 2023]", "title": "Boards", "authors": ["A Yao"], "year": 2023, "abstract_summary": "Times.", "results": "Scheme A takes 71 ms on the board."}
OTHER = {"cite_key": "[Bell, 2020]", "title": "Other", "authors": ["B Bell"], "year": 2020, "abstract_summary": "Short.", "results": "A long secret detail of 4711 bytes."}
OUTLINE = [{"title": "Abstract", "level": 2}, {"title": "Introduction", "level": 2, "goal": "Problem", "key_points": ["why"], "papers": ["[Yao et al., 2023]"], "target_words": 60},
           {"title": "Conclusion", "level": 2, "goal": "End", "papers": [], "target_words": 30}, {"title": "References", "level": 2}]


def reply(intro="Scheme A takes 71 ms on the board [Yao et al., 2023].", end="The choice depends on the table."):
    return f"## Abstract\n\nA short text about the choice.\n\n## Introduction\n\n{intro}\n\n## Conclusion\n\n{end}\n"


@pytest.fixture
def paper(tmp_path, monkeypatch):
    config.set_root(tmp_path)
    config.ensure_dirs()
    monkeypatch.setattr(config, "PAPER_TYPE", "position")
    monkeypatch.setattr(config, "KEEP_SECTIONS", "")
    monkeypatch.setattr(chat.evidence, "lookup_for", lambda fise: None)
    (config.EXTRACTED_DIR / "a.json").write_text(json.dumps(SHEET), encoding="utf-8")
    (config.EXTRACTED_DIR / "b.json").write_text(json.dumps(OTHER), encoding="utf-8")
    config.ANALYSIS_FILE.write_text(json.dumps({"paper_title": "On Boards", "outline": OUTLINE}), encoding="utf-8")
    return tmp_path


def save(text, encoding="utf-8"):
    (chat.folder() / "answer.md").write_bytes(text.encode(encoding))


def test_the_file_holds_rules_keys_and_sources(paper):
    text = chat.prepare("Boards", "CIIT").read_text(encoding="utf-8")
    assert "Scheme A takes 71 ms" in text and "[Bell, 2020] Other" in text and '"## Introduction"' in text and "{{" not in text
    assert "4711" not in text                                                    # a source that the outline does not use: only its summary
    assert "4711" in chat.prepare("Boards", full=True).read_text(encoding="utf-8")
    assert "## References" not in text.split("# CITATION KEYS")[0]
    with pytest.raises(RuntimeError, match="improve"):
        chat.prepare("Boards", improve=True)


def test_a_good_answer_becomes_the_draft_and_can_be_improved(paper):
    save(reply())
    assert chat.import_answer() == []
    draft = config.DRAFT_FILE.read_text(encoding="utf-8")
    assert draft.startswith("# On Boards") and "71 ms" in draft and "## References" in draft
    assert "# PRESENT TEXT" in chat.prepare("Boards", improve=True).read_text(encoding="utf-8")


def test_a_bad_answer_changes_nothing_and_says_what_to_correct(paper):
    save(reply())
    chat.import_answer()
    before = {f: f.read_bytes() for f in [*config.SECTIONS_DIR.glob("*"), config.DRAFT_FILE]}
    save(reply("Scheme A takes 93.5 ms on the board [Yao et al., 2023]. It is fast [Nobody, 2019]."))
    assert len(chat.import_answer()) == 2
    assert {f: f.read_bytes() for f in [*config.SECTIONS_DIR.glob("*"), config.DRAFT_FILE]} == before
    back = (chat.folder() / "send_back.md").read_text(encoding="utf-8")
    assert "93.5" in back and "[Nobody, 2019]" in back
    save(reply().split("## Conclusion")[0])
    assert "Conclusion" in chat.import_answer()[0]
    assert chat.import_answer(force=True)                                        # half a paper is refused even with --force
    save(reply("Scheme A takes 93.5 ms on the board [Yao et al., 2023]."))
    assert chat.import_answer(force=True) == [] and "93.5" in config.DRAFT_FILE.read_text(encoding="utf-8")


def test_a_first_bad_answer_leaves_no_half_paper(paper):
    save(reply("It takes 93.5 ms [Yao et al., 2023]."))
    assert chat.import_answer() and not list(config.SECTIONS_DIR.glob("*.md")) and not config.DRAFT_FILE.exists()


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16"])
def test_the_usual_forms_of_an_answer_are_read(paper, encoding):
    text = "Sure, here it is:\n\n```markdown\n# Abstract\nShort.\n\n**1. Introduction**\nWhy – this.\n\n### 2. Conclusion\nEnd.\n\n## References\n- x\n```\n"
    assert chat.parse(text, ["Abstract", "Introduction", "Conclusion"]) == {"Abstract": "Short.", "Introduction": "Why – this.", "Conclusion": "End."}
    save(text, encoding)
    assert chat.import_answer() == []
    with pytest.raises(RuntimeError, match="twice"):
        chat.parse("## Abstract\na\n## Abstract\nb\n", ["Abstract"])


def test_kept_sections_stay(paper, monkeypatch):
    save(reply())
    chat.import_answer()
    monkeypatch.setattr(config, "KEEP_SECTIONS", "introduction")
    save(reply("Another text without numbers."))
    assert chat.import_answer() == [] and "71 ms" in (config.SECTIONS_DIR / "01_introduction.md").read_text(encoding="utf-8")


def test_the_api_gets_the_file_and_then_the_corrections(paper, monkeypatch):
    seen, answers = [], [reply("It takes 93.5 ms [Yao et al., 2023]."), reply()]
    monkeypatch.setattr(chat.llm, "call", lambda spec, prompt, system, **k: seen.append(prompt) or answers.pop(0))
    assert chat.ask("Boards") == [] and len(seen) == 2
    assert "93.5" in seen[1] and seen[1].startswith(seen[0])
    assert "71 ms" in config.DRAFT_FILE.read_text(encoding="utf-8")


def test_the_chat_steps_need_no_key(paper, monkeypatch):
    import main
    monkeypatch.setattr(config, "has_api_key", lambda: False)
    assert main.main(["--step", "prepare", "--type", "position", "Boards"]) == 0
    save(reply())
    assert main.main(["--step", "import", "--type", "position", "Boards"]) == 0
    save(reply("It takes 93.5 ms [Yao et al., 2023]."))
    assert main.main(["--step", "import", "--type", "position", "Boards"]) == 1


def test_only_the_total_length_stops_an_answer(paper):
    words = lambda n: " ".join(f"Sentence {'abcdefghij'[i % 10]}{'klmnopqrst'[i // 10]} is here." for i in range(n // 4))
    save(reply(end=words(48)))
    assert chat.import_answer() == []
    save(reply(end=words(396)))
    assert "all sections together" in chat.import_answer()[0]
