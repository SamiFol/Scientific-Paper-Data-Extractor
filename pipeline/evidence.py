"""RAG evidence for the writer: for each section, retrieve the best passages from the source PDFs.
Passages are verbatim text with page numbers. They are saved to out/evidence.json, so numbers that appear
in them count as traceable in the lint (same as numbers in the sheets)."""
import json
import re

from pipeline import config


def open_index():
    """The ChromaDB index shared with the MCP server (same folder, same embedding)."""
    from mcp_server import rag             # imported late: chromadb is only needed with --rag
    return rag.PaperIndex(config.RAG_STORE, config.RAG_EMBEDDING)


def build_index(index=None):
    """Index every PDF in papers/ (unchanged files are skipped). Returns a list of reports."""
    index = index or open_index()
    reports = []
    for pdf in sorted(config.PAPERS_DIR.glob("*.pdf")):
        try:
            rep = index.index_pdf(pdf)
        except ValueError as e:                 # scanned PDF without text
            print(f"[rag] WARNING: {e}")
            continue
        print(f"[rag] {rep['name']}: {rep['status']} ({rep['chunks']} chunks)")
        reports.append(rep)
    return reports


def section_query(sec):
    """What to search for: the section title, goal and key points."""
    points = " ".join(str(p) for p in (sec.get("key_points") or []))
    return re.sub(r"\s+", " ", f"{sec.get('title', '')}. {sec.get('goal', '')} {points}").strip()[:700]


def _wanted(sec, fise):
    keys = set(sec.get("papers") or [])
    return [f for f in fise if f["cite_key"] in keys and f.get("source_file")] or \
           [f for f in fise if f.get("source_file")]


def for_section(sec, fise, k=None, index=None):
    """Return (text for the prompt, {cite_key: [passage, ...]}). Best passages first, spread over the papers."""
    k = k or config.RAG_PASSAGES
    index = index or open_index()
    papers = _wanted(sec, fise)
    if not papers:
        return "", {}
    query = section_query(sec)
    per_paper = max(2, -(-k // len(papers)) + 1)             # a few per paper, so one paper cannot take all slots
    hits = []
    for f in papers:
        for h in index.search(query, per_paper, config.PAPERS_DIR / f["source_file"]):
            hits.append((h["distance"], f["cite_key"], h))
    hits.sort(key=lambda x: x[0])
    lines, found = [], {}
    for _, key, h in hits[:k]:
        lines.append(f"{key} p.{h['page']}: \"{' '.join(h['text'].split())}\"")
        found.setdefault(key, []).append(h["text"])
    return "\n".join(lines), found


def lookup_for(fise, index=None, k=6):
    """label, cite_keys -> passages of the cited papers that mention the label (used by the table check in lint).
    None when RAG is not available (no store, no chromadb): the check then uses only sheets and saved passages."""
    try:
        index = index or open_index()
        if not index.count():
            return None
    except Exception:
        return None
    src = {f["cite_key"]: config.PAPERS_DIR / f["source_file"] for f in fise if f.get("source_file")}

    def lookup(label, keys):
        out = []
        for key in keys:
            if key in src:
                out += [h["text"] for h in index.search(label, k, src[key])]
        return out
    return lookup


def save(found):
    """Add passages to out/evidence.json (merged with earlier sections, no duplicates)."""
    data = load()
    for key, texts in found.items():
        have = data.setdefault(key, [])
        have.extend(t for t in texts if t not in have)
    config.EVIDENCE_FILE.parent.mkdir(parents=True, exist_ok=True)
    config.EVIDENCE_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def load():
    p = config.EVIDENCE_FILE
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def as_text(limit=60000):
    """All saved passages as one block (for the reviewer), cut at `limit` characters."""
    out = []
    for key, texts in sorted(load().items()):
        out.extend(f"{key}: \"{' '.join(t.split())}\"" for t in texts)
    return "\n".join(out)[:limit]
