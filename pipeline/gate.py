"""Blocking quality gate: runs before LaTeX/PDF export. --force bypasses it."""
import json
import re
from pathlib import Path

from pipeline import config, evidence
from pipeline import lint
from pipeline.agents.extractor import load_all
from pipeline.common import sha256


class GateError(RuntimeError):
    """The draft is not allowed to be exported."""


OMISSION_RE = re.compile(r"(?i)\b(does|do|did|is|are|was|were) not (explicitly |directly |specifically )?(state|mention|report|include|repeat|restate|discuss|specify|list|provide|stated|mentioned|"
                         r"reported|included|repeated|restated|discussed|specified|listed|provided|present)\b|\b(omits?|omitted|lacks?|leaves? out)\b|\b(absent|missing) (from|in)\b|\bonly (mentioned|stated|reported) in\b")
CONFLICT_RE = re.compile(r"(?i)contradict|conflict|disagree|inconsisten|\bwhereas the conclusion (says|states|claims|reports)")


def split_mismatches(items):
    """(contradictions, omissions). A conclusion need not repeat every number of the abstract: an omission is a warning, a contradiction blocks."""
    bad, soft = [], []
    for m in items or []:
        t = str(m)
        (soft if OMISSION_RE.search(t) and not CONFLICT_RE.search(t) else bad).append(t)
    return bad, soft


REQUIRED = ("abstract", "introduction", "conclusion")


def missing_sections(draft):
    """The exporter builds the paper from the '## ' headings: text without one is lost, so a missing heading blocks."""
    heads = [h.strip().lower() for h in re.findall(r"(?m)^##\s+(?:[\d.]+\s+)?(.+)$", draft)]
    return [r for r in REQUIRED if not any(h.startswith(r) for h in heads)]


def evaluate(draft, fise, analysis, review, paper_type, plan_text="", results_text="", passages=None, lookup=None):
    """Return (blockers, warnings) as lists of strings; pure, no I/O."""
    blockers, warnings = [], []
    res = lint.lint(draft, fise, paper_type, plan_text, results_text, passages=passages, lookup=lookup)
    for cat, n in lint.blocking(res):
        blockers.append(f"lint: {cat}: {n} (e.g. {res[cat][0][:90]})")

    if paper_type == "decision":
        for name in missing_sections(draft):
            blockers.append(f"structure: the section heading '## {name.capitalize()}' is missing; the export would lose its text")

    if review is None:
        blockers.append("review: no review found; run `python main.py --step review`")
    else:
        if review.get("_draft_sha256") != sha256(draft):
            blockers.append("review: stale (the draft changed after the review); run `--step review` again")
        for c in review.get("claims", []):
            if c.get("status") == "unsupported":
                blockers.append(f"review: unsupported claim: {str(c.get('claim'))[:110]}")
        contradictions, omissions = split_mismatches(review.get("abstract_conclusion_mismatches"))
        warnings += [f"in the abstract or the conclusion only: {m[:140]}" for m in omissions]
        for m in contradictions:
            blockers.append(f"review: abstract/conclusion mismatch: {str(m)[:110]}")

    nov = (analysis or {}).get("novelty_statement") or {}
    if nov.get("distinguishable") is False:
        warnings.append("NOVELTY NOT DISTINGUISHABLE from related work; sharpen it: "
                        + "; ".join(nov.get("sharpening_suggestions", [])[:3]))
    rec = ((analysis or {}).get("paper_type_recommendation") or {}).get("type")
    if rec and rec != paper_type and paper_type != "decision":     # decision is a deliberate choice
        warnings.append(f"the analyst recommends type '{rec}' but you run --type {paper_type}")
    return blockers, warnings


def _load_json(path):
    p = Path(path)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def _read(path):
    p = Path(path)
    return p.read_text(encoding="utf-8") if p.exists() else ""


def run(force=False):
    draft_path = Path(config.DRAFT_FILE)
    if not draft_path.exists():
        raise GateError(f"No draft found at {draft_path}; run the write step first.")
    fise = load_all()
    blockers, warnings = evaluate(
        draft_path.read_text(encoding="utf-8"), fise, _load_json(config.ANALYSIS_FILE),
        _load_json(config.REVIEW_FILE), config.PAPER_TYPE, _read(config.PLAN_FILE), _read(config.RESULTS_FILE),
        evidence.load(), lookup=evidence.lookup_for(fise))
    for w in warnings:
        print(f"[gate] !!! WARNING: {w}")
    if blockers and not force:
        raise GateError("Export blocked by the quality gate:\n  - " + "\n  - ".join(blockers)
                        + "\nFix the draft, or bypass with --force.")
    if blockers:
        print(f"[gate] FORCED: continuing despite {len(blockers)} blocking issue(s):")
        for b in blockers:
            print(f"  - {b}")
    else:
        print("[gate] passed")
