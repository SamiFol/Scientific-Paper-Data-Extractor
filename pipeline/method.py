"""Review Method section written by code, not by the model: it describes what THIS project actually did
(a fixed set of sources, structured extraction, retrieval, automatic checks). A model would copy the method of a
cited review (database search, PRISMA counts) as if it were ours."""
import json
import re


def is_method_title(title):
    return re.sub(r"^[\d.\s]+", "", title).strip().lower() in ("review method", "review methodology", "methodology")


CODE_TITLES = {"thesis": ("review method", "review methodology", "methodology"),
               "decision": ("review method", "review methodology", "methodology", "decision model", "evaluation")}


def is_code_file(path, paper_type):
    """True for a section file written by the code (Review Method; Decision Model and Evaluation): no model may rewrite it."""
    try:
        first = next((l for l in path.read_text(encoding="utf-8").splitlines() if l.strip()), "")
    except OSError:
        return False
    title = re.sub(r"^[#\s\d.]+", "", first).strip().lower()
    return first.lstrip().startswith("#") and title in CODE_TITLES.get(paper_type, ())


def is_kept(path):
    """True for a section named by --keep ('all' or parts of the names, e.g. 'introduction,discussion'): no step rewrites or deletes it. The abstract is
    '00_abstract'."""
    from pipeline import config
    want = [w.strip().lower() for w in config.KEEP_SECTIONS.split(",") if w.strip()]
    return bool(want) and not is_code_file(path, config.PAPER_TYPE) and ("all" in want or any(w in path.stem.lower().replace("-", " ") or w in path.stem.lower() for w in want))


def section_title(text):
    """'## 3. Discussion and Limitations' -> 'Discussion and Limitations'."""
    m = re.search(r"(?m)^#{1,3}\s+(?:[\d.]+\s+)?(.+)$", text)
    return m.group(1).strip() if m else ""


def split_tables(text):
    """(prose, code-written block): the Comparative Analysis ends with '### Measured/Reported performance ...', which no model may touch."""
    m = re.search(r"(?m)^### (?:Measured|Reported) performance of the algorithms", text)
    return (text[:m.start()].rstrip() + "\n", text[m.start():]) if m else (text, "")


def _cell(v):
    return " ".join(str(v or "").replace("|", "/").split())


def noun_fix(text, noun):
    """The model writes 'this thesis'; for a conference say 'this paper' (DOC_NOUN=paper)."""
    if noun == "thesis":
        return text
    return re.sub(r"\b(T|t)his thesis\b", lambda m: f"{m.group(1)}his {noun}", re.sub(r"\b(T|t)he thesis\b", lambda m: f"{m.group(1)}he {noun}", text))


def review_method(fise, plan="", noun="thesis", table=True, cited=None):
    extra = sum(f.get("kind") == "standard" for f in fise)
    fise = [f for f in fise if f.get("kind") != "standard"]          # protocol standards were not processed as sources of the review
    n = len(fise)
    sel = next((ln.split(":", 1)[1].strip() for ln in plan.splitlines() if ln.lower().startswith("selection:")), "")
    rows = ["| Source | Title | Year | Venue |", "|---|---|---|---|"]
    for f in sorted(fise, key=lambda f: (f.get("year") or 0, f["cite_key"])):
        venue = _cell(f.get("venue"))
        rows.append(f"| {f['cite_key']} | {_cell(f.get('title'))} | {f.get('year') or 'n.d.'} | "
                    f"{'not stated' if venue in ('', 'N/A') else venue} |")
    return "\n".join([
        "## Review Method", "",
        f"This {noun} is a structured critical review of a fixed set of {n} sources. It is not a systematic literature "
        "review: no database search, screening or snowballing was carried out for this " + noun + ", and no claim is made "
        "that the set covers the field. " + (f"Selection: {sel}. " if sel else
        "The sources were chosen by the authors; the selection criteria were not recorded. ") +
        ("Table 1 lists the sources." if table else
         (f"Of these {len(fise)} sources, {cited} are cited in this {noun} and listed in the references; the others were processed but are not cited."
          if cited is not None and cited != len(fise) else "The sources are listed in the references."))
        + (f" In addition, {extra} protocol standards are cited for the limits of the case study." if extra else ""), "",
        *([f"Table 1: Sources reviewed in this {noun} (all entries come from the source files themselves).", "", *rows, ""]
          if table else []),
        *(["Each source was processed in the same way: a language model wrote a structured sheet from the extracted PDF text, passages were retrieved by semantic search while a section was written, "
           "every number in a citing sentence or table row was checked by a deterministic match against the extracted text (not the printed page), and the claims were reviewed by a language model. "
           "These checks reduce errors but do not guarantee correctness. Omissions are likely, extraction can misread a passage, values of different sources are compared only when unit, operation and setting agree, "
           "and no second reader replicated the review. Page numbers refer to the page index of the PDF file."] if not table else [
        "Each source was processed in the same way. A language model wrote a structured sheet (problem, method, results, limitations) from the extracted PDF text; "
        "while a section was written, relevant passages were retrieved from the PDF text by semantic search. Every number in a sentence that cites a source, and every number in a table row, "
        "was checked by a deterministic match against the extracted text (not the printed page), and the claims were reviewed by a language model. "
        "These checks reduce errors but do not guarantee that an extraction or a transcription is correct. Page numbers in citations refer to the page index of the PDF file.", "",
        "The set of sources is small and was not obtained by a systematic search, so omissions are likely; extraction and retrieval are automatic and can miss or misread a passage; "
        "values from different sources are compared only when the source states the same unit, operation and setting; and no second reader replicated the review. "
        "Where a source reports its own review method or counts, they are cited as that source's findings."]),
    ]) + "\n"


# ---- comparison tables built by code from a source's own table (no model, no re-typing of numbers) ----
ROW_RE = re.compile(r"\b(ML-KEM-\d+|HQC-\d+|ML-DSA-\d+|FALCON-\d+|SLH-DSA-\d+[sf])(?:\s*\[\d+\])?\s+L(\d)\s+"
                    r"([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d,]+)\s+([\d,]+)")
KEMS = ("ML-KEM", "HQC")


def parse_perf_rows(page_text):
    """Rows 'NAME[ref] L1 keygen op2 op3 pk size' of a performance table -> list of tuples (text is whitespace-normalized)."""
    return [m.groups() for m in ROW_RE.finditer(" ".join(page_text.split()))]


REF_RE = re.compile(r"\b(ML-KEM-\d+|HQC-\d+|ML-DSA-\d+|FALCON-\d+|SLH-DSA-\d+[sf])\s*(\[\d+\])\s+L\d\s+[\d.]+")


def row_refs(page_text):
    """{'[28]': ['ML-KEM-512', ...]}: the reference a survey attaches to each row. Several references in one table mean that its rows were
    collected from different papers, so the times need not come from one machine."""
    out = {}
    for m in REF_RE.finditer(" ".join(str(page_text).split())):
        out.setdefault(m.group(2), []).append(m.group(1))
    return out


_PERF_MEMO = {}
LIKELY = re.compile(r"survey|compar|perform|benchmark|overview|review", re.I)


def _sig(pdf):
    st = pdf.stat()
    return {"pdf": pdf.name, "size": st.st_size, "mtime_ns": st.st_mtime_ns}


def find_perf_table(fise, papers_dir, cache_file=None):
    """Search the sheets' PDFs for a page with >= 6 such rows -> (cite_key, pdf_page_number, rows, page_text) or None.
    Scanning every page of every PDF takes a minute, so the hit is remembered in memory and in out/perf_table.json
    (valid while the PDF's name, size and mtime are unchanged), and the PDFs whose title looks like a survey or a
    performance comparison are scanned first."""
    from pathlib import Path
    import json
    from pipeline import config
    papers_dir = Path(papers_dir)
    cache_file = Path(cache_file) if cache_file else Path(config.OUT_DIR) / "perf_table.json"
    memo_key = (str(papers_dir.resolve()), len(fise))
    if memo_key in _PERF_MEMO:
        return _PERF_MEMO[memo_key]
    try:
        c = json.loads(cache_file.read_text(encoding="utf-8"))
        pdf = papers_dir / c["sig"]["pdf"]
        if pdf.is_file() and _sig(pdf) == c["sig"] and any(f.get("cite_key") == c["cite_key"] for f in fise):
            hit = (c["cite_key"], c["page"], [tuple(r) for r in c["rows"]], c["text"])
            _PERF_MEMO[memo_key] = hit
            return hit
    except (OSError, ValueError, KeyError, TypeError):
        pass
    try:
        from pypdf import PdfReader
    except ImportError:
        return None
    order = sorted(fise, key=lambda f: not LIKELY.search(f"{f.get('title') or ''} {f.get('source_file') or ''}"))
    for f in order:
        pdf = papers_dir / str(f.get("source_file") or "")
        if not pdf.is_file():
            continue
        try:
            pages = PdfReader(str(pdf)).pages
        except Exception:
            continue
        for n, pg in enumerate(pages, 1):
            try:
                text = pg.extract_text() or ""
                rows = parse_perf_rows(text)
            except Exception:
                continue
            if len(rows) >= 6:
                hit = (f["cite_key"], n, rows, text)
                _PERF_MEMO[memo_key] = hit
                try:
                    cache_file.parent.mkdir(parents=True, exist_ok=True)
                    cache_file.write_text(json.dumps({"cite_key": f["cite_key"], "page": n, "rows": rows, "text": text,
                                                      "sig": _sig(pdf)}, ensure_ascii=False), encoding="utf-8")
                except OSError:
                    pass
                return hit
    return None


def two_tables(rows, first_table, kem_title, sig_title):
    """The KEM table and the signature table as Markdown."""
    kem = [r for r in rows if r[0].startswith(KEMS)]
    sig = [r for r in rows if not r[0].startswith(KEMS)]
    out = []
    for n, (title, ops, last, data) in enumerate(((kem_title, ("Encapsulation (ms)", "Decapsulation (ms)"), "Ciphertext (bytes)", kem),
                                                  (sig_title, ("Signing (ms)", "Verification (ms)"), "Signature (bytes)", sig)), first_table):
        if not data:
            continue
        out += [f"Table {n}: {title}", "", f"| Algorithm | NIST level | Key generation (ms) | {ops[0]} | {ops[1]} | Public key (bytes) | {last} |",
                "|---|---|---|---|---|---|---|"]
        out += [f"| {a} | L{lv} | {k} | {o1} | {o2} | {pk} | {sz} |" for a, lv, k, o1, o2, pk, sz in data]
        out.append("")
    return "\n".join(out)


def comparison_tables(key, page, rows, first_table=2):
    src = f"{key[:-1]}, p. {page}]" if key.endswith("]") else key
    out = ["### Reported performance of the algorithms", "",
           f"The two tables below reproduce, without change, the figures in the performance table of {key} (PDF page {page}). "
           "They are that source's reported values, not measurements of the authors. Key-encapsulation mechanisms are "
           "compared only with each other, and signature schemes only with each other, because their operations and "
           "output sizes differ. Criteria: NIST security level (L1, L3, L5), time in milliseconds for key generation and "
           "for the two further operations of each primitive type, public-key size and ciphertext or signature size in "
           "bytes. The source's table does not state the hardware or implementation in the rows reproduced here, so "
           "times are comparable within a table only as that source's own figures.", "",
           two_tables(rows, first_table, f"Reported performance of key-encapsulation mechanisms {src}", f"Reported performance of signature schemes {src}")]
    return "\n".join(out)


def replace_tables(text, block):
    """Drop the model's own markdown tables (with their 'Table N:' caption and 'Note' line) from a section and append `block`."""
    lines, keep, skip_note = text.splitlines(), [], False
    for i, ln in enumerate(lines):
        if ln.lstrip().startswith("|"):
            skip_note = True
            continue
        if re.match(r"^\s*(\*\*)?Table \d+[:.]", ln) and i + 1 < len(lines) + 1:
            nxt = next((l for l in lines[i + 1:] if l.strip()), "")
            if nxt.lstrip().startswith("|"):
                continue
        if skip_note and re.match(r"^\s*\*?(Note|Source)\b", ln.strip(), re.I):
            skip_note = False
            continue
        if ln.strip():
            skip_note = False
        keep.append(ln)
    body = re.sub(r"\n{3,}", "\n\n", "\n".join(keep)).rstrip()
    return body + "\n\n" + block.rstrip() + "\n"


ROADMAP_RE = re.compile(r"(?i)\b(remainder of (this|the) (paper|article)|(paper|article) is (structured|organi[sz]ed)|rest of (this|the) paper)")


ROADMAP_SENT_RE = re.compile(r"\b[Tt]he [A-Z][\w ]{2,40}? (?:section )?(?:defines|presents|addresses|summari[sz]es|describes|reviews|discusses|outlines|concludes|reports)\b")


def add_roadmap(text, titles):
    """Decision paper: the Introduction ends with a roadmap built from the real section list. Any roadmap the model wrote
    (which tends to omit sections) is removed first; no section numbers are used (the lint forbids them in prose)."""
    paras = [q for q in text.rstrip().split("\n\n") if not ROADMAP_RE.search(q) and len(ROADMAP_SENT_RE.findall(q)) < 2]
    names = [t for t in titles if t.lower() not in ("introduction", "abstract")]
    if not names:
        return "\n\n".join(paras)
    body = ", ".join(names[:-1]) + (", and " if len(names) > 1 else "") + names[-1]
    paras.append(f"The remainder of this paper contains the following sections: {body}.")
    return "\n\n".join(paras)


PLAN_RE = re.compile(r"\b([Ww])e (?:plan|intend|will) to (evaluate|test|measure|investigate|compare)\b")
HYPO_RE = re.compile(r"(?i)\bwe hypothesi[sz]e\b|\(H\d\)|\bhypothes[ie]s H\d")
MEM_RE = re.compile(r"(?i)\bmemory (budget|constraint|usage|footprint|requirement)s?\b")
MEM_OK = re.compile(r"(?i)\b(not|future|exclud|without|beyond|ignor|neither|nor|extension|could|would|if)\b")
MEM_MODEL = re.compile(r"(?i)\b(we|our|the model|pqc-select|this paper|the rule|the selection|the selector|the framework)\b")


NOVELTY_RE = re.compile(r"(?i)\b(rather than (offering|providing|presenting) (a |an )?(novel|new)\b|not (a|an) (novel|new) (research )?(finding|result|contribution)|"
                        r"does not (offer|claim|provide) (a |any )?(novel|new)|lacks? (scientific )?novelty)")
OWN_CITE_RE = re.compile(r"(?:\s*\[own:[^\]]+\])+")      # keys of the measurements made for the paper are not sources: no reference exists for them
UNCITED_RE = re.compile(r"(?i)\b(often|commonly|widely|generally|typically|usually|frequently) (assumed|believed|thought|claimed|expected)\b")
GAP_FIX = (re.compile(r"\b(?:yet )?there is (?:an |a )?(?:absence|lack) of (an? )?(?=(?:transparent|systematic|formal|constraint|decision))"), lambda m: ("yet " if m.group(0).startswith("yet") else "") + "we did not find " + (m.group(1) or ""))
WORDS_FIX = [GAP_FIX, (re.compile(r"\bsignificantly (alters?|impacts?|affects?|changes?)\b"), lambda m: {"alter": "changes", "alters": "changes", "impact": "affects", "impacts": "affects",
                                                                                            "affect": "affects", "affects": "affects", "change": "changes", "changes": "changes"}[m.group(1)]),
             (re.compile(r"\b(?:[Hh]ighly|[Cc]onsistently|[Ss]ignificantly) ([a-z])"), lambda m: m.group(0)[0].isupper() and m.group(1).upper() or m.group(1))]


HEAD12_RE = re.compile(r"^\s{0,3}#{1,2}\s+\S")


def cut_foreign_sections(text):
    """A model sometimes writes the whole paper inside one section (an Introduction followed by '## Background', '## Discussion', '## Conclusion').
    The code writes the headings of the paper, so a level-1 or level-2 heading inside a section's text, and everything after it, is removed
    (a heading before any text is the section's own and stays: without '## Abstract' and '## Introduction' the LaTeX export would lose both).
    Level-3 headings are kept."""
    out, started, own = [], False, False
    for line in text.split("\n"):
        if HEAD12_RE.match(line):
            if started:
                break
            if not own:
                out.append(line)
            own = True
            continue
        if line.strip():
            started = True
        out.append(line)
    return "\n".join(out)


FOREIGN3_RE = re.compile(r"(?im)^\s{0,3}#{3,6}\s+(?:[\d.]+\s+)?(abstract|introduction|background|related work|discussion|limitations?|conclusions?|evaluation|results)\b.*$")


def with_heading(text, head):
    """The section starts with exactly the heading `head`: a heading the model wrote (or left out) before the text is replaced."""
    lines = text.lstrip().split("\n")
    while lines and (HEAD12_RE.match(lines[0]) or not lines[0].strip()):
        lines.pop(0)
    return head + "\n\n" + "\n".join(lines).strip() + "\n"


def first_heading(text):
    first = next((x.strip() for x in text.split("\n") if x.strip()), "")
    return first if HEAD12_RE.match(first) else ""


NUM_WORDS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")


def fix_table_count(text, results):
    """The mean agreement share is computed over the further tables that contain ALL algorithms (3 of the 5), but the models write 'across five
    further tables'. In a sentence that states the share, the number of tables is corrected from results.json."""
    emp = (results or {}).get("empirical") or {}
    n, left = emp.get("further_tables"), emp.get("tables_left_out")
    if not n or not left or n + left > 10:
        return text
    total = n + left
    rx = re.compile(rf"\b({NUM_WORDS[total]}|{total}) (?:further|additional|other) (?:performance )?tables\b(?! that contain)", re.I)
    out = []
    for sent in re.split(r"(?<=[.!?;])(\s+)", text):
        if str(emp.get("mean")) in sent or re.search(r"(?i)agreement share|unanimous", sent):
            sent = rx.sub(lambda m: (NUM_WORDS[n].capitalize() if m.group(1)[0].isupper() else NUM_WORDS[n]) + " further tables that contain all algorithms", sent)
        out.append(sent)
    return "".join(out)


def _results():
    from pipeline import config
    try:
        return json.loads(config.RESULTS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def fix_grover(sent):
    """Grover's algorithm gives a quadratic search speed-up; it does not break RSA or ECC, so it is no source for that sentence."""
    if re.search(r"\bRSA\b|\bECC\b|public-key", sent) and not re.search(r"(?i)grover'|grover’|grover s|symmetric|AES|search", re.sub(r"\[[^\]]*\]", "", sent)):
        sent = re.sub(r"(\[[^\[\]]*?);\s*Grover, 1996(?=[;\]])", r"\1", sent)
        sent = re.sub(r"\[Grover, 1996;\s*", "[", sent)
    return sent


def clean_model_text(text, where=""):
    """Decision paper: deterministic repair of the three things the models keep writing although the prompts forbid them.
    'We plan to evaluate X' becomes 'Future work could evaluate X'; a sentence that states a hypothesis is dropped (the paper
    has none); in the abstract and the introduction a sentence that presents memory as something the model uses is dropped."""
    drop_mem = where.lower().startswith(("abstract", "00_abstract", "01_introduction", "introduction"))
    text = cut_foreign_sections(text)
    if re.search(r"(?i)abstract|introduction|conclusion", where):          # these have no subsections: a '### Discussion' in them is misplaced
        m = FOREIGN3_RE.search(text)
        text = text[:m.start()].rstrip() + "\n" if m else text
    text = fix_table_count(text, _results())
    text = section_rules(text, where)
    text = re.sub(r"\s*[;,]\s*own:[^;,\]]+", "", text)                      # own:x inside a list of citations
    text = re.sub(r"(?<=\[)own:[^;,\]]+\s*[;,]\s*", "", text)
    text = OWN_CITE_RE.sub(" (measurements made for this paper)", text)
    out = []
    for line in text.split("\n"):
        if not line.strip() or line.lstrip().startswith(("|", "#", "```")):
            out.append(line)
            continue
        keep = []
        for sent in re.split(r"(?<=[.!?])\s+(?=[A-Z])", line):
            if HYPO_RE.search(sent) or NOVELTY_RE.search(sent) or (UNCITED_RE.search(sent) and "[" not in sent) or (drop_mem and MEM_RE.search(sent) and MEM_MODEL.search(sent) and not MEM_OK.search(sent)):
                continue
            sent = fix_grover(sent)
            for rx, fn in WORDS_FIX:
                sent = rx.sub(fn, sent)
            keep.append(PLAN_RE.sub(lambda m: ("Future work could " if m.group(1) == "W" else "future work could ") + m.group(2), sent))
        if keep:
            out.append(" ".join(keep))
    return "\n".join(out)


FUTURE_RE = re.compile(r"(?i)\bfuture (work|research|studies)\b")
MODEL_SENT_RE = re.compile(r"(?i)\b(decision model|scenario[- ]grid|our model|the model (?:computes|selects)|main table|\d+ of \d+ (?:signature )?cells)\b")
CAUSE_RE = re.compile(r"(?i)\b((?:disagreements?|differences?|discrepanc\w+|variations?)\b[^.;\[]{0,60}?)\b(?:(?:often|frequently|typically|usually|largely|mainly|primarily|mostly) )?(?:stems? from|(?:is|are) (?:likely |probably )?(?:due to|caused by)|results? from)\b")


def section_rules(text, where=""):
    """Decision paper, one rule per place: the Conclusion states no future work (the Discussion does), the Comparative Analysis does not talk about the
    model that is introduced after it, and a cause that no source is cited for is written as a possibility."""
    w = where.lower()
    out = []
    for line in text.split("\n"):
        if not line.strip() or line.lstrip().startswith(("|", "#", "```", "Table ")):
            out.append(line)
            continue
        keep = []
        for sent in re.split(r"(?<=[.!?])\s+(?=[A-Z])", line):
            if ("conclusion" in w and FUTURE_RE.search(sent)) or ("comparative" in w and MODEL_SENT_RE.search(sent)):
                continue
            keep.append(sent if "[" in sent else CAUSE_RE.sub(lambda m: m.group(1) + "may reflect", sent))
        if keep:
            out.append(" ".join(keep))
    return "\n".join(out)


def strip_abstract_citations(text):
    """An IEEE abstract has no references: '[A, 2020; B, 2021]' is removed, 'the device of [A, 2020]' becomes 'that device'."""
    from pipeline.common import CITE_RE
    text = re.sub(r"\bthe (\w+) of " + CITE_RE.pattern, r"that \1", text)
    return re.sub(r"\s+([.,;:])", r"\1", re.sub(r"\s*" + CITE_RE.pattern, "", text))


def _words(sent):
    return {w for w in re.findall(r"[a-z]{4,}", sent.lower())}


def drop_repeats(earlier, text, threshold=0.6):
    """Remove from `text` every sentence that repeats a sentence of `earlier` (word overlap above the threshold). The Background section of
    the models often restates the first paragraph of the Introduction; the repeated sentence adds nothing and costs space."""
    seen = [_words(x) for x in re.split(r"(?<=[.!?])\s+(?=[A-Z])", earlier) if len(_words(x)) >= 8]
    out = []
    for line in text.split("\n"):
        if not line.strip() or line.lstrip().startswith(("|", "#", "```")):
            out.append(line)
            continue
        keep = []
        for sent in re.split(r"(?<=[.!?])\s+(?=[A-Z])", line):
            w = _words(sent)
            if len(w) >= 8 and any(len(w & x) / min(len(w), len(x)) >= threshold for x in seen):
                continue
            keep.append(sent)
        if keep:
            out.append(" ".join(keep))
    return "\n".join(out)
