"""Fix loop: rewrite ONLY the sections with blocking issues, then re-run lint + reviewer (max 2 rounds)."""
import json
import re

from pipeline import config, evidence, gate, llm, method, prompts
from pipeline.agents import reviewer, writer
from pipeline.agents.extractor import load_all
from pipeline.common import CITE_RE, cite_parts
from pipeline.rules import GLOBAL_RULES

MAX_ROUNDS = 2


def needle(item):
    """Three consecutive words from the issue text (citations are stripped in lint contexts)."""
    m = re.search(r"\.\.\.(.+)\.\.\.", item)
    words = (m.group(1) if m else item).split()
    words = words[1:4] if len(words) > 5 and m else words[:3]    # first word may be cut mid-word
    return " ".join(words)


def locate(issue, files):
    """Return the section file containing the issue text, or None."""
    issue = issue.split(" -> ")[0]                       # "sentence -> why": only the sentence is in the file
    n = needle(issue)
    whole = " ".join(CITE_RE.sub(" ", issue).split())
    def plain(f):                                   # lint reads the prose without citations: compare in the same form
        return " ".join(CITE_RE.sub(" ", f.read_text(encoding="utf-8")).split())
    exact = next((f for f in files if len(whole.split()) >= 5 and (whole in plain(f) or whole.rsplit(" ", 1)[0] in plain(f))), None)      # a full sentence: its first three words may occur elsewhere
    return exact or next((f for f in files if n and n in plain(f)), None)


def collect(review, files):
    """{section_file: [issue, ...]} from lint blockers and unsupported claims."""
    out = {}
    files = [f for f in files if not method.is_code_file(f, config.PAPER_TYPE) and not method.is_kept(f)]   # code-written sections are never rewritten
    res = gate.lint.lint(config.DRAFT_FILE.read_text(encoding="utf-8"), load_all(), config.PAPER_TYPE,
                         _read(config.PLAN_FILE), _read(config.RESULTS_FILE), passages=evidence.load(),
                         lookup=evidence.lookup_for(load_all()))
    for cat in gate.lint.BLOCKING:
        for item in res.get(cat, []):
            f = locate(item, files)
            if f:
                out.setdefault(f, []).append(f"{cat}: {item}")
    for c in (review or {}).get("claims", []):
        if c.get("status") == "unsupported":
            f = locate(str(c.get("claim")), files)
            if f:
                out.setdefault(f, []).append(f"unsupported claim: {c.get('claim')}" + (f" ({c['note']})" if c.get("source") == "sentence check" else ""))
    end = next((f for f in files if "conclusion" in f.name), None)
    for m in gate.split_mismatches((review or {}).get("abstract_conclusion_mismatches", []))[0]:
        if end:
            out.setdefault(end, []).append(f"abstract and conclusion contradict each other: {m}")
    return out


def _read(p):
    return p.read_text(encoding="utf-8") if p.exists() else ""


def rewrite(path, issues, fise):
    text = path.read_text(encoding="utf-8")
    keys = {k for m in CITE_RE.finditer(text) for k in cite_parts(m.group(1))}
    sheets = [f for f in fise if f["cite_key"] in keys]
    prompt = prompts.load("fixer_rewrite", issues="\n".join(f"- {i}" for i in issues),
                          sheets=json.dumps(sheets, ensure_ascii=False), section=text)
    prompt += "\n\n" + writer.guidance(method.section_title(text))
    new = llm.call(config.MODEL_SMART, prompt, prompts.load("fixer", global_rules=GLOBAL_RULES), max_tokens=config.MAX_OUT_WRITE)
    if config.PAPER_TYPE == "decision":
        new = method.clean_model_text(new, path.stem)
        new = method.with_heading(new, method.first_heading(text)) if method.first_heading(text) else new
    path.write_text(new, encoding="utf-8")


def rebuild(fise):
    """Reassemble paper_draft.md from the section files (same layout as writer.run)."""
    old = _read(config.DRAFT_FILE)
    title = old.splitlines()[0] if old.startswith("# ") else "# Untitled"
    files = sorted(f for f in config.SECTIONS_DIR.glob("*.md") if not f.name.startswith("00_"))
    abstract = _read(config.SECTIONS_DIR / "00_abstract.md")
    body = "\n\n".join(f.read_text(encoding="utf-8") for f in files)
    config.DRAFT_FILE.write_text(f"{title}\n\n{abstract}\n\n{body}\n\n## References\n\n{writer._references(fise)}\n",
                                 encoding="utf-8")


def run(rounds=MAX_ROUNDS):
    """Return the blockers left after the loop (empty list = gate-clean)."""
    fise = load_all()
    lookup = evidence.lookup_for(fise)
    for n in range(1, rounds + 1):
        review = json.loads(_read(config.REVIEW_FILE) or "null")
        blockers, _ = gate.evaluate(_read(config.DRAFT_FILE), fise, None, review, config.PAPER_TYPE,
                                    _read(config.PLAN_FILE), _read(config.RESULTS_FILE), evidence.load(),
                                    lookup=lookup)
        blockers = [b for b in blockers if not b.startswith("review: stale") and "no review" not in b]
        if not blockers:
            print(f"[fix] nothing to fix (round {n})")
            return []
        files = sorted(config.SECTIONS_DIR.glob("*.md"))                      # the abstract too: it repeats the overclaims of the sections
        todo = collect(review, files)
        if not todo:
            print("[fix] blockers remain but none maps to a section; fix by hand:")
            return blockers
        print(f"[fix] round {n}/{rounds}: rewriting {len(todo)} section(s): " + ", ".join(f.name for f in todo))
        for f, issues in todo.items():
            rewrite(f, issues, fise)
        rebuild(fise)
        reviewer.run()
    review = json.loads(_read(config.REVIEW_FILE) or "null")
    blockers, _ = gate.evaluate(_read(config.DRAFT_FILE), fise, None, review, config.PAPER_TYPE,
                                _read(config.PLAN_FILE), _read(config.RESULTS_FILE), evidence.load(),
                                lookup=lookup)
    return blockers
