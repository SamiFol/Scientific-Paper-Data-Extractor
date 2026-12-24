"""Automatic checks on the draft (no LLM): placeholders, own-results claims, citations, numbers.
Usage: python -m pipeline.lint [draft.md]"""
import json
import re
import sys
from pathlib import Path

from pipeline import config, evidence
from pipeline.agents.extractor import load_all
from pipeline.common import CITE_RE, PLACEHOLDER_RE, cite_parts, strip_code

# Category names; BLOCKING ones stop the export (see gate.py)
PLACEHOLDERS = "Placeholders"
OWN_CLAIMS = "Unsupported own-results claims"
UNKNOWN_CITES = "Unknown citations"
CITED_NUMBERS = "Cited numbers not found in the cited source"
UNTRACED = "Untraced result-like numbers"
UNTRACED_INTS = "Untraced integers (check manually)"
TABLE_MISMATCH = "Table numbers not next to their row label in the cited source"
TABLE_UNVERIFIED = "Table rows not found in the sources (check manually)"
UNCITED = "Sources never cited"
REPEATS = "Repeated openings or sentences"
ABSTRACT_LONG = "Abstract longer than 250 words"
SECTION_REFS = "Section numbers cited in prose"
PROMISES = "Hypotheses or evaluations promised but not carried out"
OVERCLAIMS = "Claims stronger than the computed evidence"
TERMS = "Wording to fix (known errors from the review brief)"
BLOCKING = (PLACEHOLDERS, OWN_CLAIMS, UNKNOWN_CITES, CITED_NUMBERS, UNTRACED, TABLE_MISMATCH, SECTION_REFS, PROMISES, OVERCLAIMS)

PAGE_RE = re.compile(r"\(pp?\.\s*\d+(?:\s*[-–]\s*\d+)?\)")   # page references like (p. 5) are not claims
ID_RE = re.compile(r"\b(?:FIPS|SP|IR|RFC)\s*\d+(?:[-–]\d+)*")
NUM_RE = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?%?")
OUR_CLAIMS = [r"\bour (experiments|results|evaluation|analysis|approach|method|framework) "
              r"(show|shows|demonstrate|demonstrates|validate|validates|confirm|confirms|indicate|indicates"
              r"|achieve|achieves|outperform|outperforms)"]
GENERIC_CLAIMS = [r"\bconsistently (outperform|underperform)", r"\bachieves? parity", r"\bwe (observe|found|find) that",
                  r"\bresults (show|demonstrate|validate|confirm)\b", r"\bempirically (validates|confirms)\b", r"\bwe (empirically )?(validated|confirmed|demonstrated)\b"]
HEDGE = re.compile(r"hypothes|expect|would|plan|aim|propos|if |whether|could|may |might|should|test", re.I)


def numbers_in(text):
    """Yield (token, value, decimals, is_pct, context) for noteworthy numbers (small ints and years skipped)."""
    for m in NUM_RE.finditer(text):
        raw = m.group(0)
        tok = raw.rstrip("%").replace(",", "")
        try:
            v = float(tok)
        except ValueError:
            continue
        dec = len(tok.split(".")[1]) if "." in tok else 0
        pct = raw.endswith("%")
        if not dec and not pct and (v <= 20 or 1900 <= v <= 2035):
            continue
        yield tok, v, dec, pct, text[max(0, m.start() - 45):m.end() + 25].replace("\n", " ")


def values_in(text):
    return [v for _, v, *_ in numbers_in(text)]


def covered(value, dec, allowed):
    """True if `value` matches an allowed number (rounding and percent-vs-fraction tolerated)."""
    r = round(value, dec)
    for a in allowed:
        if abs(value - a) < 1e-9 or round(a, dec) == r:
            return True
        if 0 < abs(a) <= 1 and round(a * 100, dec) == r:
            return True
    return False


def units(prose):
    """Sentences; each Markdown table row counts as one unit."""
    out = []
    for block in re.split(r"\n\s*\n", prose):
        lines = block.splitlines()
        if lines and lines[0].lstrip().startswith("|"):
            out.extend(ln for ln in lines if ln.strip())
        else:
            out.extend(re.split(r"(?<=[.!?])(?<!\bpp\.)(?<!\bp\.)\s+", block))
    return out


def _label_regex(label):
    """'ML-DSA-65' -> regex that also matches 'ML-DSA 65' / 'MLDSA-65' style spellings."""
    parts = [re.escape(x) for x in re.split(r"[-\s]+", label) if x]
    return re.compile(r"[-\s]?".join(parts), re.I)


ALG_NAME_RE = re.compile(r"(?i)\b(?:ML-KEM|ML-DSA|SLH-DSA|FALCON|HQC|Kyber|Dilithium|SPHINCS\+?|FrodoKEM|BIKE|McEliece)[-\s]?[\w-]*")


def table_checks(prose, source_texts, window=160, lookup=None):
    """Row-level check: a number in a table row must stand within `window` characters after the row label
    (first cell) in a cited source (sheet or retrieved passage). Rows whose label is nowhere in the sources
    are only reported for manual checking. source_texts: {cite_key: [text, ...]};
    lookup(label, keys) optionally returns more passages from the PDFs (RAG index)."""
    bad, unverified = [], []
    for block in re.split(r"(?m)^(?=#{1,4} )", prose):
        block_keys = {k for m in CITE_RE.finditer(block) for k in cite_parts(m.group(1))} & set(source_texts)
        for ln in block.splitlines():
            if not ln.lstrip().startswith("|") or re.match(r"^\s*\|[\s:|-]+\|?\s*$", ln):
                continue
            cells = [c.strip() for c in ln.strip().strip("|").split("|")]
            label = re.sub(r"\[[^\]]*\]|[*_`]", "", cells[0]).strip()
            row_keys = ({k for m in CITE_RE.finditer(ln) for k in cite_parts(m.group(1))} & set(source_texts)) or block_keys
            rest = PAGE_RE.sub(" ", CITE_RE.sub(" ", " | ".join(cells[1:])))
            rest = ALG_NAME_RE.sub(" ", rest)                  # 'ML-KEM-1024' is a name, its digits are not a measurement
            nums = list(numbers_in(rest))
            if len(label) < 3 or not nums or not row_keys or re.fullmatch(r"[\d.,\s]+", label):
                continue                                       # a row labelled by a number is a value of the model's grid, not a row of the source
            rx = _label_regex(label)
            def find(texts):
                return [t[m.start():m.end() + window] for t in texts for m in rx.finditer(t)]
            windows = find([t for k in row_keys for t in source_texts[k]])
            if not windows and lookup:                       # the label is not in the sheets: ask the PDFs
                windows = find(lookup(label, sorted(row_keys)))
            if not windows:
                unverified.append(f"{label}: label not found in {', '.join(sorted(row_keys))}")
                continue
            allowed = values_in(" ".join(windows))
            if lookup and any(not covered(v, d, allowed) for _, v, d, _, _ in nums):
                # the sheet mentions the label elsewhere (for example in a list): also check the PDF's own table row
                allowed += values_in(" ".join(find(lookup(label, sorted(row_keys)))))
            for tok, v, dec, pct, ctx in nums:
                if not covered(v, dec, allowed):
                    row = " ".join(ln.split())[:90]
                    bad.append(f"{tok} in row '{label}' ({', '.join(sorted(row_keys))}): not next to the label in the source ...{row}...")
    return bad, unverified


SECTION_NUM_RE = re.compile(r"\bSections? (\d+|[IVX]+)\b")
MEMORY_RE = re.compile(r"(?i)\bmemory (budget|constraint|usage|footprint|requirement)s?\b")
MEMORY_OK = re.compile(r"(?i)\b(not|future|exclud|without|beyond|ignor|neither|nor|extension|could|would|if)\b")
MEMORY_MODEL = re.compile(r"(?i)\b(we|our|the model|pqc-select|this paper|the rule|the selection|the selector|the framework)\b")   # memory as context ("engineers face memory constraints") is fine
PROMISE_RE = re.compile(r"(?i)\bwe (plan|intend|will) to (evaluate|test|measure|investigate|compare)|\bwe hypothesi[sz]e\b|\(H\d\)|\bhypothes[ie]s H\d")

TERM_WATCH = [
    (r"\b(hypothesis|hypotheses) H\d\b|\bH[1-3]\b(?=[ ,.)])", "a hypothesis label is used but no hypothesis is stated; state it or drop it"),
    (r"\bML-WE\b", "write MLWE"),
    (r"(?i)\bset of standardi[sz]ed algorithms", "FALCON and HQC are not covered by the FIPS documents reviewed: say 'the parameter sets evaluated here'"),
    (r"(?i)\b(frequently|often|largely) dominat\w+|\bdominat\w+ the selection", "'dominate' is a term of the model (a choice better on both criteria): say in how many cells a scheme is selected"),
    (r"(?i)\bhighly consistent\b|\bsignificantly (alter|change)\w*", "state the numbers (cells that agree, cells that change) instead of this wording"),
    (r"(?i)\bcycles\b(?![^.]*(?:thousand|kilo|million|kcycles))[^.]{0,60}\b\d{1,3},\d{3}\b(?!,)", "check the unit: tables of cycle counts are often in thousands of cycles"),
    (r"\bEnc/Sign\b", "name the operation: encapsulation (KEM) or signing (signature)"),
    (r"(?i)\b(this (thesis|paper|review|study)|we|our)\b[^.]{0,60}\bsystematic (literature )?review\b", "no systematic search was run"),
    (r"(?i)\b(\d+(\.\d+)?x|(two|three|four|five|ten|\d+(\.\d+)?) times) (faster|slower)\b", "a speed ratio needs its benchmark, platform and operations"),
]


NO_CHOICE_RE = re.compile(r"(?i)\b(none|no (?:feasible )?(?:choice|algorithm|scheme|signature)|without a (?:feasible )?choice|infeasible)\b")
RUNS_RE = re.compile(r"(?i)\b(two|three|four|five|\d+|repeated|both|all|the) runs\b|\bbetween (the )?runs\b|\brun-to-run\b")


def overclaims(sent, results):
    """Statements of earlier drafts that the numbers in results.json do not support (decision paper)."""
    out = []
    if re.search(r"\bFIPS\b", sent) and re.search(r"(?i)\b(shift|switch|move|force|necessitat)\w*", sent) and "ML-DSA" in sent and not NO_CHOICE_RE.search(sent) \
            and ((results.get("fips_effect") or {}).get("became_infeasible") or 0):
        out.append("say how many cells keep no choice, not only that the choice moves to ML-DSA")
    if RUNS_RE.search(sent) and re.search(r"(?i)implementation(-specific)? (factors?|differences?|effects?)", sent) and not re.search(r"(?i)\bnot\b", sent):
        out.append("two runs of one build show run-to-run variation, not an effect of the implementation")
    if "OpenSSL" in sent and re.search(r"(?i)unanimous", sent) and not re.search(r"(?i)\b(not|except|without|separate\w*)\b", sent):
        out.append("the OpenSSL table is not part of the unanimous cells")
    lost = (results.get("fips_effect") or {}).get("became_infeasible")
    if lost and re.search(rf"(?i)\b{lost} of (?:those|these|them)\b", sent):
        out.append(f"the {lost} cells without a choice are not part of the cells that change: they are other cells")
    if re.search(r"(?i)\b(?:these|existing|current|previous|prior|other) (?:\w+ )?(?:studies|works?|benchmarks|literature|approaches|research)\b[^.]*\b(?:lacks?|fails?|suffers?|ignores?|overlooks?)\b", sent) or re.search(r"(?i)\bthey (?:often |usually )?lack\b", sent):
        out.append("a gap in the literature is claimed, but the review is not systematic: say what the sources do and what this paper adds")
    by_lib = results.get("repeat_pct_by_library") or {}
    allowed = {str(v): k for k, v in by_lib.items()} or ({str(results["repeat_max_rel_diff_pct_max"]): ""} if results.get("repeat_max_rel_diff_pct_max") else {})
    m = re.search(r"(?i)up to (\d+(?:\.\d+)?)\s?%", sent)
    if allowed and m and (RUNS_RE.search(sent) or "across runs" in sent) and "key generation" not in sent.lower():
        if m.group(1) not in allowed:
            out.append(f"the run-to-run difference is {', '.join(f'{v} % {k}'.strip() for v, k in allowed.items())}")
        elif by_lib and allowed[m.group(1)].lower() not in sent.lower() and len(by_lib) > 1:
            out.append(f"{m.group(1)} % belongs to {allowed[m.group(1)]}: name the library")
    for x in results.get("profiles_broken_by_other_tables") or []:          # a time set against a budget must be the one the model computes
        if x["choice"] in sent and "(budget " not in sent and re.search(r"(?i)\bbudget\b", sent) and re.search(rf"\b{x['max_ms']:g} ms\b", sent):
            times = {float(t.replace(",", "")) for t in re.findall(r"(?i)\b(?:needs?|requires?|takes?|requiring|taking) (?:about )?(\d[\d,]*(?:\.\d+)?) ms\b", sent)} - {float(x["max_ms"])}
            ok = {y["ms"] for y in results["profiles_broken_by_other_tables"]} | {float(y["max_ms"]) for y in results["profiles_broken_by_other_tables"]}
            if times - ok:
                out.append(f"{x['choice']} needs {x['ms']:g} ms (the operation time of the model), not {', '.join(f'{t:g}' for t in sorted(times - ok))} ms")
                break
    if re.search(r"(?i)\b(isolated benchmarks?|high-level guidance|categorical guidance)\b", sent) and re.search(r"(?i)recommend|selection|Song|Zhebka", sent) and "[" in sent:
        out.append("a source that recommends or ranks algorithms is not an 'isolated benchmark': say what it does")
    return out


def term_watch(prose):
    """Known wording errors. A sentence that cites a source may name that source's own method, so it is skipped
    for the 'systematic review' rule only."""
    out = []
    for sent in re.split(r"(?<=[.!?])\s+", prose):
        for pat, hint in TERM_WATCH:
            if "systematic" in pat and (CITE_RE.search(sent) or re.search(r"(?i)\b(not|no|nor|neither)\b[^.]{0,40}systematic", sent)):
                continue
            for m in re.finditer(pat, sent):
                out.append(f"'{m.group(0)}': {hint}")
    return out


def lint(md, fise, paper_type, plan_text="", results_text="", extra_keys=(), passages=None, lookup=None):
    body = md.partition("\n## References")[0]
    prose = strip_code(body)
    keys = {f["cite_key"] for f in fise} | set(extra_keys)
    sheet_vals = {f["cite_key"]: values_in(json.dumps(f, ensure_ascii=False)) for f in fise}
    for key, texts in (passages or {}).items():       # passages the RAG writer saw: also a valid source
        if key in sheet_vals:
            sheet_vals[key] += values_in(" ".join(texts))
    own_vals = values_in(plan_text) + values_in(results_text)          # plan.txt + results.json
    all_vals = own_vals + [v for vs in sheet_vals.values() for v in vs]
    r = {k: [] for k in (PLACEHOLDERS, OWN_CLAIMS, UNKNOWN_CITES, CITED_NUMBERS, UNTRACED,
                         UNTRACED_INTS, TABLE_MISMATCH, TABLE_UNVERIFIED, UNCITED, REPEATS, ABSTRACT_LONG, TERMS,
                         SECTION_REFS, PROMISES, OVERCLAIMS)}

    for ln in body.splitlines():
        if PLACEHOLDER_RE.search(ln):
            r[PLACEHOLDERS].append(ln.strip()[:140])

    ab = re.search(r"(?ms)^## Abstract\s*\n(.*?)(?=^## )", body)
    if ab and len(ab.group(1).split()) > 250:
        r[ABSTRACT_LONG].append(f"{len(ab.group(1).split())} words (most venues allow 150-250)")

    if paper_type == "decision":                   # memory is not an input of the model: not in the abstract or the introduction
        for i, part in enumerate(re.split(r"(?m)^##\s+", prose)):
            title = part.split("\n", 1)[0].strip().lower()
            if i == 0 or title.startswith("introduction"):
                for sent in re.split(r"(?<=[.!?])\s+", part):
                    if MEMORY_RE.search(sent) and MEMORY_MODEL.search(sent) and not MEMORY_OK.search(sent):
                        r[PROMISES].append(sent.strip()[:140])
    cited = set()
    try:
        own_results = json.loads(results_text) if paper_type == "decision" and results_text.strip().startswith("{") else {}
    except ValueError:
        own_results = {}
    for sent in units(prose):
        if own_results and not sent.lstrip().startswith("|"):
            for why in overclaims(sent, own_results):
                r[OVERCLAIMS].append(f"{sent.strip()[:140]} -> {why}")
        hedged = bool(HEDGE.search(sent))
        ours = paper_type in ("position", "thesis") and any(re.search(p, sent, re.I) for p in OUR_CLAIMS)
        pats = GENERIC_CLAIMS if paper_type != "decision" else [p for p in GENERIC_CLAIMS if "empirically" in p or "consistently" in p or "parity" in p]
        generic = any(re.search(p, sent, re.I) for p in pats) and not CITE_RE.search(sent)
        if (ours or generic) and not hedged:
            r[OWN_CLAIMS].append(sent.strip()[:160])

        if SECTION_NUM_RE.search(sent):             # LaTeX numbers the sections; a number written in prose is usually wrong
            r[SECTION_REFS].append(sent.strip()[:140])
        if paper_type == "decision" and PROMISE_RE.search(sent):
            r[PROMISES].append(sent.strip()[:140])

        sent_keys = [k for m in CITE_RE.finditer(sent) for k in cite_parts(m.group(1))]
        for k in sent_keys:
            cited.add(k)
            if k not in keys:
                r[UNKNOWN_CITES].append(k)
        text = PAGE_RE.sub(" ", CITE_RE.sub(" ", sent))
        text = ID_RE.sub(" ", text)                     # standard names (FIPS 204, SP 800-57) are identifiers, not values
        text = re.sub(r"(?m)^\s*(#+\s*)?\d+(\.\d+)*[.)]?\s+", "", text)   # list/heading numbering
        known_keys = [k for k in sent_keys if k in sheet_vals]
        for tok, v, dec, pct, ctx in numbers_in(text):
            if known_keys:       # cited sentence: number must come from a cited source, plan or results
                allowed = own_vals + [x for k in known_keys for x in sheet_vals[k]]
                if not covered(v, dec, allowed):
                    r[CITED_NUMBERS].append(f"{tok} cites {', '.join(known_keys)}: ...{ctx}...")
            elif not covered(v, dec, all_vals):
                r[UNTRACED if (dec or pct) else UNTRACED_INTS].append(f"{tok}  ...{ctx}...")

    swaps = (own_results.get("strategies") or {}).get("time_first_swaps") or {}
    if ab and swaps:                              # the main finding needs its names
        missing = [n for n in ("FALCON", "ML-DSA") if n not in ab.group(1) and any(n in k for k in swaps)]
        if missing:
            r[OVERCLAIMS].append(f"{' '.join(ab.group(1).split()[:12])} -> the abstract does not name {' and '.join(missing)}: say which signature scheme the byte priority and which one the time priority selects")

    texts = {f["cite_key"]: [json.dumps(f, ensure_ascii=False)] + list((passages or {}).get(f["cite_key"], [])) for f in fise}
    r[TABLE_MISMATCH], r[TABLE_UNVERIFIED] = table_checks(prose, texts, lookup=lookup)
    r[TERMS] = term_watch(prose)
    r[UNKNOWN_CITES] = sorted(set(r[UNKNOWN_CITES]))
    r[UNCITED] = sorted(keys - cited)

    firsts, seen = {}, set()
    for sec in re.split(r"(?m)^## ", body)[1:]:
        name, _, rest = sec.partition("\n")
        first = " ".join(rest.strip().split()[:6]).lower()
        if first and first in firsts:
            r[REPEATS].append(f"'{name}' opens like '{firsts[first]}': \"{first}...\"")
        firsts.setdefault(first, name)
    for sent in re.split(r"(?<=[.!?])\s+", prose):
        s = " ".join(sent.split())
        if len(s.split()) > 8:
            if s in seen:
                r[REPEATS].append(f"repeated sentence: {s[:100]}")
            seen.add(s)
    return r


def blocking(result):
    """[(category, count)] for blocking categories that have findings."""
    return [(k, len(result[k])) for k in BLOCKING if result.get(k)]


def _read(path):
    p = Path(path)
    return p.read_text(encoding="utf-8") if p.exists() else ""


def run(draft_path=None):
    config.ensure_dirs()
    draft = Path(draft_path or config.DRAFT_FILE)
    res = lint(draft.read_text(encoding="utf-8"), load_all(), config.PAPER_TYPE,
               _read(config.PLAN_FILE), _read(config.RESULTS_FILE), passages=evidence.load(),
               lookup=evidence.lookup_for(load_all()))
    lines = ["# Lint report (automatic checks)\n"]
    for k, v in res.items():
        tag = " [BLOCKING]" if k in BLOCKING else ""
        lines.append(f"## {k}{tag}: {len(v)}\n")
        lines.extend(f"- {x}" for x in v[:60])
        lines.append("")
    config.LINT_FILE.write_text("\n".join(lines), encoding="utf-8")
    flagged = {k: len(v) for k, v in res.items() if v and k != UNCITED}
    print(f"[lint] {config.LINT_FILE}: " + (", ".join(f"{k}={n}" for k, n in flagged.items()) or "no issues"))
    return res


if __name__ == "__main__":
    run(sys.argv[1] if len(sys.argv) > 1 else None)
