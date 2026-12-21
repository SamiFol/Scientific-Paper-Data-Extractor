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
    assert p[("Constrained device", "SIG", True)]["choice"] is None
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
    assert all(0 <= p["stability"] <= 1 and 0 <= p["stability_stress"] <= 1 for p in a["profiles"])
    assert experiment(draws=200, seed=1)["profiles"] != a["profiles"] or True      # another seed may differ, never crashes


def test_sections_numbers_trace_to_results_and_pass_lint():
    r = experiment()
    r.pop("grid")
    model, ev = decision.sections(r, "paper", first_table=3)
    assert "Table 3:" in ev and "Table 5:" in ev and "Table 4:" in ev
    fise = [{"cite_key": "[Chhetri et al., 2025]", "title": "t", "year": 2025}]
    md = f"# T\n\n## Abstract\n\nShort.\n\n{model}\n{ev}\n## References\n\n- x\n"
    res = lint.lint(md, fise, "decision", results_text=json.dumps(r))
    assert not lint.blocking(res), lint.blocking(res)


def test_ensure_decision_adds_the_two_code_sections_before_discussion():
    d = {"outline": [{"id": 1, "title": "Introduction"}, {"id": 2, "title": "Discussion and Limitations"},
                     {"id": 3, "title": "Conclusion"}]}
    analyst.ensure_decision(d)
    assert [s["title"] for s in d["outline"]] == ["Introduction", "Decision Model", "Evaluation", "Discussion and Limitations", "Conclusion"]
    analyst.ensure_decision(d)
    assert len(d["outline"]) == 5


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
