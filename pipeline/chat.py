"""The whole paper in ONE request, for a chat window or for an API.
  --step prepare   writes out/chat/send_to_chat.md (rules, facts, sources). No key needed: upload it to Claude, Grok, Gemini or ChatGPT.
  --step import    reads the answer (out/chat/answer.md), checks it and puts it into the paper. No key needed.
  --step ask       sends the same file to an API model, saves the answer and imports it; problems go back to the model (at most twice).
An answer with a blocking problem is not used: the present text stays and out/chat/send_back.md says what to correct."""
import json
import re

from pipeline import cache, config, decision, evidence, fixloop, lint, llm, method, prompts
from pipeline.agents import writer
from pipeline.agents.extractor import load_all
from pipeline.common import CITE_RE, cite_parts, strip_code
from pipeline.rules import GLOBAL_RULES

ROUNDS = 2                       # corrections asked from an API model
MAX_OUT = 16000                  # tokens for a whole short paper
SYSTEM = "You are the author of a scientific paper. Follow the file exactly."


def folder():
    d = config.OUT_DIR / "chat"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _paths():
    d = folder()
    return d / "send_to_chat.md", d / "answer.md", d / "send_back.md"


def _is_code(title):
    return title.strip().lower() in method.CODE_TITLES.get(config.PAPER_TYPE, ())


def _analysis():
    if not config.ANALYSIS_FILE.exists():
        raise RuntimeError("no out/analysis.json yet: run --step extract and --step analyze first")
    return json.loads(config.ANALYSIS_FILE.read_text(encoding="utf-8"))


def body_sections(analysis):
    """[(file name, outline entry)] with the same names and numbers as writer.run."""
    skip = ("abstract", "reference") + (() if config.RESULTS_FILE.exists() else ("results", "experimental results"))
    secs = [s for s in analysis.get("outline", []) if not s["title"].lower().lstrip("0123456789. ").startswith(skip)]
    return [(f"{i:02d}_{writer._slug(s['title'])}.md", s) for i, s in enumerate(secs, 1)]


def to_write(analysis):
    """{title: (file name, outline entry)} of the parts that a model writes; the abstract is the first one."""
    out = {"Abstract": ("00_abstract.md", {"title": "Abstract", "level": 2, "target_words": 185})}
    out.update({s["title"]: (name, s) for name, s in body_sections(analysis) if not _is_code(s["title"])})
    return out


def target(sec):
    """Words wanted: the number in the rules of the section, otherwise the one of the outline."""
    m = re.search(r"(?i)\b(?:about|at most) (\d+) words", writer.section_rules(sec["title"])) if config.PAPER_TYPE == "decision" else None
    return int(m.group(1)) if m else int(sec.get("target_words") or 0)


def _limit(parts):
    """Words that fit for all sections together."""
    return round(1.2 * sum(target(s) for _, s in parts.values()), -1)


def _heading(sec):
    return "#" * int(sec.get("level") or 2) + " " + sec["title"]


def _brief(sec):
    lines = [f'### "{_heading(sec)}"']
    rules = writer.section_rules(sec["title"]) if config.PAPER_TYPE == "decision" else ""
    if rules:
        lines.append(rules.split("\n", 1)[1])
    else:
        lines += [f"- Goal: {sec.get('goal') or 'summarize the paper'}", *(f"- {p}" for p in sec.get("key_points") or [])]
        if target(sec):
            lines.append(f"- About {target(sec)} words.")
    return "\n".join(lines)


def _wanted(analysis, fise):
    """Sources that the outline names or the present text cites: their full sheets are sent."""
    keys = {k for s in analysis.get("outline", []) for k in s.get("papers") or []}
    for f in config.SECTIONS_DIR.glob("*.md"):
        keys |= {k for m in CITE_RE.finditer(f.read_text(encoding="utf-8")) for k in cite_parts(m.group(1))}
    return (keys & {f["cite_key"] for f in fise}) or {f["cite_key"] for f in fise}


def _results():
    try:
        return json.loads(config.RESULTS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def prepare(topic, venue="", improve=False, full=False):
    """Write the file for the chat and return its path. No model is asked."""
    analysis, fise = _analysis(), load_all()
    code = list(writer._run_decision(fise)) if config.PAPER_TYPE == "decision" else []
    res, parts = _results(), to_write(analysis)
    title = analysis.get("paper_title", topic)
    if res and config.PAPER_TYPE == "decision" and res.get("strategies"):
        facts = decision.writer_facts(res)
    else:
        facts = json.dumps(res, ensure_ascii=False) if res else "NONE: no experiment was run. State no result of our own."
    context = "" if code else "Analysis (names and definitions):\n" + json.dumps({k: analysis[k] for k in writer.CONTEXT_KEYS if k in analysis}, ensure_ascii=False)
    plan, status = fixloop._read(config.PLAN_FILE).strip(), fixloop._read(config.STATUS_FILE).strip()
    facts = "\n\n".join(x for x in (facts, f"Plan of the author:\n{plan}" if plan else "", f"Project status:\n{status}" if status else "", context) if x)
    wanted = {f["cite_key"] for f in fise} if full else _wanted(analysis, fise)
    keys = [f["cite_key"] for f in fise]
    sheets = [json.dumps(f if f["cite_key"] in wanted else {k: f.get(k) for k in ("cite_key", "title", "year", "abstract_summary")}, ensure_ascii=False) for f in fise]
    present = ""
    if improve:
        old = [(config.SECTIONS_DIR / name) for name, _ in parts.values()]
        text = "\n\n".join(method.split_tables(f.read_text(encoding="utf-8"))[0].strip() for f in old if f.exists())
        if not text:
            raise RuntimeError("--improve needs a present text in out/sections; leave the flag out to write a new one")
        present = "# PRESENT TEXT\nImprove this text: clearer sentences, a better order, no repetition. Keep its numbers, citations and meaning, and do not make it longer.\n\n" + text
    pack = prompts.load(
        "chat_pack", title=title, topic=topic, venue=venue or "not stated",
        example_key=keys[0], example_two="[" + "; ".join(k.strip("[]") for k in keys[:2]) + "]",
        rules=prompts.load(f"writer_type_{config.PAPER_TYPE}").replace("You write one of the other sections at a time.", "You write all the other sections, in one answer.") + "\n\n" + GLOBAL_RULES,
        sections="\n\n".join(_brief(s) for _, s in parts.values()) + f"\n\nAll sections together: at most {_limit(parts):.0f} words.",
        keys="\n".join(f"- {f['cite_key']} {f.get('title')}" for f in fise), facts=facts,
        code_sections=strip_code("\n\n".join(code)).strip() or "NONE", sheets="\n".join(sheets),
        passages=evidence.as_text() or "NONE", present_text=present, headings=", ".join(f'"{_heading(s)}"' for _, s in parts.values()))
    path, answer, _ = _paths()
    path.write_text(pack, encoding="utf-8")
    print(f"[chat] {path}: {len(pack) // 1000} KB, about {len(pack) // 4000},000 tokens; {len(wanted)} of {len(fise)} sources with the full sheet")
    print("[chat] 1. open a NEW chat (Claude, Grok, Gemini, ChatGPT), upload the file and write: Follow the instructions in this file.")
    print(f"[chat] 2. save the whole answer as {answer}")
    print("[chat] 3. run the same command with --step import")
    return path


def _norm_title(t):
    return re.sub(r"[^a-z]+", " ", re.sub(r"^\s*(?:\d+(?:\.\d+)*|[ivxIVX]+)[.):]\s*", "", t).lower()).strip()


def parse(text, titles):
    """{title: text} from a chat answer. Accepts '## 1. Introduction', '# Introduction', '**Introduction**' and an answer inside a ``` block."""
    text = text.replace("\r\n", "\n").replace("\ufeff", "")
    known = {_norm_title(t): t for t in titles}
    out, cur, seen = {}, None, set()
    for line in text.split("\n"):
        if re.match(r"^\s*```(?:markdown|md)?\s*$", line):
            continue
        s = line.strip()
        m = re.match(r"^#{1,4}\s+(.+?)\s*#*$", s) or re.match(r"^\*\*([^*]+)\*\*:?$", s)
        name = known.get(_norm_title(m.group(1).strip("*: "))) if m else None
        if name:
            if name in seen:
                raise RuntimeError(f"the answer has the section '{name}' twice: keep only the last version in the file")
            cur = name
            seen.add(name)
            out[cur] = []
        elif re.match(r"^#{1,2}\s+\S", s):
            cur = None                                   # a section that was not asked for (References, Evaluation)
        elif cur:
            out[cur].append(line)
    return {t: "\n".join(b).strip() for t, b in out.items() if "\n".join(b).strip()}


def _clean(title, sec, text, intro, titles):
    low = title.lower()
    text = method.replace_tables(text, "").strip()                      # tables are written by the code
    text = method.noun_fix(text, config.DOC_NOUN)
    if config.PAPER_TYPE == "decision":
        text = method.clean_model_text(text, low)
        if low == "abstract":
            text = method.strip_abstract_citations(text)
        if low == "introduction":
            text = method.add_roadmap(text, titles)
        if low.startswith("background") and intro:
            text = method.drop_repeats(intro, text)
    return method.with_heading(text, _heading(sec))


def _tables(title, path, fise, res):
    """The code-written tables at the end of the Comparative Analysis."""
    if config.PAPER_TYPE != "decision" or not title.lower().startswith("comparative"):
        return ""
    if (res.get("source") or {}).get("own"):
        return decision.measured_tables(res, config.DOC_NOUN, 1)
    perf = method.find_perf_table(fise, config.PAPERS_DIR)
    return method.comparison_tables(*perf[:3], first_table=1) if perf else ""


def _problems(parts, fise):
    """(problems that stop the import, hints) for the text that is now in out/sections."""
    res = lint.lint(config.DRAFT_FILE.read_text(encoding="utf-8"), fise, config.PAPER_TYPE, fixloop._read(config.PLAN_FILE), fixloop._read(config.RESULTS_FILE),
                    passages=evidence.load(), lookup=evidence.lookup_for(fise))
    mine = {config.SECTIONS_DIR / name: title for title, (name, _) in parts.items()}
    code = [f for f in sorted(config.SECTIONS_DIR.glob("*.md")) if f not in mine]
    stop, hints = [], []
    for cat, items in res.items():
        if cat not in lint.BLOCKING and cat not in (lint.TERMS, lint.REPEATS, lint.UNTRACED_INTS):
            continue
        for item in items:
            f = fixloop.locate(item, [p for p in mine if p.exists()])
            if not f and fixloop.locate(item, code):
                continue                                 # in a section that the code wrote: the chat cannot correct it
            (stop if cat in lint.BLOCKING else hints).append(f"{mine[f] + ': ' if f else ''}{cat}: {item}")
    total = 0
    for f, title in mine.items():
        want = target(parts[title][1])
        n = len(method.split_tables(f.read_text(encoding="utf-8"))[0].split()) if f.exists() else 0
        total += n
        if title == "Abstract" and n > 215:
            stop.append(f"Abstract: {n} words, at most {want} are allowed")
        elif want and n > 1.3 * want + 20:
            hints.append(f"{title}: {n} words, about {want} are wanted")
        elif want and n and n < 0.5 * want:
            hints.append(f"{title}: only {n} words, about {want} are wanted")
    if _limit(parts) and total > 1.1 * _limit(parts):            # one long section is fine when the others are short: only the sum decides about the pages
        stop.append(f"all sections together: {total} words, at most {_limit(parts):.0f} fit on the pages; shorten the longest sections")
    return stop, hints


def _put(texts, analysis, parts, fise):
    """Write the answer and the code-written sections into out/sections and build the draft again."""
    if not config.DRAFT_FILE.exists():
        config.DRAFT_FILE.write_text(f"# {analysis.get('paper_title', 'Untitled')}\n", encoding="utf-8")
    body = body_sections(analysis)
    writer._drop_stale_sections([s for _, s in body])
    if config.PAPER_TYPE == "decision":
        for name, s in body:
            if _is_code(s["title"]) and not (config.SECTIONS_DIR / name).exists():
                (config.SECTIONS_DIR / name).write_text(_heading(s) + "\n", encoding="utf-8")     # filled by refresh_computed
        writer._run_decision(fise)
    res, intro, all_titles = _results(), "", [s["title"] for _, s in body]
    kept = []
    for title, (name, sec) in parts.items():
        f = config.SECTIONS_DIR / name
        if f.exists() and method.is_kept(f):
            kept.append(title)
            continue
        text = _clean(title, sec, texts[title], intro, all_titles)
        if title.lower() == "introduction":
            intro = text
        table = _tables(title, f, fise, res)
        f.write_text(text.rstrip() + ("\n\n" + table.strip() if table else "") + "\n", encoding="utf-8")
    if config.PAPER_TYPE == "decision":
        writer.refresh_computed(fise)
    fixloop.rebuild(fise)
    if kept:
        print(f"[chat] kept as they were (--keep): {', '.join(kept)}")


def _snapshot():
    files = [f for f in config.SECTIONS_DIR.iterdir() if f.is_file()]
    files += [f for f in (config.DRAFT_FILE, config.RESULTS_FILE, config.EVIDENCE_FILE) if f.exists()]
    return {f: f.read_bytes() for f in files}


def _put_back(saved):
    for f in list(config.SECTIONS_DIR.iterdir()) + [config.DRAFT_FILE]:
        if f.is_file() and f not in saved:
            f.unlink()
    for f, data in saved.items():
        f.write_bytes(data)


def import_answer(path="", force=False):
    """Check an answer and put it into the paper. Returns the list of blocking problems ([] = the answer is in the paper)."""
    _, answer, back = _paths()
    src = config.Path(path) if path else answer
    if not src.exists():
        raise RuntimeError(f"no answer found: save the text of the chat as {src}")
    raw = src.read_bytes()
    try:
        text = raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", errors="replace")              # an old Windows editor
    analysis, fise = _analysis(), load_all()
    parts = to_write(analysis)
    texts = parse(text, list(parts))
    headings = ", ".join(f'"{_heading(s)}"' for _, s in parts.values())
    missing = [t for t in parts if t not in texts and not method.is_kept(config.SECTIONS_DIR / parts[t][0])]
    if missing:                                          # never fill half a paper
        stop, hints = [f"section missing or empty: {t}" for t in missing], []
        used = False
    else:
        saved = _snapshot()
        backup = cache.backup()
        try:
            _put(texts, analysis, parts, fise)
            stop, hints = _problems(parts, fise)
        except BaseException:
            _put_back(saved)
            raise
        used = not stop or force
        if not used:
            _put_back(saved)
        elif backup:
            print(f"[chat] the text before this one is saved in {backup}")
    for p in stop:
        print(f"  [stop] {p}")
    for p in hints:
        print(f"  [look] {p}")
    if stop:
        back.write_text(prompts.load("chat_fix", headings=headings, problems="\n".join(f"- {p}" for p in stop + hints)), encoding="utf-8")
    if used:
        print("[chat] the answer is in the paper: out/paper_draft.md" + (" (with problems, because of --force)" if stop else ""))
        return []
    print(f"[chat] {len(stop)} problem(s): the answer was NOT used and the present text is unchanged. Paste {back} into the same chat, "
          f"save the new answer as {answer} and run --step import again.")
    return stop


def ask(topic, venue="", improve=False, full=False, model=""):
    """prepare + API call + import; the problems go back to the model."""
    path, answer, back = _paths()
    prepare(topic, venue, improve, full)
    pack = path.read_text(encoding="utf-8")
    spec, prompt, stop = model or config.MODEL_SMART, pack, []
    if model and not llm.has_key(model):
        raise RuntimeError(f"--model {model}: no key for this provider in .env")
    for n in range(ROUNDS + 1):
        print(f"[chat] request {n + 1} to {spec}" + ("" if model else " (or a fallback model)"))
        text = llm.call(spec, prompt, SYSTEM, max_tokens=MAX_OUT, temperature=0.4, only=bool(model))
        answer.write_text(text, encoding="utf-8")
        stop = import_answer()
        if not stop:
            return []
        prompt = f"{pack}\n\n# YOUR EARLIER ANSWER\n{text}\n\n# CORRECTIONS\n{back.read_text(encoding='utf-8')}"
    raise RuntimeError(f"{len(stop)} problem(s) left after {ROUNDS} corrections; the present text is unchanged. See {back}")
