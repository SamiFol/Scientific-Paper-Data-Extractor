from pipeline import method, lint


FISE = [{"cite_key": "[Shor, 1996]", "title": "Algorithms | Shor", "year": 1996, "venue": "N/A"},
        {"cite_key": "[NIST, 2024]", "title": "FIPS 203", "year": 2024, "venue": "NIST"}]


def test_review_method_is_honest_and_lists_all_sources():
    t = method.review_method(FISE)
    assert "not a systematic literature review" in t and "2 sources" in t
    assert "[Shor, 1996]" in t and "[NIST, 2024]" in t and "not stated" in t and "Algorithms / Shor" in t
    assert "PRISMA" not in t and "10,519" not in t


def test_title_match():
    assert method.is_method_title("2. Review Method") and not method.is_method_title("Introduction")


def test_lint_no_false_alarms_on_source_findings():
    fise = [{"cite_key": "[A, 2020]"}]
    r = lint.lint("## S\nThe gap is the lack of empirically validated pathways [A, 2020].\n", fise, "thesis")
    assert not r[lint.OWN_CLAIMS]
    assert lint.term_watch("The SoK ran a systematic literature review [A, 2020].") == []
    assert lint.term_watch("This thesis is a systematic literature review.")


SAMPLE = ("Table 2. Post-Quantum Algorithm Performance Analysis Algorithm Sec. Level KeyGen Enc/Sign Dec/Ver PK (B) Sig/CT (B) "
          "ML-KEM-512[28] L1 0.253 0.070 0.084 800 768 ML-KEM-768[28] L3 0.354 0.095 0.118 1,184 1,088 "
          "ML-DSA-44[28] L1 0.253 0.840 0.267 1,312 2,420 ML-DSA-65[28] L3 0.392 1.205 0.398 1,952 3,293 "
          "FALCON-512[34] L1 8.64 0.168 0.036 897 666 SLH-DSA-128s[71] L1 0.032 120.5 1.45 32 7,856 "
          "HQC-128[30] L1 2.84 4.12 8.95 2,249 4,433 Note: KeyGen in ms")


def test_perf_rows_parsed_and_tables_split_kem_and_signature():
    rows = method.parse_perf_rows(SAMPLE)
    assert len(rows) == 7 and rows[0] == ("ML-KEM-512", "1", "0.253", "0.070", "0.084", "800", "768")
    t = method.comparison_tables("[Chhetri et al., 2025]", 15, rows)
    kem, sig = t.split("Table 3:")
    assert "ML-KEM-512" in kem and "HQC-128" in kem and "SLH-DSA" not in kem
    assert "SLH-DSA-128s" in sig and "ML-DSA-65" in sig and "Enc/Sign" not in t
    assert "Encapsulation (ms)" in kem and "Signing (ms)" in sig and "[Chhetri et al., 2025, p. 15]" in t


def test_replace_tables_drops_model_table_and_caption():
    text = "Intro.\n\nTable 1: Mine\n\n| A | B |\n|---|---|\n| x | 1 |\n\n*Note: from [X, 2020].*\n\nAfter."
    out = method.replace_tables(text, "BLOCK")
    assert "| x |" not in out and "Table 1: Mine" not in out and "Note" not in out
    assert "Intro." in out and "After." in out and out.rstrip().endswith("BLOCK")


def test_find_perf_table_returns_page_text(tmp_path, monkeypatch):
    import sys, types
    pdf = tmp_path / "s.pdf"; pdf.write_bytes(b"%PDF")
    page = types.SimpleNamespace(extract_text=lambda: SAMPLE)
    mod = types.ModuleType("pypdf"); mod.PdfReader = lambda p: types.SimpleNamespace(pages=[page])
    monkeypatch.setitem(sys.modules, "pypdf", mod)
    method._PERF_MEMO.clear()
    fise = [{"cite_key": "[C, 2025]", "source_file": "s.pdf"}]
    key, n, rows, text = method.find_perf_table(fise, tmp_path, cache_file=tmp_path / "perf.json")
    assert (key, n, len(rows)) == ("[C, 2025]", 1, 7) and "ML-KEM-512" in text


def test_perf_table_hit_is_cached_on_disk_and_invalidated_when_the_pdf_changes(tmp_path, monkeypatch):
    import sys, types
    pdf = tmp_path / "s.pdf"; pdf.write_bytes(b"%PDF")
    calls = []
    page = types.SimpleNamespace(extract_text=lambda: SAMPLE)
    mod = types.ModuleType("pypdf"); mod.PdfReader = lambda p: calls.append(p) or types.SimpleNamespace(pages=[page])
    monkeypatch.setitem(sys.modules, "pypdf", mod)
    fise = [{"cite_key": "[C, 2025]", "source_file": "s.pdf"}]
    cache = tmp_path / "perf.json"
    method._PERF_MEMO.clear()
    first = method.find_perf_table(fise, tmp_path, cache_file=cache)
    method._PERF_MEMO.clear()                                   # a new process: only the file remains
    assert method.find_perf_table(fise, tmp_path, cache_file=cache) == first and len(calls) == 1
    pdf.write_bytes(b"%PDF changed")                            # the PDF changed: scan again
    method._PERF_MEMO.clear()
    method.find_perf_table(fise, tmp_path, cache_file=cache)
    assert len(calls) == 2


def test_likely_survey_pdfs_are_scanned_first(tmp_path, monkeypatch):
    import sys, types
    for n in ("a.pdf", "b.pdf"):
        (tmp_path / n).write_bytes(b"%PDF")
    seen = []
    page = types.SimpleNamespace(extract_text=lambda: SAMPLE)
    mod = types.ModuleType("pypdf"); mod.PdfReader = lambda p: seen.append(p) or types.SimpleNamespace(pages=[page])
    monkeypatch.setitem(sys.modules, "pypdf", mod)
    method._PERF_MEMO.clear()
    method.find_perf_table([{"cite_key": "[A]", "title": "A lattice scheme", "source_file": "a.pdf"},
                            {"cite_key": "[B]", "title": "A comprehensive survey", "source_file": "b.pdf"}],
                           tmp_path, cache_file=tmp_path / "p.json")
    assert seen[0].endswith("b.pdf")


def test_noun_fix_and_review_method_noun():
    assert method.noun_fix("This thesis shows. The thesis ends; this thesis.", "paper") == "This paper shows. The paper ends; this paper."
    assert method.noun_fix("This thesis.", "thesis") == "This thesis."
    assert "This paper is a structured critical review" in method.review_method(FISE, noun="paper")
    t = method.comparison_tables("[C, 2025]", 15, method.parse_perf_rows(SAMPLE))
    assert "((" not in t.split("Table 3:")[0] and "[C, 2025, p. 15]" in t


def test_dangling_hypothesis_is_flagged():
    from pipeline.lint import term_watch
    assert term_watch("These attacks confirm hypothesis H2, as shown.")
    assert term_watch("The model is H(x) over the field.") == []
