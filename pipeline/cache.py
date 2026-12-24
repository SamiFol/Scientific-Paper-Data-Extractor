"""Input hash + --fresh: detect stale derived files (analysis, sections, draft) after the inputs change."""
import json
import shutil
from datetime import datetime

from pipeline import config
from pipeline.common import sha256

HASH_FILE_NAME = "input_hash.json"


def _read(p):
    return p.read_text(encoding="utf-8") if p and p.exists() else ""


def input_state(topic="", name=None, paper_type=None):
    """Everything that should invalidate analysis/sections when it changes."""
    pdfs = sorted((p.name, p.stat().st_size) for p in config.PAPERS_DIR.glob("*.pdf"))
    return {"pdfs": pdfs, "plan": sha256(_read(config.PLAN_FILE)), "status": sha256(_read(config.STATUS_FILE)),
            "topic": topic, "name": name or config.FRAMEWORK_NAME, "type": paper_type or config.PAPER_TYPE}


def digest(state):
    return sha256(json.dumps(state, sort_keys=True))


def hash_path():
    return config.OUT_DIR / HASH_FILE_NAME


def check(topic=""):
    """Return True if inputs changed since the derived files were built (and print a warning)."""
    new = digest(input_state(topic))
    hp = hash_path()
    old = json.loads(hp.read_text(encoding="utf-8")).get("hash") if hp.exists() else None
    derived = config.ANALYSIS_FILE.exists() or any(config.SECTIONS_DIR.glob("*.md"))
    changed = bool(old) and old != new and derived
    if changed:
        print("[cache] WARNING: inputs changed since the last run (PDFs, plan.txt, status, topic, name or type). "
              "analysis.json and sections/ may be stale; re-run with --fresh.")
    return changed


def save(topic=""):
    config.OUT_DIR.mkdir(parents=True, exist_ok=True)
    hash_path().write_text(json.dumps({"hash": digest(input_state(topic))}), encoding="utf-8")


BACKUP = ("paper.tex", "paper.pdf", "paper_draft.md", "refs.bib", "results.json", "review.json", "analysis.json", "sentence_check.md")


def backup():
    """Copy the current text to out/backups/<time>; returns the folder, or None when there is nothing to save."""
    if not any(config.SECTIONS_DIR.glob("*.md")) and not config.DRAFT_FILE.exists():
        return None
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    d, k = config.OUT_DIR / "backups" / stamp, 1
    while d.exists():
        k += 1
        d = config.OUT_DIR / "backups" / f"{stamp}_{k}"
    (d / "sections").mkdir(parents=True)
    for f in config.SECTIONS_DIR.glob("*.md"):
        shutil.copy2(f, d / "sections" / f.name)
    for n in BACKUP:
        if (config.OUT_DIR / n).exists():
            shutil.copy2(config.OUT_DIR / n, d / n)
    return d


def backups():
    return sorted(p for p in (config.OUT_DIR / "backups").glob("*") if (p / "sections").is_dir())


def restore(name=""):
    """Bring the model-written sections of a backup back (default: the newest one made before now). The present text is saved first, and the sections
    written by the code are not restored: they are computed again from the present data. Returns the folder that was used."""
    from pipeline import method
    have = backups()
    pick = [p for p in have if p.name == name] if name else have[-1:]
    if not pick:
        raise RuntimeError(f"no backup {name or ''} in {config.OUT_DIR / 'backups'}; there are: {', '.join(p.name for p in have) or 'none'}")
    backup()
    for f in sorted((pick[0] / "sections").glob("*.md")):
        if not method.is_code_file(f, config.PAPER_TYPE):
            shutil.copy2(f, config.SECTIONS_DIR / f.name)
    return pick[0]


def fresh():
    """Delete derived files after a backup (keeps extracted sheets, which cost the most to produce, and the sections named by --keep)."""
    from pipeline import method
    saved = backup()
    kept = {f.name: f.read_text(encoding="utf-8") for f in config.SECTIONS_DIR.glob("*.md") if method.is_kept(f)}
    config.ANALYSIS_FILE.unlink(missing_ok=True)
    config.DRAFT_FILE.unlink(missing_ok=True)
    config.REVIEW_FILE.unlink(missing_ok=True)
    config.EVIDENCE_FILE.unlink(missing_ok=True)
    shutil.rmtree(config.SECTIONS_DIR, ignore_errors=True)
    config.SECTIONS_DIR.mkdir(parents=True, exist_ok=True)
    for name, text in kept.items():
        (config.SECTIONS_DIR / name).write_text(text, encoding="utf-8")
    hash_path().unlink(missing_ok=True)
    if saved:
        print(f"[cache] --fresh: the earlier text is saved in {saved}")
    if kept:
        print(f"[cache] --fresh: kept {', '.join(sorted(kept))}")
    print("[cache] --fresh: removed analysis.json, sections/, paper_draft.md, review.json, evidence.json (sheets kept)")