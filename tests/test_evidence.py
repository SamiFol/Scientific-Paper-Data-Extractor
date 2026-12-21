"""RAG evidence for the writer: retrieval per section, numbers from passages, thesis type. No LLM, no network."""
import json

import pytest

pytest.importorskip("chromadb")
from pdfutil import make_pdf  # noqa: E402
from pipeline import config, evidence, lint  # noqa: E402
from pipeline.agents import analyst, writer  # noqa: E402

KYBER = ["Kyber768 public keys have 1184 bytes. " * 6, "Ciphertexts of Kyber768 have 1088 bytes. " * 6]
SPHINCS = ["SPHINCS+ signatures are large, about 17088 bytes at level one. " * 6]


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("RAG_STORE", str(tmp_path / "store"))
    config.set_root(tmp_path)
    monkeypatch.setattr(config, "RAG_EMBEDDING", "hash")
    config.ensure_dirs()
    make_pdf(config.PAPERS_DIR / "kyber.pdf", KYBER)
    make_pdf(config.PAPERS_DIR / "sphincs.pdf", SPHINCS)
    fise = [{"cite_key": "[Bos et al., 2018]", "title": "Kyber", "authors": ["A B"], "year": 2018, "source_file": "kyber.pdf"},
            {"cite_key": "[Bernstein et al., 2019]", "title": "SPHINCS+", "authors": ["C D"], "year": 2019, "source_file": "sphincs.pdf"}]
    return fise


def test_build_index_is_idempotent(project):
    ix = evidence.open_index()
    assert [r["status"] for r in evidence.build_index(ix)] == ["indexed", "indexed"]
    assert [r["status"] for r in evidence.build_index(ix)] == ["already indexed", "already indexed"]


def test_for_section_returns_passages_with_cite_key_and_page(project):
    ix = evidence.open_index()
    evidence.build_index(ix)
    sec = {"title": "Key sizes", "goal": "public key bytes of Kyber768", "key_points": [], "papers": ["[Bos et al., 2018]"]}
    text, found = evidence.for_section(sec, project, k=3, index=ix)
    assert "[Bos et al., 2018] p." in text and "1184" in text
    assert list(found) == ["[Bos et al., 2018]"]            # only the papers the section may use
    assert "SPHINCS" not in text


def test_section_without_papers_uses_every_paper(project):
    ix = evidence.open_index()
    evidence.build_index(ix)
    _, found = evidence.for_section({"title": "Overview", "goal": "signature and key sizes"}, project, k=6, index=ix)
    assert set(found) == {"[Bos et al., 2018]", "[Bernstein et al., 2019]"}


def test_save_merges_and_load_roundtrip(project):
    evidence.save({"[A, 2020]": ["one", "two"]})
    evidence.save({"[A, 2020]": ["two", "three"], "[B, 2021]": ["x"]})
    assert evidence.load() == {"[A, 2020]": ["one", "two", "three"], "[B, 2021]": ["x"]}
    assert "[B, 2021]: \"x\"" in evidence.as_text()


def test_numbers_in_retrieved_passages_are_traceable_in_lint(project):
    md = "# T\n\n## Intro\n\nThe public key has 1184 bytes [Bos et al., 2018].\n\n## References\n"
    sheets = [{"cite_key": "[Bos et al., 2018]", "title": "Kyber"}]          # the sheet itself has no such number
    assert lint.lint(md, sheets, "thesis")[lint.CITED_NUMBERS]
    ok = lint.lint(md, sheets, "thesis", passages={"[Bos et al., 2018]": ["Kyber768 public keys have 1184 bytes."]})
    assert not ok[lint.CITED_NUMBERS]
    other = lint.lint(md, sheets, "thesis", passages={"[Other, 2020]": ["1184 bytes"]})     # a different paper's passage
    assert other[lint.CITED_NUMBERS]


def test_thesis_blocks_own_result_claims_like_position():
    md = "# T\n\n## Intro\n\nOur experiments show that the scheme is fast.\n\n## References\n"
    assert lint.lint(md, [], "thesis")[lint.OWN_CLAIMS]


def test_writer_gets_passages_when_rag_is_on(project, monkeypatch):
    for f in project:
        (config.EXTRACTED_DIR / f"{f['source_file']}.json").write_text(json.dumps(f))
    config.ANALYSIS_FILE.write_text(json.dumps({"paper_title": "T", "outline": [
        {"id": 1, "title": "Key sizes", "level": 2, "goal": "public key bytes", "key_points": ["Kyber768"],
         "papers": ["[Bos et al., 2018]"], "target_words": 5}]}))
    seen = []
    monkeypatch.setattr(writer.llm, "call", lambda model, contents, system, **k: seen.append(contents) or
                        "## Key sizes\n\nSome words here for the section text ok.")
    monkeypatch.setattr(config, "USE_RAG", True)
    writer.run("topic")
    assert any("[Bos et al., 2018] p." in p and "1184" in p for p in seen)
    assert "1184" in json.dumps(evidence.load())            # saved for the lint


def test_writer_without_rag_says_so(project, monkeypatch):
    (config.EXTRACTED_DIR / "a.json").write_text(json.dumps(project[0]))
    config.ANALYSIS_FILE.write_text(json.dumps({"paper_title": "T", "outline": [
        {"id": 1, "title": "Intro", "level": 2, "goal": "g", "key_points": [], "papers": [], "target_words": 5}]}))
    seen = []
    monkeypatch.setattr(writer.llm, "call", lambda model, contents, system, **k: seen.append(contents) or
                        "## Intro\n\nSome words here for the section text ok.")
    writer.run("topic")
    assert any("NONE (RAG is off" in p for p in seen) and not config.EVIDENCE_FILE.exists()


def test_thesis_type_uses_thesis_prompts(project, monkeypatch):
    monkeypatch.setattr(config, "PAPER_TYPE", "thesis")
    assert "LITERATURE-REVIEW THESIS" in analyst._system("thesis")
    assert "LITERATURE-REVIEW THESIS" in writer._system()
    assert "thesis" in writer.TYPES


def test_main_flags_and_index_step(project, monkeypatch, capsys):
    import main
    for name in ("PAPER_TYPE", "USE_RAG", "RAG_PASSAGES", "TARGET_WORDS", "PAGE_LIMIT"):
        monkeypatch.setattr(config, name, getattr(config, name))      # restored after the test
    a = main.build_parser().parse_args(["--type", "thesis", "--rag", "--rag-k", "5", "--pages", "40", "T", "V"])
    main.apply_args(a)
    assert config.PAPER_TYPE == "thesis" and config.USE_RAG and config.RAG_PASSAGES == 5 and config.TARGET_WORDS == 22000
    assert main.main(["--step", "index"]) == 0                  # needs no API key
    assert "indexed" in capsys.readouterr().out


def test_table_row_checked_against_the_pdf_when_sheets_lack_the_label(project):
    ix = evidence.open_index()
    evidence.build_index(ix)
    fise = [dict(project[0], claims_table=[])]
    lookup = evidence.lookup_for(fise, ix)
    assert lookup is not None
    md = "# T\n\n## Cmp\n\n| Scheme | PK |\n|---|---|\n| Kyber768 | {n} |\n\nSee [Bos et al., 2018].\n\n## References\n\n- [Bos et al., 2018] B.\n"
    good = lint.lint(md.format(n="1184"), fise, "thesis", lookup=lookup)
    bad = lint.lint(md.format(n="1312"), fise, "thesis", lookup=lookup)
    assert not good[lint.TABLE_MISMATCH] and bad[lint.TABLE_MISMATCH]


def test_lookup_is_none_without_an_index(tmp_path, monkeypatch):
    monkeypatch.setenv("RAG_STORE", str(tmp_path / "empty"))
    config.set_root(tmp_path)
    monkeypatch.setattr(config, "RAG_EMBEDDING", "hash")
    assert evidence.lookup_for([]) is None
