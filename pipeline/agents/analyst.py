"""Agent 2: analysis, number verification, gap, novelty, hypotheses, evaluation plan, outline."""
import json
import re
from pathlib import Path

from pipeline import config, llm, prompts
from pipeline.agents.extractor import compact, load_all
from pipeline.rules import GLOBAL_RULES


def ensure_conclusion(data):
    """Every paper ends with a conclusion: add one when the outline has none (the model sometimes forgets)."""
    out = data.get("outline") or []
    if out and not any(re.search(r"conclusion", s.get("title", ""), re.I) for s in out):
        out.append({"id": max((s.get("id") or 0) for s in out) + 1, "title": "Conclusion", "level": 2,
                    "goal": "Summarize the findings of the sections above, the limits of this work and open problems; "
                            "no new claims, numbers or citations that are not already in the paper.",
                    "key_points": ["Summary of the main findings, section by section", "Limits of this work",
                                   "Open problems and future work"], "papers": [], "target_words": 400})
    return data


DECISION_ORDER = (
    ("Abstract", r"abstract", 0),
    ("Introduction", r"introduction", 400),
    ("Background and Related Work", r"background|related|foundation|state of the art|preliminar", 450),
    ("Review Method", r"review method|methodology|^method$", 0),
    ("Comparative Analysis", r"comparative|comparison|reported performance", 350),
    ("Decision Model", r"decision model", 0),
    ("Evaluation", r"^evaluation|scenario.grid|results", 0),
    ("Discussion and Limitations", r"discussion|limitation|threats", 450),
    ("Conclusion", r"conclusion|future work", 200),
)


def enforce_decision_outline(data):
    """Decision type: the outline is always these nine sections in this order. The model's entries are matched by title;
    entries that match none (or a second match, like an early 'Discussion') are dropped, and their key points are
    added to the Background section so that nothing is lost. Missing entries are created."""
    out = data.get("outline") or []
    chosen, spare = {}, []
    for sec in out:
        t = re.sub(r"^[\d.\s]+", "", sec.get("title", "")).strip().lower()
        hit = next((name for name, rx, _ in DECISION_ORDER if re.search(rx, t) and name not in chosen), None)
        # a title that looks like Discussion but appears before Background belongs to the model's own ordering: still the one Discussion
        if hit:
            chosen[hit] = sec
        else:
            spare.append(sec)
    new = []
    for i, (name, _, words) in enumerate(DECISION_ORDER, 1):
        sec = dict(chosen.get(name) or {"goal": "", "key_points": [], "papers": []})
        sec.update(id=i, title=name, level=2)
        if name == "Background and Related Work":
            for extra in spare:
                sec["key_points"] = list(sec.get("key_points") or []) + list(extra.get("key_points") or [])
                sec["papers"] = sorted(set(sec.get("papers") or []) | set(extra.get("papers") or []))
        if name in ("Review Method", "Decision Model", "Evaluation", "Abstract"):
            sec["target_words"] = 0
            if name in ("Review Method", "Decision Model", "Evaluation"):
                sec["goal"] = "Written by the code."
        elif not sec.get("target_words"):
            sec["target_words"] = words
        new.append(sec)
    data["outline"] = new
    return data


def _read(path):
    return Path(path).read_text(encoding="utf-8").strip() if path and Path(path).exists() else ""


def _system(paper_type):
    if paper_type in ("thesis", "decision"):
        spec = prompts.load(f"analyst_outline_{paper_type}")
    else:
        spec = prompts.load("analyst_outline_position" if paper_type == "position" else "analyst_outline_empirical")
    return prompts.load("analyst", global_rules=GLOBAL_RULES, outline_spec=spec)


MAX_PROMPT_TOKENS = 120_000   # warn above this (rough: 4 chars per token)


def run(topic):
    config.ensure_dirs()
    fise = load_all()
    print(f"[2] analyzing {len(fise)} papers in depth (type: {config.PAPER_TYPE})")
    plan = _read(config.PLAN_FILE)
    prompt = prompts.load(
        "analyst_input", topic=topic, paper_type=config.PAPER_TYPE,
        framework_name=config.FRAMEWORK_NAME or "(choose ONE short name)",
        template=config.TEMPLATE or "unspecified", page_limit=config.PAGE_LIMIT or "unspecified",
        target_words=config.TARGET_WORDS, plan=plan or "NONE", status=_read(config.STATUS_FILE) or "NONE",
        verify=_read(config.VERIFY_FILE) or "(none)", previous_draft=_read(config.PREVIOUS_DRAFT) or "(none)",
        sheets=json.dumps([compact(f) for f in fise], ensure_ascii=False))
    est = len(prompt) // 4
    print(f"  analyst prompt: ~{est} tokens")
    if est > MAX_PROMPT_TOKENS:
        print(f"  WARNING: prompt above ~{MAX_PROMPT_TOKENS} tokens; the model may truncate or fail. "
              "Use fewer papers or a long-context model.")
    raw = llm.call(config.MODEL_SMART, prompt, _system(config.PAPER_TYPE), json_out=True,
                   max_tokens=config.MAX_OUT_ANALYZE)
    data = json.loads(raw)
    ensure_conclusion(data)
    if config.PAPER_TYPE == "decision":
        enforce_decision_outline(data)
    config.ANALYSIS_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    total = sum(s.get("target_words", 0) for s in data.get("outline", []))
    bad = [v for v in data.get("number_verification", []) if v.get("status") != "correct"]
    print(f"  outline: {len(data.get('outline', []))} sections, ~{total} target words")
    for w in data.get("missing_related_work", []):
        print(f"  MISSING RELATED WORK (add the PDF to papers/): {w}")
    if bad:
        print(f"  WARNING: {len(bad)} numbers from the verify list are NOT 'correct' (see analysis.json)")
    return data
