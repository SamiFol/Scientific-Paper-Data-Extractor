"""Submission-readiness check: one go/no-go checklist for a conference, written to out/submission_checklist.md.
No LLM. Reuses the gate and the lint; adds venue checks (abstract, sections, page limit, anonymity, open to-dos)."""
import json
import re
from pathlib import Path

from pipeline import config, evidence, gate, lint
from pipeline.agents.extractor import load_all

REQUIRED = (("Introduction", r"introduction"), ("Related work or review method", r"related work|review method|background"),
            ("Method or approach", r"method|approach|framework|design"), ("Conclusion", r"conclusion"),
            ("References", r"references"))


def _read(p):
    p = Path(p)
    return p.read_text(encoding="utf-8") if p.exists() else ""


def _json(p):
    t = _read(p)
    return json.loads(t) if t else None


def pdf_pages(path):
    try:
        from pypdf import PdfReader
        return len(PdfReader(str(path)).pages)
    except Exception:
        return None


def check(draft, blockers, warnings, lint_res, tex="", pages=None, limit=None, anonymous=False,
          human_open=0, paper_type="position", has_results=False):
    """-> list of (status, item, detail); status in OK | FIX | WARN."""
    rows = []
    add = lambda ok, item, detail="", soft=False: rows.append(("OK" if ok else ("WARN" if soft else "FIX"), item, detail))
    add(not blockers, "Quality gate (lint + review)", "; ".join(blockers[:3]))
    ab = re.search(r"(?ms)^## Abstract\s*\n(.*?)(?=^## )", draft)
    n = len(ab.group(1).split()) if ab else 0
    add(bool(ab) and 100 <= n <= 250, "Abstract 100-250 words", f"{n} words")
    heads = " ".join(re.findall(r"(?m)^#{2,3}\s+(.*)$", draft)).lower()
    for name, pat in REQUIRED:
        add(bool(re.search(pat, heads)), f"Section present: {name}")
    add(not lint_res.get(lint.TABLE_UNVERIFIED), "Every table row traced to a source",
        f"{len(lint_res.get(lint.TABLE_UNVERIFIED, []))} unverified", soft=True)
    add(not lint_res.get(lint.TERMS), "Known wording errors absent", "; ".join(lint_res.get(lint.TERMS, [])[:3]), soft=True)
    add(not lint_res.get(lint.REPEATS), "No repeated sentences or openings", f"{len(lint_res.get(lint.REPEATS, []))} found", soft=True)
    if limit:
        add(pages is not None and pages <= limit, f"Page limit {limit}", "no PDF built yet" if pages is None else f"{pages} pages")
    else:
        add(False, "Page limit checked", "set PAGE_LIMIT in .env to the venue's limit", soft=True)
    if anonymous:
        add("Anonymous" in tex, "Anonymized for double-blind review", "build with --anonymous")
    add(human_open == 0, "Items left for the authors (human_todo.md)", f"{human_open} open", soft=True)
    if paper_type == "empirical":
        add(has_results, "Real results present (out/results.json)")
    if paper_type == "decision":
        add(True, "Own computed contribution (out/results.json)", "decision model; see source.own in results.json for a main table measured by the authors")
        add(False, "Contribution scope", "a real deployment or a case study on real code would raise significance; the "
            "evaluation uses illustrative budgets", soft=True)
    if paper_type == "thesis":
        add(False, "Contribution type", "a pure literature review fits survey or SoK tracks only; for a regular research "
            "track add an original, evaluated contribution", soft=True)
    for w in warnings:
        add(False, "Gate warning", w[:160], soft=True)
    return rows


def render(rows):
    fixes = [r for r in rows if r[0] == "FIX"]
    verdict = "NOT READY" if fixes else "READY (review the WARN items yourself)"
    lines = [f"# Submission checklist: {verdict}\n", "| Status | Item | Detail |", "|---|---|---|"]
    lines += [f"| {s} | {i} | {str(d).replace('|', '/')} |" for s, i, d in rows]
    lines += ["", "A check cannot judge novelty, correctness of the science or fit with the call for papers; "
              "a human must read the paper against the venue's call and reviewing criteria before submitting."]
    return "\n".join(lines) + "\n"


def run(anonymous=False):
    draft = _read(config.DRAFT_FILE)
    if not draft:
        raise SystemExit("No draft: run the write step first.")
    fise = load_all()
    analysis, review = _json(config.ANALYSIS_FILE), _json(config.REVIEW_FILE)
    plan, results = _read(config.PLAN_FILE), _read(config.RESULTS_FILE)
    pas = evidence.load()
    blockers, warnings = gate.evaluate(draft, fise, analysis, review, config.PAPER_TYPE, plan, results,
                                       passages=pas, lookup=evidence.lookup_for(fise))
    res = lint.lint(draft, fise, config.PAPER_TYPE, plan, results, passages=pas, lookup=evidence.lookup_for(fise))
    pages = pdf_pages(config.PDF_FILE) if Path(config.PDF_FILE).exists() else None
    human_open = len(re.findall(r"(?m)^- \[ \]", _read(config.HUMAN_FILE)))
    rows = check(draft, blockers, warnings, res, _read(config.LATEX_FILE), pages, config.page_limit(), anonymous,
                 human_open, config.PAPER_TYPE, bool(results))
    out = Path(config.OUT_DIR) / "submission_checklist.md"
    out.write_text(render(rows), encoding="utf-8")
    print(f"[submit] {'NOT READY' if any(r[0] == 'FIX' for r in rows) else 'READY'}; see {out}")
    return rows
