"""Agent 3: write the paper section by section, following the global rules and framework_spec."""
import hashlib
import json
import re

from pipeline import decision, method, config, evidence, llm, prompts
from pipeline.agents.extractor import load_all
from pipeline.common import CITE_RE, cite_parts, fix_year
from pipeline.rules import GLOBAL_RULES

TYPES = ("position", "empirical", "thesis", "decision")
REVIEW_LIKE = ("thesis", "decision")
CONTEXT_KEYS = ("paper_title", "research_gap", "novelty_statement", "framework_spec", "hypotheses",
                "evaluation_plan", "themes", "comparison_table")


def _words(t):
    return len(t.split())


def _slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:40] or "section"


def _system():
    t = config.PAPER_TYPE if config.PAPER_TYPE in TYPES else "position"
    return prompts.load("writer", global_rules=GLOBAL_RULES, type_rules=prompts.load(f"writer_type_{t}"))


SOURCES_ONLY = ("background", "comparative")            # sections about the sources: the model's results are not shown to the writer, so they cannot end up there


def section_rules(title):
    """The rules of one section from prompts/writer_decision_sections.md ('[Title]' starts a block)."""
    text = "\n" + prompts.load("writer_decision_sections")
    for block in re.split(r"\n(?=\[[^\]\n]+\]\n)", text):
        m = re.match(r"\s*\[([^\]]+)\]\n(.*)", block, re.S)
        if m and m.group(1).strip().lower() == title.strip().lower():
            return f"RULES FOR THIS SECTION ({m.group(1)}):\n{m.group(2).strip()}"
    return ""


def guidance(title):
    """Section rules and computed facts, for every step that rewrites a section (writer, fix loop, peer revision, final step)."""
    if config.PAPER_TYPE != "decision":
        return ""
    facts = ""
    if not title.lower().startswith(SOURCES_ONLY) and config.RESULTS_FILE.exists():
        try:
            facts = decision.writer_facts(json.loads(config.RESULTS_FILE.read_text(encoding="utf-8")))
        except (KeyError, ValueError):
            facts = ""
    return "\n\n".join(x for x in (section_rules(title), facts) if x)


def _sources(section, fise):
    wanted = set(section.get("papers") or [])
    return [f for f in fise if f["cite_key"] in wanted] or fise


def _first_sentence(text):
    body = re.sub(r"^#+ .*\n", "", text.strip(), count=1).strip()
    return re.split(r"(?<=[.!?])\s", body, maxsplit=1)[0][:160]


def _shorten(text, limit):
    """Ask the model to cut a text that is far above its word limit (at most twice). The result is used only if it adds no number and no citation
    that the original did not have and is really shorter; otherwise the original stays (a missing cut is better than a changed claim)."""
    nums = lambda t: set(re.findall(r"\d+(?:,\d{3})*(?:\.\d+)?", t))
    cites = lambda t: {m.group(0) for m in CITE_RE.finditer(t)}
    note = ""
    for attempt in (1, 2):
        new = llm.call(config.MODEL_SMART, prompts.load("writer_shorten", limit=limit, text=note + text), _system(), max_tokens=config.MAX_OUT_WRITE, temperature=0.2).strip()
        added_n, added_c = nums(new) - nums(text), cites(new) - cites(text)
        if new and 0.6 * limit <= _words(new) < _words(text) and not added_n and not added_c:      # a cut-off answer is no shortening
            print(f"  shortened {_words(text)} -> {_words(new)} words")
            return new
        print(f"  shortening attempt {attempt} rejected (new numbers {sorted(added_n)[:4]}, new citations {sorted(added_c)[:3]}, {_words(new)} words)")
        note = (f"(The previous attempt was rejected because it added {sorted(added_n)[:6] + sorted(added_c)[:3]} or was not shorter. "
                "Only delete words and sentences; do not rewrite numbers or citations.)\n\n")
    return text


def _write_section(i, sec, ctx, fise, written, openings, title, topic, status, plan="", results="", excerpts="", own="", facts=""):
    target = int(sec.get("target_words") or 400)
    level = int(sec.get("level") or 2)
    head = "#" * level + " " + sec["title"]
    kp = json.dumps(sec.get("key_points"), ensure_ascii=False)
    extras = []
    if "figure 1" in (kp + sec.get("goal", "")).lower():
        extras.append(prompts.load("writer_extra_figure1"))
    if "table 1" in (kp + sec.get("goal", "")).lower():
        extras.append(prompts.load("writer_extra_table1"))
    if "algorithm" in sec["title"].lower() or "pseudocode" in kp.lower():
        extras.append(prompts.load("writer_extra_algorithm"))
    if own:                           # the model must describe the paper's own contribution exactly as the code did
        extras.append("OWN CONTRIBUTION, already written by the code (describe the decision model and its findings ONLY as these "
                      "two sections do; copy numbers exactly; do not add constraints, metrics or claims that are not here):\n" + own)
    if config.PAPER_TYPE == "decision" and section_rules(sec["title"]):
        extras.append(section_rules(sec["title"]))
    if facts:
        extras.append(facts)
    dump = lambda x: json.dumps(x, ensure_ascii=False)
    prompt = prompts.load(
        "writer_section", title=title, topic=topic, paper_type=config.PAPER_TYPE,
        cite_keys=", ".join(f["cite_key"] for f in fise), plan=plan or "NONE",
        results=results or "NONE (no experiment has been run)",
        status=status or "NONE (no experiments of our own)", analysis=dump(ctx),
        sheets=dump(_sources(sec, fise)), excerpts=excerpts or "NONE (RAG is off: use the sheets)",
        openings=dump(openings),
        previous_end=" ".join(written[-1].split()[-200:]) if written else "(first section)",
        index=i, section_title=sec["title"], goal=sec.get("goal"), key_points=kp, target=target,
        min_words=int(target * 0.9), extras="\n".join(extras), head=head)
    text = llm.call(config.MODEL_SMART, prompt, _system(), max_tokens=config.MAX_OUT_WRITE, temperature=0.5)
    if _words(text) < 0.7 * target:
        print(f"  too short ({_words(text)}/{target}), expanding...")
        text = llm.call(config.MODEL_SMART,
                        prompts.load("writer_expand", target=target, sheets=dump(_sources(sec, fise)), text=text),
                        _system(), max_tokens=config.MAX_OUT_WRITE, temperature=0.5)
    return text


def _references(fise):
    lines = []
    for f in sorted(fise, key=lambda x: x["cite_key"]):
        authors = ", ".join(a if isinstance(a, str) else a.get("name", "") for a in (f.get("authors") or []))
        lines.append(f"- {f['cite_key']} {authors} ({fix_year(f.get('year'), f.get('arxiv_id'))}). {f.get('title')}. {'' if (f.get('venue') or 'N/A').strip().lower() in ('n/a', 'na', 'none', 'unknown') else f.get('venue')}")
    return "\n".join(lines)


def _run_decision(fise):
    """Decision type: compute the scenario grid from the performance table in the PDFs, write out/results.json
    (summary: every number of our own) and out/decision_grid.json (all cells), return the two code-written sections."""
    out = decision.from_sources(fise, config.PAPERS_DIR)
    if not out:
        raise RuntimeError("type 'decision' needs a performance table (rows like 'ML-KEM-512 L1 0.253 0.070 0.084 800 768') "
                           "in one of the PDFs in papers/; none was found")
    res, perf = out
    grid = res.pop("grid")
    config.RESULTS_FILE.write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    (config.OUT_DIR / "decision_grid.json").write_text(json.dumps(grid, ensure_ascii=False), encoding="utf-8")
    (config.OUT_DIR / "decision_grid.csv").write_text(decision.grid_csv(grid), encoding="utf-8")
    extra = decision.extra_csv(config.PAPERS_DIR)
    if extra:
        (config.OUT_DIR / "extra_tables.csv").write_text(extra, encoding="utf-8")
    evidence.save({perf[0]: [perf[3]]})        # the source page is evidence: its numbers are traceable
    print(f"[3] decision analysis: {res['grid_size']} grid cells, FIPS effect {res['fips_effect']} -> {config.RESULTS_FILE}")
    return decision.sections({**res, "grid": grid}, config.DOC_NOUN, first_table=3)      # Figure 1 needs the cells


def refresh_computed(fise):
    """Compute results.json and the code-written parts again and put them into the present sections; the prose stays as it is. No model is asked."""
    model, evaluation = _run_decision(fise)
    res = json.loads(config.RESULTS_FILE.read_text(encoding="utf-8"))
    for f in sorted(config.SECTIONS_DIR.glob("*.md")):
        text = f.read_text(encoding="utf-8")
        t = method.section_title(text).lower()
        prose, table = method.split_tables(text)
        if t == "decision model":
            f.write_text(model, encoding="utf-8")
        elif t == "evaluation":
            f.write_text(evaluation, encoding="utf-8")
        elif table and (res.get("source") or {}).get("own"):
            f.write_text(prose + "\n" + decision.measured_tables(res, config.DOC_NOUN, 1) + "\n", encoding="utf-8")
    files = [f for f in config.SECTIONS_DIR.glob("*.md")]
    known = {f["cite_key"] for f in fise if f.get("kind") != "standard"}
    used = {k for f in files if not method.is_method_title(method.section_title(f.read_text(encoding="utf-8"))) for m in CITE_RE.finditer(f.read_text(encoding="utf-8")) for k in cite_parts(m.group(1))} & known
    plan = config.PLAN_FILE.read_text(encoding="utf-8").strip() if config.PLAN_FILE.exists() else ""
    for f in files:
        if method.is_method_title(method.section_title(f.read_text(encoding="utf-8"))):
            f.write_text(method.review_method(fise, plan, config.DOC_NOUN, table=False, cited=len(used)), encoding="utf-8")


def _drop_stale_sections(body_secs):
    """A new outline (analysis changed) must not reuse sections or the abstract written for the old one."""
    sig = hashlib.sha256("\n".join(f"{s['level']}|{s['title']}" for s in body_secs).encode()).hexdigest()[:16]
    marker = config.SECTIONS_DIR / ".outline"
    old = marker.read_text(encoding="utf-8").strip() if marker.exists() else None
    if old != sig:
        stale = [f for f in config.SECTIONS_DIR.glob("*.md") if not method.is_kept(f)]
        if stale:
            from pipeline import cache
            cache.backup()
            print(f"[3] the outline changed: removing {len(stale)} section file(s) written for the old outline")
        for f in stale:
            f.unlink()
        marker.write_text(sig, encoding="utf-8")


def run(topic, venue=None):
    config.ensure_dirs()
    analysis = json.loads(config.ANALYSIS_FILE.read_text(encoding="utf-8"))
    fise = load_all()
    outline = analysis.get("outline", [])
    title = analysis.get("paper_title", topic)
    ctx = {k: analysis[k] for k in CONTEXT_KEYS if k in analysis}
    status = config.STATUS_FILE.read_text(encoding="utf-8").strip() if config.STATUS_FILE.exists() else ""

    plan = config.PLAN_FILE.read_text(encoding="utf-8").strip() if config.PLAN_FILE.exists() else ""
    dec = _run_decision(fise) if config.PAPER_TYPE == "decision" else None      # writes out/results.json before it is read
    results = config.RESULTS_FILE.read_text(encoding="utf-8").strip() if config.RESULTS_FILE.exists() else ""
    res_json = json.loads(results) if dec and results else {}
    facts = decision.writer_facts(res_json) if (res_json.get("source") or {}) and res_json.get("strategies") else ""
    skip = ("abstract", "reference") + (() if results else ("results", "experimental results"))
    for s_ in outline:
        if not results and s_["title"].lower().lstrip("0123456789. ").startswith(("results", "experimental results")):
            print(f"[3] no results.json: skipping section '{s_['title']}' (no invented results)")
    body_secs = [s for s in outline if not s["title"].lower().lstrip("0123456789. ").startswith(skip)]
    index = None
    if config.USE_RAG:                    # --rag: index the PDFs once, then retrieve passages per section
        index = evidence.open_index()
        evidence.build_index(index)
    _drop_stale_sections(body_secs)
    written, openings, intro_text = [], [], ""
    for i, sec in enumerate(body_secs, 1):
        f = config.SECTIONS_DIR / f"{i:02d}_{_slug(sec['title'])}.md"
        title_l = sec["title"].lower().lstrip("0123456789. ")
        if config.PAPER_TYPE in REVIEW_LIKE and method.is_method_title(sec["title"]):
            text = method.review_method(fise, plan, config.DOC_NOUN, table=config.PAPER_TYPE == "thesis")   # code-written: what this project really did
            f.write_text(text, encoding="utf-8")
        elif dec and title_l in ("decision model", "evaluation"):
            text = dec[0] if title_l == "decision model" else dec[1]           # code-written from out/results.json
            f.write_text(text, encoding="utf-8")
        elif f.exists():
            print(f"[3] skipping section {i} (already written)")
            text = f.read_text(encoding="utf-8")
        else:
            print(f"[3] writing section {i}/{len(body_secs)}: {sec['title']}")
            excerpts = ""
            if index is not None:
                excerpts, found = evidence.for_section(sec, fise, index=index)
                evidence.save(found)
            about_sources = bool(dec) and title_l.startswith(SOURCES_ONLY)
            text = _write_section(i, sec, ctx, fise, written, openings, title, topic, status, plan,
                                  "NONE (this section is about the sources only)" if about_sources else results,
                                  excerpts, own="\n\n".join(dec) if dec and not about_sources else "", facts="" if about_sources else facts)
            target = int(sec.get("target_words") or 0)
            if config.PAPER_TYPE == "decision" and target:                    # before the code-written tables are put in: only prose is cut
                text = method.clean_model_text(text, title_l)
                if _words(text) > 1.2 * target and not any(ln.lstrip().startswith("|") for ln in text.split("\n")):    # the page limit is hard: the models overrun their budgets
                    text = _shorten(text, int(1.1 * target))
            if config.PAPER_TYPE in REVIEW_LIKE and title_l.startswith("comparative") \
                    and not re.search(r"(?i)(reported|measured) performance of the algorithms", text):
                perf = method.find_perf_table(fise, config.PAPERS_DIR)
                if perf:                      # tables built by code from the source's own table
                    first = 2 if config.PAPER_TYPE == "thesis" else 1           # thesis: Table 1 = the list of sources
                    own_main = (res_json.get("source") or {}).get("own")
                    text = method.replace_tables(text, decision.measured_tables(res_json, config.DOC_NOUN, first) if own_main
                                                 else method.comparison_tables(*perf[:3], first_table=first))
                    if first == 2:
                        text = re.sub(r"\bTable 1\b", "Tables 2 and 3", text.split("### Reported performance")[0]) \
                            + "### Reported performance" + text.split("### Reported performance", 1)[1]
                    evidence.save({perf[0]: [perf[3]]})     # the source page is evidence: its numbers are traceable
            text = method.noun_fix(text, config.DOC_NOUN)
            if config.PAPER_TYPE == "decision":
                text = method.clean_model_text(text, title_l)
                if title_l.startswith("background") and intro_text:
                    text = method.drop_repeats(intro_text, text)               # the Introduction already said it
                text = method.with_heading(text, "#" * int(sec.get("level") or 2) + " " + sec["title"])
            f.write_text(text, encoding="utf-8")
        if config.PAPER_TYPE == "decision" and title_l == "introduction":
            text = method.add_roadmap(text, [x["title"] for x in body_secs])      # the model's own roadmap omits sections
            intro_text = text
            f.write_text(text, encoding="utf-8")
        written.append(text)
        openings.append(_first_sentence(text))

    body = "\n\n".join(written)
    abs_file = config.SECTIONS_DIR / "00_abstract.md"
    if abs_file.exists():
        abstract = abs_file.read_text(encoding="utf-8")
    else:
        print("[3] writing the abstract")
        abstract = llm.call(config.MODEL_SMART, prompts.load("writer_abstract", title=title,
                            paper_type=config.PAPER_TYPE, body=body) + (f"\n\n{section_rules('Abstract')}\n\n{facts}" if facts else ""), _system(), max_tokens=2000)
        abstract = method.noun_fix(abstract, config.DOC_NOUN)
        if config.PAPER_TYPE == "decision":
            abstract = method.clean_model_text(abstract, "abstract")
            if _words(abstract) > 195:
                abstract = method.clean_model_text(_shorten(abstract, 185), "abstract")
            abstract = method.with_heading(method.strip_abstract_citations(abstract), "## Abstract")
        abs_file.write_text(abstract, encoding="utf-8")

    if config.PAPER_TYPE == "decision":      # the references list only what is cited: say how many of the sources that is
        known = {f["cite_key"] for f in fise if f.get("kind") != "standard"}
        used = {k for t in written + [abstract] if not t.lstrip().startswith("## Review Method")
                for m in CITE_RE.finditer(t) for k in cite_parts(m.group(1))} & known
        for idx, t in enumerate(written):
            if t.lstrip().startswith("## Review Method"):
                written[idx] = method.noun_fix(method.review_method(fise, plan, config.DOC_NOUN, table=False, cited=len(used)), config.DOC_NOUN)
                (config.SECTIONS_DIR / f"{idx + 1:02d}_{_slug(body_secs[idx]['title'])}.md").write_text(written[idx], encoding="utf-8")
        body = "\n\n".join(written)
    draft = f"# {title}\n\n{abstract}\n\n{body}\n\n## References\n\n{_references(fise)}\n"
    config.DRAFT_FILE.write_text(draft, encoding="utf-8")
    print(f"  full draft: ~{_words(body) + _words(abstract)} words -> {config.DRAFT_FILE}")
