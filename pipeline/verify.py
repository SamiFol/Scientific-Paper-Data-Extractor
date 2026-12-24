"""Sentence check: every sentence of the model-written sections that has a number or a citation is compared, one by one, with the sheets of the sources
it cites and with the computed results. Each verdict must quote the material; the quote is looked up by the code, so an invented one does not count.
  contradicted + a real quote -> an unsupported claim in review.json: the gate blocks and the fix loop rewrites the sentence
  everything else that is not supported -> a line for the human in out/sentence_check.md
Verdicts are cached by sentence and material (out/sentence_check.json), so a second review only pays for sentences that changed."""
import json
import re

from pipeline import config, lint, llm, method, prompts
from pipeline.common import CITE_RE, cite_parts, sha256

BATCH = 12                                   # sentences per call: small models lose track in longer lists
MAX_SHEET, MAX_SHEETS = 14_000, 45_000       # characters


def sentences(text):
    """Sentences with a digit or a citation; headings, tables, code and the code-written block of measured tables are left out."""
    text = method.split_tables(text)[0]
    lines = [ln for ln in re.sub(r"```.*?```", " ", text, flags=re.S).splitlines() if not ln.lstrip().startswith(("#", "|"))]
    out = []
    for s in lint.units("\n".join(lines)):
        s = " ".join(s.split())
        bare = CITE_RE.sub(" ", s)
        if len(s.split()) >= 5 and "remainder of this paper contains" not in s and (CITE_RE.search(s) or re.search(r"(?<![\w-])\d", bare)):
            out.append(s)
    return out


def _norm(s):
    return re.sub(r"[^a-z0-9.%]+", " ", str(s).lower()).replace(" . ", " ").strip()


def quoted(evidence, material):
    """Is the quote in the material? Exact after normalisation, or 80 % of its three-word runs (models shorten and re-punctuate quotes)."""
    e, m = _norm(evidence), _norm(material)
    w = e.split()
    if len(w) < 3:
        return False
    if e in m:
        return True
    runs = [" ".join(w[i:i + 3]) for i in range(len(w) - 2)]
    return sum(r in m for r in runs) / len(runs) >= 0.8


def echoed(evidence, sentence):
    """The model copied the sentence it should check instead of the material: that is no evidence, and the sentence is asked again."""
    e, s = _norm(CITE_RE.sub(" ", str(evidence))), _norm(CITE_RE.sub(" ", sentence))
    return len(e.split()) >= 6 and (e in s or s in e)


def _results_text():
    out = []
    for p in sorted(config.SECTIONS_DIR.glob("*.md")):
        if method.is_code_file(p, config.PAPER_TYPE):
            out.append(re.sub(r"```.*?```", " ", p.read_text(encoding="utf-8"), flags=re.S))
    if config.RESULTS_FILE.exists() and config.PAPER_TYPE == "decision":
        from pipeline import decision
        try:
            out.insert(0, decision.writer_facts(json.loads(config.RESULTS_FILE.read_text(encoding="utf-8"))))
        except (KeyError, ValueError):
            pass
    return "\n\n".join(out)


def _ask(section, items, results, sheets, again=False):
    prompt = prompts.load("verify_sentences_input", section=section, sentences="\n".join(f"{i}. {s}" for i, s in items), results=results or "NONE", sheets=sheets or "NONE")
    if again:
        prompt += "\n\nYour last answer gave no evidence for these sentences, or repeated the sentence itself. Copy the words from the RESULTS or the SHEETS; if there are none, answer not_found."
    raw = llm.call(config.MODEL_CHECK, prompt, prompts.load("verify_sentences"), json_out=True, max_tokens=config.MAX_OUT_WRITE, temperature=0.0)
    got = {}
    for v in json.loads(raw).get("verdicts") or []:
        try:
            got[int(v.get("id"))] = v
        except (TypeError, ValueError):
            continue
    return got


def judge(v, material):
    """The model's verdict after the quote was looked up: supported | contradicted | unconfirmed | not_found | unchecked."""
    if not v:
        return "unchecked"
    verdict = str(v.get("verdict"))
    if verdict not in ("supported", "contradicted"):
        return "not_found"
    return verdict if quoted(v.get("evidence"), material) else "unconfirmed"


def check(fise):
    """-> list of {section, sentence, verdict, evidence, correction}."""
    cache_file = config.OUT_DIR / "sentence_check.json"
    try:
        cache = json.loads(cache_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}
    by_key, results, out, fresh = {f["cite_key"]: f for f in fise}, _results_text(), [], {}
    for p in sorted(config.SECTIONS_DIR.glob("*.md")):
        if method.is_code_file(p, config.PAPER_TYPE):
            continue
        sents = sentences(p.read_text(encoding="utf-8"))
        for start in range(0, len(sents), BATCH):
            items = list(enumerate(sents[start:start + BATCH], 1))
            keys = sorted({k for _, s in items for m in CITE_RE.finditer(s) for k in cite_parts(m.group(1))} & set(by_key))
            cap = min(MAX_SHEET, MAX_SHEETS // max(1, len(keys)))
            sheets = "\n\n".join(f"{k}: {json.dumps(by_key[k], ensure_ascii=False)[:cap]}" for k in keys)
            material = results + "\n" + sheets
            ids = {i: sha256(s + "\0" + results + "\0" + "".join(json.dumps(by_key[k], ensure_ascii=False) for m in CITE_RE.finditer(s) for k in cite_parts(m.group(1)) if k in by_key)) for i, s in items}
            todo = [(i, s) for i, s in items if ids[i] not in cache]
            for attempt in range(2):                                   # a sentence the model skipped is asked once more
                if not todo:
                    break
                try:
                    got = _ask(p.stem, todo, results, sheets, again=attempt > 0)
                except (RuntimeError, ValueError) as e:                # no model available or no JSON: the check must not stop the run
                    print(f"  [check] {p.name}: not checked ({str(e)[:80]})")
                    break
                if attempt == 0:
                    text_of = dict(todo)
                    got = {i: v for i, v in got.items() if i in text_of and not (echoed(v.get("evidence"), text_of[i]) and not quoted(v.get("evidence"), material))}
                for i, _ in todo:
                    if i in got:
                        cache[ids[i]] = {"verdict": judge(got[i], material), "evidence": str(got[i].get("evidence") or "")[:400], "correction": str(got[i].get("correction") or "")[:600]}
                todo = [(i, s) for i, s in todo if i not in got]
            for i, s in items:
                c = cache.get(ids[i]) or {"verdict": "unchecked", "evidence": "", "correction": ""}
                if ids[i] in cache:
                    fresh[ids[i]] = cache[ids[i]]
                out.append({"section": p.stem, "sentence": s, **c})
    cache_file.write_text(json.dumps(fresh, ensure_ascii=False, indent=1), encoding="utf-8")
    write_report(out)
    return out


def write_report(rows):
    n = lambda v: sum(r["verdict"] == v for r in rows)
    L = ["# Sentence check (every sentence with a number or a citation)", "",
         f"{len(rows)} sentences: {n('supported')} supported, {n('contradicted')} contradicted, {n('unconfirmed')} with a quote that is not in the material, {n('not_found')} not found, {n('unchecked')} not checked.",
         "Read the sentences below against the source yourself. A 'supported' sentence was compared by a model and can still be wrong.", ""]
    for v, title in (("contradicted", "Contradicted: these block the export"), ("unconfirmed", "The model's quote was not found: check by hand"),
                     ("not_found", "Not found in the sheet or the results: check by hand"), ("unchecked", "Not checked")):
        hit = [r for r in rows if r["verdict"] == v]
        if hit:
            L += [f"## {title}", ""] + [f"- **{r['section']}**: {r['sentence']}" + (f"\n  - material: \"{r['evidence']}\"" if r["evidence"] else "") + (f"\n  - suggestion: {r['correction']}" if r["correction"] else "") for r in hit] + [""]
    (config.OUT_DIR / "sentence_check.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"  [check] {len(rows)} sentences: {n('contradicted')} contradicted, {n('unconfirmed') + n('not_found') + n('unchecked')} to check by hand -> out/sentence_check.md")


def as_claims(rows):
    return [{"claim": r["sentence"], "section": r["section"], "source": "sentence check", "status": "unsupported",
             "note": f"the material says: {r['evidence']}. Suggested: {r['correction']}"} for r in rows if r["verdict"] == "contradicted"]
