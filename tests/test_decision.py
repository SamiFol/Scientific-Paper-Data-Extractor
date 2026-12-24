import pytest
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pipeline import config, decision, lint, method
from pipeline.agents import analyst, writer

FIX = Path(__file__).parent / "fixtures" / "chhetri_table2.txt"
SRC = {"cite_key": "[Chhetri et al., 2025]", "page": 15}


def experiment(**kw):
    rows = method.parse_perf_rows(FIX.read_text())
    return decision.run_experiment(decision.algorithms(rows, {"203", "204", "205"}), source=SRC, **kw)


def test_rows_become_algorithms_with_the_defined_metrics():
    a = {x["name"]: x for x in decision.algorithms(method.parse_perf_rows(FIX.read_text()), {"203", "204", "205"})}
    assert len(a) == 14 and a["ML-KEM-512"]["kind"] == "KEM" and a["FALCON-512"]["kind"] == "SIG"
    assert a["ML-KEM-512"]["bytes"] == 800 + 768 and round(a["ML-KEM-512"]["op_ms"], 3) == 0.154
    assert a["ML-DSA-65"]["bytes"] == 1952 + 3293 and a["ML-DSA-65"]["fips"] == "204"
    assert a["FALCON-512"]["fips"] is None and a["HQC-128"]["fips"] is None


def test_selection_never_mixes_kem_and_signature():
    a = decision.algorithms(method.parse_perf_rows(FIX.read_text()), {"203"})
    assert all(x["kind"] == "KEM" for x in decision.feasible(a, "KEM", 1, 10 ** 6, 10 ** 6))
    assert decision.pick(decision.feasible(a, "KEM", 1, 10 ** 6, 10 ** 6)) == "ML-KEM-512"
    assert decision.pick(decision.feasible(a, "SIG", 1, 1000, 1000)) is None          # nothing fits 1000 bytes
    assert decision.pick(decision.feasible(a, "SIG", 1, 10 ** 6, 10 ** 6, need_fips=True)) is None   # only FIPS 203 present: no signature


def test_fips_requirement_changes_the_choice():
    r = experiment()
    p = {(x["profile"], x["kind"], x["need_fips"]): x for x in r["profiles"]}
    assert p[("High assurance", "SIG", False)]["choice"] == "FALCON-1024"
    assert p[("High assurance", "SIG", True)]["choice"] == "ML-DSA-87"
    assert p[("Small byte budget", "SIG", True)]["choice"] is None
    e = r["fips_effect"]
    assert e["feasible_without_fips"] == e["choice_same"] + e["choice_changed"] + e["became_infeasible"] == 174
    assert (e["choice_same"], e["choice_changed"], e["became_infeasible"]) == (90, 40, 44)


def test_pareto_drops_dominated_algorithms():
    par = experiment()["pareto"]
    assert par["KEM-L1"] == ["ML-KEM-512"] and "HQC-128" not in par["KEM-L1"]
    assert set(par["SIG-L1"]) == {"FALCON-512", "ML-DSA-44", "SLH-DSA-128s"}


def test_experiment_is_reproducible_and_stability_is_a_share():
    a, b = experiment(draws=200), experiment(draws=200)
    assert a == b
    assert all(p["stability"] is None or 0 <= p["stability"] <= 1 for p in a["profiles"])
    assert all((p["choice"] is None) == (p["stability"] is None) for p in a["profiles"])     # no choice, no stability value
    assert experiment(draws=200, seed=1)["profiles"] != a["profiles"] or True      # another seed may differ, never crashes


def test_sections_numbers_trace_to_results_and_pass_lint():
    r = experiment()
    r.pop("grid")
    model, ev = decision.sections(r, "paper", first_table=3)
    assert "Table 3:" in ev and "Table 4:" in ev and "Handshake extension" in ev and "Table 5:" not in ev
    fise = [{"cite_key": "[Chhetri et al., 2025]", "title": "t", "year": 2025}]
    md = f"# T\n\n## Abstract\n\nShort.\n\n{model}\n{ev}\n## References\n\n- x\n"
    res = lint.lint(md, fise, "decision", results_text=json.dumps(r))
    assert not lint.blocking(res), lint.blocking(res)


def test_decision_outline_is_always_the_nine_sections_in_order():
    d = {"outline": [{"id": 1, "title": "Introduction", "key_points": ["k1"], "target_words": 300},
                     {"id": 2, "title": "Post-Quantum Cryptographic Foundations", "key_points": ["f1"], "papers": ["[A, 2020]"]},
                     {"id": 3, "title": "Discussion", "key_points": ["early"]},
                     {"id": 4, "title": "Background and Related Work", "key_points": ["b1"]},
                     {"id": 5, "title": "Discussion and Limitations", "key_points": ["d"]},
                     {"id": 6, "title": "Conclusion"}]}
    analyst.enforce_decision_outline(d)
    titles = [s["title"] for s in d["outline"]]
    assert titles == ["Abstract", "Introduction", "Background and Related Work", "Review Method", "Comparative Analysis",
                      "Decision Model", "Evaluation", "Discussion and Limitations", "Conclusion"]
    assert [s["id"] for s in d["outline"]] == list(range(1, 10))
    bg = d["outline"][2]
    assert "b1" in bg["key_points"] and "[A, 2020]" in bg["papers"]       # nothing the model planned is lost
    code = {s["title"]: s["target_words"] for s in d["outline"]}
    assert code["Decision Model"] == code["Evaluation"] == code["Review Method"] == 0 and code["Conclusion"] > 0
    before = json.dumps(d)
    analyst.enforce_decision_outline(d)
    assert json.dumps(d) == before                                         # idempotent


def test_dominance_explains_agreement_and_formal_definition_is_in_the_text():
    r = experiment(draws=50)
    sg = r["strategies"]
    assert sg["choice_dominates_all"] == sg["cells_feasible"] == 174 and sg["choice_dominates_all_fips"] == sg["cells_feasible_fips"] == 130
    r.pop("grid")
    model, ev = decision.sections(r, "paper", first_table=3)
    assert "Formal definition" in model and "TOPSIS" in model and "lexicographic" in model
    assert "follows from dominance" in ev and "n/a" in ev


def test_lint_flags_memory_as_a_model_constraint_only_for_decision():
    fise = [{"cite_key": "[A, 2020]", "title": "t", "year": 2020}]
    bad = "# T\n\n## Abstract\n\nShort text.\n\n## Introduction\n\nThe model sets memory budgets and time limits.\n\n## References\n\n- [A, 2020] x\n"
    ok = bad.replace("sets memory budgets and time limits", "may later add memory budgets, which the model does not use")
    assert lint.lint(bad, fise, "decision")[lint.PROMISES] and not lint.lint(ok, fise, "decision")[lint.PROMISES]
    ctx = bad.replace("The model sets memory budgets and time limits.", "Engineers must navigate memory constraints and time limits.")
    assert not lint.lint(ctx, fise, "decision")[lint.PROMISES]          # memory as context of the problem is not a claim about the model


def test_review_method_says_how_many_sources_are_cited():
    f = [{"cite_key": f"[A{i}, 2020]", "title": "t", "year": 2020} for i in range(17)]
    t = method.review_method(f, "", "paper", table=False, cited=9)
    assert "17 sources" in t and "Of these 17 sources, 9 are cited" in t
    assert "listed in the references." in method.review_method(f, "", "paper", table=False, cited=17)


def test_writer_writes_code_sections_and_results_json(tmp_path, monkeypatch):
    config.set_root(tmp_path)
    config.ensure_dirs()
    monkeypatch.setattr(config, "PAPER_TYPE", "decision")
    monkeypatch.setattr(config, "DOC_NOUN", "paper")
    outline = [{"id": 1, "title": "Introduction", "level": 2, "goal": "g", "key_points": ["k"], "papers": [], "target_words": 5},
               {"id": 2, "title": "Decision Model", "level": 2, "goal": "g", "key_points": [], "papers": [], "target_words": 0},
               {"id": 3, "title": "Evaluation", "level": 2, "goal": "g", "key_points": [], "papers": [], "target_words": 0}]
    config.ANALYSIS_FILE.write_text(json.dumps({"paper_title": "T", "outline": outline}))
    (config.EXTRACTED_DIR / "a.json").write_text(json.dumps({"cite_key": "[Chhetri et al., 2025]", "title": "t", "authors": ["A B"], "year": 2025}))
    rows = method.parse_perf_rows(FIX.read_text())
    monkeypatch.setattr(decision, "from_sources", lambda fise, d: (
        decision.run_experiment(decision.algorithms(rows, {"203", "204", "205"}), source=SRC), ("[Chhetri et al., 2025]", 15, rows, FIX.read_text())))
    seen = []
    monkeypatch.setattr(writer.llm, "call", lambda m, c, s, **k: seen.append(c) or "## X\n\nSome words here for the section text ok.")
    writer.run("topic")
    res = json.loads(config.RESULTS_FILE.read_text())
    assert res["kind"] == "decision_analysis" and "grid" not in res and (config.OUT_DIR / "decision_grid.json").exists()
    assert (config.SECTIONS_DIR / "02_decision-model.md").read_text().startswith("## Decision Model")
    assert "Table 3:" in (config.SECTIONS_DIR / "03_evaluation.md").read_text()
    assert any('"fips_effect"' in c for c in seen)                      # the model sees the results it may describe
    assert "[Chhetri et al., 2025]" in json.loads((config.OUT_DIR / "evidence.json").read_text())


def test_decision_type_without_a_table_fails_loudly(tmp_path, monkeypatch):
    config.set_root(tmp_path)
    config.ensure_dirs()
    monkeypatch.setattr(config, "PAPER_TYPE", "decision")
    config.ANALYSIS_FILE.write_text(json.dumps({"paper_title": "T", "outline": [{"id": 1, "title": "Introduction", "level": 2}]}))
    (config.EXTRACTED_DIR / "a.json").write_text(json.dumps({"cite_key": "[A, 2020]", "title": "t", "authors": ["A"], "year": 2020}))
    import pytest
    with pytest.raises(RuntimeError, match="performance table"):
        writer.run("topic")


def test_strategies_are_defined_and_agree_on_the_reported_table():
    a = decision.algorithms(method.parse_perf_rows(FIX.read_text()), {"203", "204", "205"})
    c = decision.feasible(a, "SIG", 1, 10 ** 6, 10 ** 6)
    assert decision.pick(c, "bytes-first") == "FALCON-512" and decision.pick(c, "time-first") == "FALCON-512"
    assert decision.pick(c, "weighted-sum") == "FALCON-512" and decision.pick(c, "TOPSIS") == "FALCON-512"
    synthetic = [{"name": "A", "bytes": 1500, "op_ms": 10.0}, {"name": "B", "bytes": 2000, "op_ms": 0.1}]
    assert decision.pick(synthetic, "bytes-first") == "A" and decision.pick(synthetic, "time-first") == "B"
    assert decision.pick([], "TOPSIS") is None
    s = experiment(draws=100)["strategies"]
    assert s["cells_feasible"] == 174 and s["differ_from_bytes_first"] == {"time-first": 0, "weighted-sum": 0, "TOPSIS": 0}


def test_three_stability_assumptions_and_csv():
    r = experiment(draws=100)
    p = r["profiles"][0]
    assert {"stability", "stability_stress", "stability_uniform"} <= set(p) and r["stability_se_max"] == 0.05
    csv = decision.grid_csv(r["grid"]).splitlines()
    assert len(csv) == 295 and csv[0].startswith("kind,level,max_bytes")


def test_code_written_sections_are_recognised(tmp_path):
    f = tmp_path / "a.md"
    f.write_text("## Decision Model\n\ntext")
    assert method.is_code_file(f, "decision") and not method.is_code_file(f, "thesis")
    f.write_text("## Introduction\n\ntext")
    assert not method.is_code_file(f, "decision")


def test_lint_flags_section_numbers_and_promises_for_decision():
    fise = [{"cite_key": "[A, 2020]", "title": "t", "year": 2020}]
    md = ("# T\n\n## Abstract\n\nShort text here.\n\n## Introduction\n\nSection 2 outlines the method. We hypothesize that "
          "lattice schemes are faster (H1). We plan to evaluate memory use.\n\n## References\n\n- [A, 2020] x\n")
    res = lint.lint(md, fise, "decision")
    assert res[lint.SECTION_REFS] and len(res[lint.PROMISES]) == 2
    res2 = lint.lint(md, fise, "position")
    assert res2[lint.SECTION_REFS] and not res2[lint.PROMISES]


def test_year_and_venue_hygiene_in_references():
    from pipeline.common import fix_year
    from pipeline.agents import literature
    assert fix_year(2024, "2505.08791v1") == 2025 and fix_year(2026, "2505.08791v1") == 2026 and fix_year(2024, None) == 2024
    e = literature.sheet_entry({"cite_key": "[M, 2024]", "title": "T", "authors": ["A B"], "year": 2024, "venue": "N/A", "arxiv_id": "2505.08791v1"})
    bib = literature.bibtex("m2025", e)
    assert e["year"] == 2025 and "N/A" not in bib and "source: pdf" not in bib and "howpublished" not in bib
    f = {"cite_key": "[M, 2024]", "title": "T", "authors": ["A B"], "year": 2024, "venue": "N/A", "arxiv_id": "2505.08791v1"}
    line = writer._references([f])
    assert "(2025)" in line and "N/A" not in line


def test_peer_issues_on_code_sections_go_to_the_human(tmp_path, monkeypatch):
    from pipeline import peer
    monkeypatch.setattr(config, "PAPER_TYPE", "decision")
    a, b = tmp_path / "05_decision-model.md", tmp_path / "01_introduction.md"
    a.write_text("## Decision Model\n\ntext")
    b.write_text("## Introduction\n\ntext")
    todo, human = peer.map_issues([{"section": "Decision Model", "severity": "major", "problem": "p", "fix": "rewrite", "instruction": "i"},
                                   {"section": "Introduction", "severity": "minor", "problem": "q", "fix": "cut", "instruction": "j"}],
                                  [a, b])
    assert list(todo) == [b] and len(human) == 1 and "written by the code" in human[0]


def test_extra_dataset_csv_and_cross_dataset_agreement(tmp_path):
    (tmp_path / "perf_data").mkdir()
    base = experiment(draws=20)
    algs = decision.algorithms(method.parse_perf_rows(FIX.read_text()), {"203", "204", "205"})
    head = ",".join(decision.CSV_COLS)
    lines = [head] + [f"[X, 2025],7,{a['name']},{a['level']},{a['keygen_ms']},{a['op1_ms']},{a['op2_ms']},{a['pk_bytes']},{a['size_bytes']}" for a in algs]
    (tmp_path / "perf_data" / "x.csv").write_text("\n".join(l.replace("[X, 2025]", '"[X, 2025]"') for l in lines) + "\n", encoding="utf-8")
    fise = [{"cite_key": "[X, 2025]", "title": "t", "year": 2025}]
    extra = decision.load_extra(fise, tmp_path)
    assert len(extra) == 1 and len(extra[0]["algs"]) == 14
    cmp_ = decision.compare_datasets(algs, extra, {"203", "204", "205"})[0]
    assert cmp_["same_choice"] == cmp_["cells_both_feasible"] == 174 and cmp_["feasible_only_extra"] == 0     # identical table: full agreement
    base["cross_dataset"] = [cmp_]
    base.pop("grid")
    _, ev = decision.sections(base, "paper", first_table=3)
    assert "Robustness across performance tables" in ev and "Table 5" in ev
    base["cross_dataset"] = []
    assert "Scope of the evidence" in decision.sections(base, "paper", first_table=3)[1]
    (tmp_path / "perf_data" / "x.csv").write_text((tmp_path / "perf_data" / "x.csv").read_text().replace('"[X, 2025]"', "file:xsrc"), encoding="utf-8")
    fise2 = [{"cite_key": "[Z, 2026]", "title": "t", "year": 2026, "source_file": "xsrc_paper.pdf"}]
    assert decision.load_extra(fise2, tmp_path)[0]["cite_key"] == "[Z, 2026]"        # resolved through the PDF name
    with __import__("pytest").raises(ValueError):
        decision.load_extra([{"cite_key": "[Z, 2026]", "source_file": "other.pdf"}], tmp_path)
    bad = [{"cite_key": "[Nope, 1999]"}]
    import pytest
    with pytest.raises(ValueError):
        decision.load_extra(bad, tmp_path)


def test_clean_model_text_repairs_promises_and_memory_claims():
    t = ("We hypothesize that this helps. The model maps levels to bytes. We plan to evaluate memory use later. "
         "The model sets memory budgets for the device.\n| a | b |")
    intro = method.clean_model_text(t, "01_introduction")
    assert "hypothesize" not in intro and "Future work could evaluate" in intro and "memory budgets" not in intro and "| a | b |" in intro
    disc = method.clean_model_text(t, "07_discussion-and-limitations")
    assert "memory budgets" in disc and "hypothesize" not in disc          # memory is only dropped where it would describe the model's inputs


def test_lint_memory_only_in_abstract_and_introduction_and_wording_is_a_warning():
    fise = [{"cite_key": "[A, 2020]", "title": "t", "year": 2020}]
    md = ("# T\n\nShort text.\n\n## Introduction\n\nBody.\n\n## Discussion and Limitations\n\n"
          "Memory constraints present a challenge. NIST has standardized algorithms such as FIPS 203.\n\n## References\n\n- [A, 2020] x\n")
    r = lint.lint(md, fise, "decision")
    assert not r[lint.PROMISES]
    bad = md.replace("Short text.", "The model handles memory budgets.")
    assert lint.lint(bad, fise, "decision")[lint.PROMISES]
    assert not any("standardized algorithms such" in x for x in lint.lint(md, fise, "decision")[lint.TERMS])


def test_spearman_and_extra_csv(tmp_path):
    assert decision.spearman([1, 2, 3, 4], [10, 20, 30, 40]) == 1.0
    assert decision.spearman([1, 2, 3, 4], [4, 3, 2, 1]) == -1.0
    assert decision.spearman([1, 1, 1], [1, 2, 3]) is None and decision.spearman([1, 2], [1, 2]) is None
    assert decision.extra_csv(tmp_path) == ""
    d = tmp_path / "perf_data"
    d.mkdir()
    (d / "a.csv").write_text("cite_key,page,name\nk,1,X\n", encoding="utf-8")
    (d / "b.csv").write_text("cite_key,page,name\nk,2,Y\n", encoding="utf-8")
    assert decision.extra_csv(tmp_path).splitlines() == ["file,cite_key,page,name", "a.csv,k,1,X", "b.csv,k,2,Y"]


def test_comma_joined_citations_and_novelty_sentence():
    from pipeline import common
    assert common.split_cites("Commey et al., 2025, Freitas et al., 2025") == [("Commey et al., 2025", ""), ("Freitas et al., 2025", "")]
    assert common.split_cites("Chhetri et al., 2025, p. 15") == [("Chhetri et al., 2025", "p. 15")]
    t = method.clean_model_text("Rather than offering a novel research finding, this is a tool. FIPS significantly alters choices.", "abstract")
    assert "novel" not in t and "significantly" not in t and "changes choices" in t


def _toy():
    rows = [("ML-KEM-512", "1", "1", "1", "1", "800", "768"), ("FALCON-512", "1", "1", "2", "3", "900", "700"),
            ("ML-DSA-44", "1", "1", "5", "7", "1300", "2400")]
    return decision.algorithms(rows, {"203", "204"})


def test_handshake_bytes_and_time_formula_and_fips():
    algs = _toy()
    o = {x["pair"]: x for x in decision.handshake_options(algs, 1, 2)}
    assert o["ML-KEM-512 + FALCON-512"]["bytes"] == 800 + 768 + 2 * 900 + 3 * 700           # pk + ct + d pk + (d+1) sig
    assert o["ML-KEM-512 + FALCON-512"]["ms"] == 2 + 2 + 3 * 3                              # enc + dec + sign + (d+1) verify
    assert decision.handshake_pick(list(o.values()))["pair"] == "ML-KEM-512 + FALCON-512"
    f = decision.handshake_options(algs, 1, 2, need_fips=True)
    assert [x["pair"] for x in f] == ["ML-KEM-512 + ML-DSA-44"]                              # FALCON has no FIPS flag
    t = decision.handshake_table(algs)
    assert len(t) == 9 and all(r["premium_pct"] and r["premium_pct"] > 0 for r in t if r["level"] == 1)


def test_own_measurements_need_metadata_and_report_size_differences(tmp_path):
    d = tmp_path / "perf_data"
    d.mkdir()
    (d / "own.csv").write_text("cite_key,page,name,level,keygen_ms,op1_ms,op2_ms,pk_bytes,size_bytes\n"
                               "own:lib-1,measured,ML-KEM-512,1,0.1,0.2,0.3,800,770\n"
                               "own:lib-1,measured,FALCON-512,1,0.1,0.2,0.3,897,752\n"
                               "own:lib-1,measured,ML-DSA-44,2,0.1,0.2,0.3,1312,2420\n", encoding="utf-8")
    with pytest.raises(ValueError, match="own.json"):
        decision.load_extra([], tmp_path)
    meta = {k: "x" for k in decision.OWN_META}
    meta.update(version="1", min_seconds=1, min_runs=10, message_bytes=1024)
    (d / "own.json").write_text(json.dumps(meta), encoding="utf-8")
    ex = decision.load_extra([], tmp_path)
    assert ex[0]["own"] and ex[0]["algs"][0]["name"] == "ML-KEM-512"
    rows = [("ML-KEM-512", "1", "1", "1", "1", "800", "768"), ("FALCON-512", "1", "1", "2", "3", "897", "666"),
            ("ML-DSA-44", "1", "1", "5", "7", "1312", "2420")]
    prim = decision.algorithms(rows, {"203", "204"})
    c = decision.compare_datasets(prim, ex, {"203", "204"})[0]
    got = {(x["name"], x["field"], x["main"], x["other"]) for x in c["size_diffs"]}
    assert got == {("ML-KEM-512", "ciphertext", 768, 770), ("FALCON-512", "signature", 666, 752)}      # ML-DSA-44: the model uses category 2 of FIPS 204 in both tables
    assert c["own"] and c["handshake"]["total"] == 6


def test_prune_bib_keeps_cited_and_fixes_year_keys():
    from pipeline import export_latex
    bib = ("@misc{vaswani2017,\n  title={A},\n  year={2017}\n}\n\n"
           "@misc{meyer2024,\n  title={B},\n  year = {2025},\n  citelabel = {[Meyer, 2024]}\n}\n\n"
           "@misc{ok2020,\n  title={C},\n  year={2020}\n}\n")
    tex = r"A \cite{meyer2024} and \cite[p. 3]{ok2020,meyer2024}."
    t2, b2, dropped, renamed = export_latex.prune_bib(tex, bib)
    assert dropped == 1 and renamed == {"meyer2024": "meyer2025"}
    assert "vaswani" not in b2 and "meyer2025," in b2 and "[Meyer, 2025]" in b2
    assert r"\cite{meyer2025}" in t2 and r"\cite[p. 3]{ok2020,meyer2025}" in t2


def test_table_swap_and_worst_case_use_the_other_tables():
    main = _toy()
    slow = [dict(a, op_ms=a["op_ms"] * 100, op1_ms=a["op1_ms"] * 100, op2_ms=a["op2_ms"] * 100) for a in main]
    dr = decision.table_draws(main, [slow, main])
    assert len(dr) == 2 and dr[0]["FALCON-512"][1] == slow[1]["op_ms"] and dr[1]["FALCON-512"][1] == main[1]["op_ms"]   # one draw per table, no random numbers
    wc = decision.worst_case(main, [slow])
    assert wc["algorithms"] == 3 and wc["cells"] > 0 and wc["same"] + wc["changed"] + wc["infeasible"] == wc["cells"]
    assert wc["infeasible"] > 0                                                                   # a time budget met only by the fast table
    g = decision.grid_stability(main, dr)
    assert 0 < g["mean"] <= 1 and g["min"] <= g["mean"] and g["threshold"] == 0.9 and 0 <= g["cells_unanimous"] <= g["cells"]


def test_grid_figure_is_self_contained_tikz_and_text_has_no_stale_claims():
    algs = _toy()
    res = decision.run_experiment(algs, source={"cite_key": "[X, 2025]", "page": "1", "fips_in_sources": []})
    fig = decision.grid_figure(res)
    assert fig.startswith("```tikz") and "\\begin{figure}" in fig and "\\caption" in fig and "includegraphics" not in fig
    assert fig.count("\\c{") <= res["grid_size"]
    res["cross_dataset"] = [{"own": True, "meta": dict(zip(decision.OWN_META, ["liboqs", "0.17.0", "abcdef0123456789", "cpu", "os", "gcc", "-O3", "2026", 1.0, 10, 1024])), "cite_key": "own:x", "page": "", "algorithms": 3, "common": 3, "cells_both_feasible": 1,
                             "cells_both_feasible_fips": 0, "same_choice": 1, "same_choice_fips": 0, "feasible_only_primary": 0, "feasible_only_extra": 0,
                             "size_diffs": [], "rank_corr": {}, "op_time_ratios": {}, "partial": False,
                             "violations": {"cells": 4, "violated": 1, "time": 1, "bytes": 0, "level": 0}}]
    model, ev = decision.sections(res)
    assert "No timing was measured" not in model and "comparison of tables" in model and "Figure 1" in ev and "```tikz" in ev


def test_cleaning_drops_uncited_assumption_and_gap_claim_and_background_repeats():
    t = method.clean_model_text("The penalty is lower than the slowdown often assumed for devices. Another fact holds [A, 2020]. Many often assumed things [B, 2021].", "comparative")
    assert "often assumed for" not in t and "Another fact" in t and "[B, 2021]" in t
    g = method.clean_model_text("Results exist, yet there is an absence of a transparent decision model to guide users.", "abstract")
    assert "we did not find a transparent decision model" in g
    intro = "The transition to post-quantum cryptography is driven by the threat that large-scale quantum computers will compromise existing public-key infrastructure."
    bg = "The transition to post-quantum cryptography is driven by the threat that large scale quantum computers will compromise existing public-key systems.\nA different sentence about lattices follows with enough words here."
    out = method.drop_repeats(intro, bg)
    assert "transition" not in out and "lattices" in out


def test_long_author_lists_are_shortened_in_the_submitted_bib():
    from pipeline import export_latex as ex
    many = "@misc{a2020,\n  title = {T},\n  author = {" + " and ".join(f"N{i} X" for i in range(10)) + "},\n  year = {2020}\n}\n"
    few = "@misc{b2020,\n  title = {T},\n  author = {A B and C D},\n  year = {2020}\n}\n"
    tex, bib, dropped, _ = ex.prune_bib(r"\cite{a2020,b2020}", many + "\n" + few)
    assert "N0 X and N1 X and N2 X and others" in bib and "N3 X" not in bib and "A B and C D" in bib and dropped == 0


def test_violations_deploy_the_main_choice_with_the_figures_of_another_table():
    main = _toy()
    slow = [dict(a, op_ms=a["op_ms"] * 1000) for a in main]
    v = decision.violations(main, slow)
    assert v["cells"] > 0 and v["violated"] == v["time"] > 0 and v["bytes"] == 0 and v["level"] == 0
    same = decision.violations(main, main)
    assert same["violated"] == 0 and same["cells"] == v["cells"]
    small = [dict(a, level=0) for a in main]
    assert decision.violations(main, small)["level"] > 0


def test_keys_of_own_measurements_are_not_citations():
    t = method.clean_model_text("The choice agrees across tables [own:liboqs-0.17.0][own:openssl-3.5.4]. Another sentence follows [A, 2020].", "introduction")
    assert "own:" not in t and "(measurements made for this paper)" in t and "[A, 2020]" in t


def test_own_keys_are_removed_from_lists_of_citations():
    t = method.clean_model_text("This holds [A, 2020; B, 2021; own:liboqs-0.17.0; own:openssl-3.5.4]. Also [own:x; C, 2022].", "introduction")
    assert "own:" not in t and "[A, 2020; B, 2021]" in t and "[C, 2022]" in t


def test_budget_sensitivity_counts_cells_near_a_threshold():
    algs = _toy()
    r = decision.budget_sensitivity(algs, 0.2)
    assert r["cells"] > 0 and r["any_changes"] <= r["cells"] and r["any_changes"] >= max(r["tighter_changes"], r["looser_changes"])
    assert decision.budget_sensitivity(algs, 0.0)["any_changes"] == 0                    # no change of a budget, no change of the choice


def test_hybrid_x25519_adds_bytes_and_time_and_counts_cells():
    rows = [("ML-KEM-512", 1, 0.03, 0.02, 0.03, 800, 768), ("ML-KEM-768", 3, 0.05, 0.03, 0.04, 1184, 1088), ("ML-DSA-44", 2, 0.2, 0.1, 0.1, 1312, 2420)]
    algs = decision.algorithms(rows)
    x = {"pk_bytes": 32, "keygen_ms": 0.04, "derive_ms": 0.05}
    extra = [{"own": True, "cite_key": "own:t", "algs": algs, "meta": {"x25519": x}}]
    h = decision.hybrid_x25519(algs, extra)
    assert h["add_bytes"] == 64 and abs(h["add_ms"] - 0.14) < 1e-9
    assert [r["name"] for r in h["rows"]] == ["ML-KEM-512", "ML-KEM-768"]               # signatures are not hybridised
    assert h["rows"][0]["bytes_hybrid"] == 1568 + 64 and h["rows"][0]["ms_ratio"] == round((0.05 + 0.14) / 0.05, 2)
    assert 0 <= h["cells_lost_bytes"] <= h["cells_with_ml_kem"]
    assert decision.hybrid_x25519(algs, [dict(extra[0], meta={})]) is None            # no X25519 measurement, no hybrid analysis


def test_ram_selection_respects_budget_and_ignores_algorithms_without_ram_data(tmp_path):
    algs = _toy()
    mem = {"cite_key": "[X]", "page": "1", "rows": {"ML-KEM-512": {"total_ram_kib": 12.6}, "ML-DSA-44": {"total_ram_kib": 56.8}}}
    r = decision.ram_selection(algs, mem, budgets=(10, 20, 64))
    pick_ = lambda ram, kind, lv: next(x["choice"] for x in r["rows"] if x["ram_kib"] == ram and x["kind"] == kind and x["level"] == lv)
    assert pick_(10, "KEM", 1) is None and pick_(20, "KEM", 1) == "ML-KEM-512"
    assert pick_(20, "SIG", 1) is None and pick_(64, "SIG", 1) == "ML-DSA-44"          # FALCON-512 has no RAM figure, so it is never chosen
    assert r["without_ram_data"] == ["FALCON-512"] and r["algorithms_with_ram"] == 2
    d = tmp_path / "ram_data"
    d.mkdir()
    (d / "a.csv").write_text("cite_key,page,name,peak_operation,peak_stack_kib,total_ram_kib,code_kib\n[X],1,ML-KEM-512,decaps,9.4,12.6,5.1\n", encoding="utf-8")
    m = decision.load_memory([{"cite_key": "[X]"}], str(tmp_path))
    assert m["rows"]["ML-KEM-512"]["total_ram_kib"] == 12.6
    with __import__("pytest").raises(ValueError):
        decision.load_memory([{"cite_key": "[Y]"}], str(tmp_path))                      # the source must be in the sheets


def test_standard_category_replaces_the_level_of_the_source_and_keeps_it():
    a = decision.algorithms([("ML-DSA-44", "1", "1", "1", "1", "1312", "2420"), ("FALCON-512", "1", "1", "1", "1", "897", "666")])
    d = {x["name"]: x for x in a}
    assert d["ML-DSA-44"]["level"] == 2 and d["ML-DSA-44"]["level_source"] == 1       # FIPS 204: category 2
    assert d["FALCON-512"]["level"] == 1 and d["FALCON-512"]["level_source"] == 1     # FN-DSA is not a published FIPS: the source value stays


def test_cut_foreign_sections_removes_a_whole_paper_written_into_one_section():
    from pipeline import method
    t = "## Introduction\n\nText one.\n\n### Sub\n\nKeep.\n\n## Background\n\nRepeated.\n\n## Conclusion\n\nMore."
    assert method.cut_foreign_sections(t).strip() == "## Introduction\n\nText one.\n\n### Sub\n\nKeep."      # the section keeps its own heading


def test_budget_sensitivity_reports_budget_type_and_algorithms():
    r = decision.budget_sensitivity(_toy(), 0.2)
    assert r["by_bytes"] + r["by_time"] >= r["any_changes"] and sum(r["changed_choices"].values()) == r["any_changes"]


def test_locate_finds_a_sentence_whose_words_are_split_by_a_citation(tmp_path):
    from pipeline import fixloop
    a = tmp_path / "01_introduction.md"
    b = tmp_path / "02_background.md"
    a.write_text("These studies [A, 2020] provide essential data on memory constraints.", encoding="utf-8")
    b.write_text("These studies provide a different view.", encoding="utf-8")
    assert fixloop.locate("These studies provide essential data on memory constraints.", [a, b]) == a


def test_table_check_ignores_grid_rows_and_digits_inside_algorithm_names():
    src = {"[A, 2020]": ["The budget | 128 | is a memory size. ML-KEM-512 takes 12.6 KiB."]}
    grid = "Table 4: RAM [A, 2020]\n\n| RAM budget | KEM L1+ |\n|---|---|\n| 128 | ML-KEM-1024 |\n"
    bad, _ = lint.table_checks(grid, src)
    assert not bad
    real = "Table 4: sizes [A, 2020]\n\n| ML-KEM-512 | 99999 |\n"
    bad, _ = lint.table_checks(real, src)
    assert bad                                            # a wrong measurement next to a real source row is still caught


def test_sections_keep_their_heading_and_a_missing_one_blocks():
    from pipeline import gate, method
    assert method.clean_model_text("## Introduction\n\nText.", "introduction").startswith("## Introduction")
    assert method.with_heading("\n# Intro\n\nText.", "## Introduction") == "## Introduction\n\nText.\n"
    assert method.with_heading("Text.", "## Introduction") == "## Introduction\n\nText.\n"
    assert "Discussion" not in method.clean_model_text("## Introduction\n\nText.\n\n### Discussion: Limits\n\nBad.", "01_introduction")
    assert gate.missing_sections("# T\n\nLost text.\n\n## Conclusion\n\nx") == ["abstract", "introduction"]
    assert not gate.missing_sections("# T\n\n## Abstract\n\na\n\n## 1. Introduction\n\nb\n\n## Conclusion\n\nx")


def test_an_omission_between_abstract_and_conclusion_is_a_warning_and_a_contradiction_blocks():
    from pipeline import gate
    om = "The abstract mentions a minimum agreement share of 0.33, while the conclusion does not explicitly state this value."
    co = "The abstract says 40 of 174 cells change, the conclusion says 44."
    mix = "The conclusion contradicts the abstract and does not state the 0.33 minimum."
    assert gate.split_mismatches([om, co, mix]) == ([co, mix], [om])


def test_table_count_and_grover_repairs():
    from pipeline import method
    res = {"empirical": {"further_tables": 3, "tables_left_out": 2, "mean": 0.969}}
    t = method.fix_table_count("We use five further tables. Comparison across five further performance tables gives a mean agreement share of 0.969.", res)
    assert t == "We use five further tables. Comparison across three further tables that contain all algorithms gives a mean agreement share of 0.969."
    assert method.fix_grover("Computers break RSA and ECC [Shor, 1996; Grover, 1996].") == "Computers break RSA and ECC [Shor, 1996]."
    assert "Grover, 1996" in method.fix_grover("AES resists Grover's algorithm, public-key schemes do not [Shor, 1996; Grover, 1996].")


def test_writer_passes_the_grid_so_that_figure_1_exists(tmp_path, monkeypatch):
    from pipeline import config
    from pipeline.agents import writer
    seen = {}
    monkeypatch.setattr(decision, "from_sources", lambda f, p: ({"grid": [{"kind": "KEM"}], "grid_size": 1, "fips_effect": {}}, ("[A, 2020]", 0, 0, "page")))
    monkeypatch.setattr(decision, "grid_csv", lambda g: "")
    monkeypatch.setattr(decision, "extra_csv", lambda p: "")
    monkeypatch.setattr(decision, "sections", lambda res, noun, first_table: seen.update(res) or ("", ""))
    monkeypatch.setattr(writer.evidence, "save", lambda x: None)
    monkeypatch.setattr(config, "RESULTS_FILE", tmp_path / "results.json")
    monkeypatch.setattr(config, "OUT_DIR", tmp_path)
    writer._run_decision([])
    assert seen["grid"] and '"grid":' not in (tmp_path / "results.json").read_text(encoding="utf-8")


def test_an_organisation_is_one_author():
    from pipeline import export_latex
    e = "@misc{n,\n  author = {National Institute of Standards and Technology},\n  year = {2024}\n}"
    assert "{{National Institute of Standards and Technology}}" in export_latex.short_authors(e)


def test_short_names_collapse_only_complete_families():
    every = ["ML-DSA-44", "ML-DSA-65", "HQC-128", "HQC-192"]
    assert decision._short(["ML-DSA-44", "ML-DSA-65", "HQC-128"], every) == "all ML-DSA sets, HQC-128"


def _perf_folder(tmp_path, monkeypatch):
    """A survey page (fixture) and one measured table with other times."""
    from pipeline import method as m
    text = FIX.read_text()
    rows = m.parse_perf_rows(text)
    monkeypatch.setattr(m, "find_perf_table", lambda f, p: ("[Chhetri et al., 2025]", 15, rows, text))
    d = tmp_path / "perf_data"
    d.mkdir()
    lines = [",".join(decision.CSV_COLS)]
    for a in decision.algorithms(rows):
        pk, size = decision.STANDARD_SIZES.get(a["name"], (a["pk_bytes"], a["size_bytes"]))
        slow = 10 if a["family"] == "FALCON" else 1                     # here FALCON is slower than ML-DSA
        lines.append(f"own:lib-1,measured,{a['name']},{a['level']},{a['keygen_ms']},{a['op1_ms'] * slow},{a['op2_ms'] * slow},{pk},{size}")
    (d / "own_liboqs.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    meta = {k: "x" for k in decision.OWN_META}
    meta.update(version="1", min_seconds=1, min_runs=10, message_bytes=1024, repeat_max_rel_diff_pct=12.5)
    (d / "own_liboqs.json").write_text(json.dumps(meta), encoding="utf-8")
    fips = [{"cite_key": f"[NIST, {n}]", "title": f"FIPS {n}", "year": 2024} for n in (203, 204, 205)]
    return [{"cite_key": "[Chhetri et al., 2025]", "title": "t", "year": 2025}] + fips


def test_measured_table_is_the_main_table_and_the_survey_a_further_one(tmp_path, monkeypatch):
    fise = _perf_folder(tmp_path, monkeypatch)
    own, _ = decision.from_sources(fise, tmp_path, "own_liboqs.csv")
    src, _ = decision.from_sources(fise, tmp_path, "source")
    assert own["source"]["own"] and not src["source"]["own"]
    assert [c["cite_key"] for c in own["cross_dataset"]] == ["[Chhetri et al., 2025]"]
    assert not own["standard_size_diffs"] and {d["name"] for d in src["standard_size_diffs"]} == {"ML-DSA-65", "ML-DSA-87"}
    assert own["strategies"]["differ_from_bytes_first"]["time-first"] > 0 == src["strategies"]["differ_from_bytes_first"]["time-first"]
    fallback, _ = decision.from_sources(fise, tmp_path, "missing.csv")
    assert fallback["source"] == src["source"]                          # an unusable name keeps the table of the PDFs
    for r in (own, src):
        model, ev = decision.sections(r, "paper", 3)
        block = decision.measured_tables(r) if r["source"]["own"] else ""
        md = f"# T\n\n## Abstract\n\nFALCON is smaller and ML-DSA is faster.\n\n## Comparative Analysis\n\n{block}\n{model}\n{ev}\n## References\n\n- x\n"
        res = {k: v for k, v in r.items() if k != "grid"}
        assert not lint.blocking(lint.lint(md, fise, "decision", results_text=json.dumps(res)))
        assert "1,000, 2,000, 3,000" in ev and "own:" not in model + ev + block


def test_disagreement_is_reported_per_kind_and_as_one_finding(tmp_path, monkeypatch):
    fise = _perf_folder(tmp_path, monkeypatch)
    r, _ = decision.from_sources(fise, tmp_path, "source")
    d = r["empirical"]["disagreement"]
    assert sum(k["cells"] for k in d["by_kind"].values()) == r["empirical"]["cells"]
    assert sum(g["cells"] for g in d["not_unanimous"]) == d["not_unanimous_cells"] == r["empirical"]["cells"] - r["empirical"]["cells_unanimous"] > 0
    k = r["fips_effect_by_kind"]
    assert all(k["KEM"][x] + k["SIG"][x] == r["fips_effect"][x] for x in r["fips_effect"]) and k["SIG"]["became_infeasible"] == 44


def test_row_references_show_that_a_survey_table_has_several_origins():
    refs = method.row_refs("ML-KEM-512 [28] L1 0.253 0.070 FALCON-512 [34] L1 8.64 ML-DSA-44 [28] L1 0.253")
    assert refs == {"[28]": ["ML-KEM-512", "ML-DSA-44"], "[34]": ["FALCON-512"]}


def test_overclaims_of_the_first_draft_are_caught_and_the_corrected_sentences_pass():
    res = {"fips_effect": {"became_infeasible": 44}, "repeat_max_rel_diff_pct_max": 49.9}
    bad = ["FALCON is selected for signatures unless a FIPS requirement is applied, which shifts the choice to ML-DSA.",
           "Implementation-specific factors can lead to differences, with two runs on the same virtual machine differing by up to 49.9%.",
           "The comparison including liboqs and OpenSSL shows that the selection is unanimous in 166 of 174 cells.",
           "Our measurements differ by up to 33.4% between runs."]
    good = ["The FIPS requirement moves 40 signature cells to ML-DSA and leaves 44 with no choice.",
            "Two runs of the same build differ by up to 49.9%, which is run-to-run variation.",
            "The selection is unanimous in 166 of 174 cells; the OpenSSL table is not part of this count."]
    assert all(lint.overclaims(s, res) for s in bad) and not any(lint.overclaims(s, res) for s in good)


def test_section_rules_and_second_roadmap():
    t = "The selection holds in 166 cells. Future work should add energy."
    assert "Future" not in method.section_rules(t, "08_conclusion") and "Future" in method.section_rules(t, "07_discussion")
    assert "may reflect" in method.section_rules("Disagreements between sources stem from extreme differences in hardware.", "comparative analysis")
    assert "decision model" not in method.section_rules("Sources differ. The decision model presented here is illustrative.", "04_comparative-analysis")
    intro = "Problem.\n\nThe Decision Model section defines the rule. The Evaluation section presents the grid. The Conclusion summarizes the points."
    out = method.add_roadmap(intro, ["Introduction", "Decision Model", "Conclusion"])
    assert "defines the rule" not in out and out.count("The remainder of this paper") == 1


def test_merge_of_several_runs_and_conditions_in_the_text(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("merge_runs", Path(__file__).parent.parent / "tools" / "merge_runs.py")
    mr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mr)
    files = []
    for i, x in enumerate((1.0, 1.1, 1.3), 1):
        f = tmp_path / f"liboqs_run{i}.csv"
        f.write_text(",".join(decision.CSV_COLS) + f"\nown:l,measured,ML-KEM-512,1,{x},2.0,3.0,800,768\n", encoding="utf-8")
        files.append(f)
    rows, diffs = mr.merge(files)
    assert rows[0]["keygen_ms"] == "1.1000" and diffs[0] == (30.0, "ML-KEM-512", "keygen_ms") and diffs[1][0] == 0
    assert mr.used(files) == [(0.0, "ML-KEM-512")]                                  # key generation is not a time the model uses
    m = {"repeat_max_rel_diff_pct": 30.0}
    assert "shared virtual machine" in decision._conditions(m) and "Two runs" in decision._conditions(m)             # files from before measure.sh
    new = decision._conditions({**m, "runs": 5, "virtual_machine": False, "clock_fixed": True})
    assert "without a virtual machine" in new and "5 runs" in new and "turbo off" in new and "exploratory" not in new


def test_run_sensitivity_uses_single_runs_and_ignores_files_of_another_measurement(tmp_path, monkeypatch):
    fise = _perf_folder(tmp_path, monkeypatch)
    main = (tmp_path / "perf_data" / "own_liboqs.csv").read_text()
    runs = tmp_path / "perf_data" / "runs"
    runs.mkdir()
    slow = "\n".join([main.splitlines()[0]] + [",".join(c[:5] + [str(float(c[5]) * 3), str(float(c[6]) * 3)] + c[7:]) for c in (l.split(",") for l in main.splitlines()[1:])]) + "\n"
    for i, text in enumerate((main, main, slow), 1):
        (runs / f"own_liboqs_run{i}.csv").write_text(text, encoding="utf-8")
    r = decision.from_sources(fise, tmp_path, "own_liboqs.csv")[0]
    assert r["run_sensitivity"]["changed_per_run"][:2] == [0, 0] and r["run_sensitivity"]["changed_max"] > 0
    for i in (1, 2, 3):
        (runs / f"own_liboqs_run{i}.csv").write_text(slow, encoding="utf-8")
    assert decision.from_sources(fise, tmp_path, "own_liboqs.csv")[0]["run_sensitivity"] is None
    t = decision._conditions({"runs": 5, "repeat_max_rel_diff_pct": 125.1, "repeat_op_pct": 17.6, "repeat_keygen_pct": 125.1})
    assert "at most 17.6 %" in t and "key generation, which the model does not use, differs by up to 125.1 %" in t


def test_errors_of_the_second_draft_are_caught():
    res = {"repeat_max_rel_diff_pct_max": 26.6, "repeat_pct_by_library": {"liboqs": 17.6, "OpenSSL": 26.6},
           "profiles_broken_by_other_tables": [{"choice": "ML-KEM-512", "ms": 25.76, "max_ms": 5}]}
    bad = ["Measurements with liboqs 0.17.0, where operation times differ by up to 26.6% across runs.",
           "ML-KEM-512 requires 35.7 ms in a profile where the budget is 5 ms.",
           "While existing literature provides high-level guidance or isolated benchmarks [Song et al., 2026], this paper differs."]
    good = ["The operation times differ by up to 17.6% between our five liboqs runs.", "ML-KEM-512 needs 25.76 ms, above its budget of 5 ms.",
            "A full ML-KEM-512 key exchange takes 35.7 ms on this device."]
    assert all(lint.overclaims(s, res) for s in bad) and not any(lint.overclaims(s, res) for s in good)
    a = method.strip_abstract_citations("Guidance exists [A, 2020; B, 2021]. It fails on the device of [A, 2020].")
    assert a == "Guidance exists. It fails on that device."
    assert "sources" in method.section_rules("The sources differ. Our model computes stable selections.", "comparative").lower()
    assert "Our model" not in method.section_rules("The sources differ. Our model computes stable selections.", "comparative")
    from pipeline.agents import literature
    e = literature.sheet_entry({"cite_key": "[S, 2026]", "title": "T", "authors": ["A B"], "year": 2026, "venue": "Not specified in document (likely a conference or journal)"})
    assert e["venue"] == ""
