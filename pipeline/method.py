"""Review Method section written by code, not by the model: it describes what THIS project actually did
(a fixed set of sources, structured extraction, retrieval, automatic checks). A model would copy the method of a
cited review (database search, PRISMA counts) as if it were ours."""
import re


def is_method_title(title):
    return re.sub(r"^[\d.\s]+", "", title).strip().lower() in ("review method", "review methodology", "methodology")


def _cell(v):
    return " ".join(str(v or "").replace("|", "/").split())


def noun_fix(text, noun):
    """The model writes 'this thesis'; for a conference say 'this paper' (DOC_NOUN=paper)."""
    if noun == "thesis":
        return text
    return re.sub(r"\b(T|t)his thesis\b", lambda m: f"{m.group(1)}his {noun}", re.sub(r"\b(T|t)he thesis\b", lambda m: f"{m.group(1)}he {noun}", text))


def review_method(fise, plan="", noun="thesis", table=True):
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
        "The sources were chosen by the author; the selection criteria were not recorded. ") +
        ("Table 1 lists the sources." if table else "The sources are listed in the references."), "",
        *([f"Table 1: Sources reviewed in this {noun} (all entries come from the source files themselves).", "", *rows, ""]
          if table else []),
        "Each source was processed in the same way. Its text was extracted from the PDF into a structured sheet "
        "(problem, method, reported results, limitations, definitions). While a section was written, passages "
        "relevant to it were retrieved from the PDF text by semantic search and given to the writing step together "
        "with the sheets. Every number in a sentence that cites a source, and every number in a table row, was then "
        "checked automatically against the cited source (sheet or PDF passage), and every claim was reviewed against "
        "the sheets. Page numbers in citations refer to the page index of the PDF file, which can differ from the "
        "printed page number.", "",
        "The method has limits. The set of sources is small and was not obtained by a systematic search, so "
        "omissions are likely; the extraction and the retrieval are automatic and can miss or misread a passage; "
        "values from different sources are compared only when the source states the same unit, operation and setting; "
        "and the review is not replicated by a second reader. Where a source reports its own review method or its own "
        "counts, this " + noun + " cites them as that source's findings, not as its own procedure.",
    ]) + "\n"


# ---- comparison tables built by code from a source's own table (no model, no re-typing of numbers) ----
ROW_RE = re.compile(r"\b(ML-KEM-\d+|HQC-\d+|ML-DSA-\d+|FALCON-\d+|SLH-DSA-\d+[sf])(?:\s*\[\d+\])?\s+L(\d)\s+"
                    r"([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d,]+)\s+([\d,]+)")
KEMS = ("ML-KEM", "HQC")


def parse_perf_rows(page_text):
    """Rows 'NAME[ref] L1 keygen op2 op3 pk size' of a performance table -> list of tuples (text is whitespace-normalized)."""
    return [m.groups() for m in ROW_RE.finditer(" ".join(page_text.split()))]


def find_perf_table(fise, papers_dir):
    """Search the sheets' PDFs for a page with >= 6 such rows -> (cite_key, pdf_page_number, rows, page_text) or None."""
    from pathlib import Path
    try:
        from pypdf import PdfReader
    except ImportError:
        return None
    for f in fise:
        pdf = Path(papers_dir) / str(f.get("source_file") or "")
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
                return f["cite_key"], n, rows, text
    return None


def comparison_tables(key, page, rows, first_table=2):
    kem = [r for r in rows if r[0].startswith(KEMS)]
    sig = [r for r in rows if not r[0].startswith(KEMS)]
    src = f"{key[:-1]}, p. {page}]" if key.endswith("]") else key
    out = ["### Reported performance of the algorithms", "",
           f"The two tables below reproduce, without change, the figures in the performance table of {key} (PDF page {page}). "
           "They are that source's reported values, not measurements of the author. Key-encapsulation mechanisms are "
           "compared only with each other, and signature schemes only with each other, because their operations and "
           "output sizes differ. Criteria: NIST security level (L1, L3, L5), time in milliseconds for key generation and "
           "for the two further operations of each primitive type, public-key size and ciphertext or signature size in "
           "bytes. The source's table does not state the hardware or implementation in the rows reproduced here, so "
           "times are comparable within a table only as that source's own figures.", ""]
    for n, (title, ops, last, data) in enumerate(
            ((f"Reported performance of key-encapsulation mechanisms {src}", ("Encapsulation (ms)", "Decapsulation (ms)"),
              "Ciphertext (bytes)", kem),
             (f"Reported performance of signature schemes {src}", ("Signing (ms)", "Verification (ms)"),
              "Signature (bytes)", sig)), first_table):
        if not data:
            continue
        out += [f"Table {n}: {title}", "", f"| Algorithm | NIST level | Key generation (ms) | {ops[0]} | {ops[1]} | Public key (bytes) | {last} |",
                "|---|---|---|---|---|---|---|"]
        out += [f"| {a} | L{lv} | {k} | {o1} | {o2} | {pk} | {sz} |" for a, lv, k, o1, o2, pk, sz in data]
        out.append("")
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
