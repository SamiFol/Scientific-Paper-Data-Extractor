"""Second-opinion review: a DIFFERENT model reviews the finished draft like a committee reviewer, then the sections it
criticises are revised from the existing sources only. Issues that need new sources or new work go to the human to-do list.
A revision that adds a lint blocker is reverted. Writes out/peer_review.json (last round) and out/peer_review.md (history)."""
import json
import re

from pipeline import config, fixloop, llm, method, prompts
from pipeline.agents import reviewer
from pipeline.agents.extractor import load_all
from pipeline.common import CITE_RE, cite_parts
from pipeline.rules import GLOBAL_RULES


KIND = {"decision": "short conference paper: a review of a fixed set of sources plus a decision model with a computed "
                    "scenario-grid evaluation on performance tables (reported by sources and, if the paper says so, measured by the authors)",
        "thesis": "structured review of a fixed set of sources (no experiments, no new method)",
        "position": "position paper (no results of its own)", "empirical": "empirical paper with real results"}
HUMAN_ONLY = ("needs_new_source", "needs_new_work")


def _read(p):
    return p.read_text(encoding="utf-8") if p.exists() else ""


def sections():
    return sorted(f for f in config.SECTIONS_DIR.glob("*.md") if not f.name.startswith("00_"))


def heading(path):
    m = re.search(r"(?m)^#{1,3}\s+(.*)$", path.read_text(encoding="utf-8"))
    return re.sub(r"^[\d.\s]+", "", m.group(1)).strip().lower() if m else ""


def map_issues(issues, files):
    """-> ({section_file: [issue text]}, [issues for the human])."""
    todo, human = {}, []
    heads = {f: heading(f) for f in files}
    for i in issues:
        text = f"[{i.get('severity')}] {i.get('problem')} -> {i.get('instruction')}"
        if i.get("fix") in HUMAN_ONLY:
            human.append(f"{i.get('section')}: {i.get('problem')} ({i.get('fix')}: {i.get('instruction')})")
            continue
        sec = re.sub(r"^[\d.\s]+", "", str(i.get("section", ""))).strip().lower()
        f = next((f for f, h in heads.items() if sec and (sec == h or sec in h or h in sec)), None)
        if f is not None and method.is_kept(f):
            human.append(f"{i.get('section')}: {i.get('problem')} (section kept by --keep: {i.get('instruction')})")
            continue
        if f is not None and method.is_code_file(f, config.PAPER_TYPE):
            human.append(f"{i.get('section')}: {i.get('problem')} (section written by the code: change pipeline/decision.py or pipeline/method.py)")
            continue
        if f is None:
            human.append(f"{i.get('section')}: {i.get('problem')} (could not map to a section: {i.get('instruction')})")
        else:
            todo.setdefault(f, []).append(text)
    return todo, human


def review_once(draft, venue):
    fise = load_all()
    sources = "\n".join(f"- {f['cite_key']} {f.get('title')} ({f.get('year')})" for f in fise)
    prompt = prompts.load("peer_reviewer_input", venue=venue, kind=KIND.get(config.PAPER_TYPE, config.PAPER_TYPE),
                          sources=sources, draft=draft)
    system = prompts.load("peer_reviewer")
    return json.loads(llm.call(config.MODEL_PEER, prompt, system, json_out=True, max_tokens=config.MAX_OUT_ANALYZE))


def revise(path, issues, fise):
    text = path.read_text(encoding="utf-8")
    keys = {k for m in CITE_RE.finditer(text) for k in cite_parts(m.group(1))}
    sheets = [f for f in fise if f["cite_key"] in keys]
    prompt = prompts.load("peer_fix", global_rules=GLOBAL_RULES, issues="\n".join(f"- {i}" for i in issues),
                          sheets=json.dumps(sheets, ensure_ascii=False), section=text)
    from pipeline.agents import writer
    prompt += "\n\n" + writer.guidance(method.section_title(text))
    new = llm.call(config.MODEL_SMART, prompt, "You revise one section of a scientific paper.", max_tokens=config.MAX_OUT_WRITE)
    if config.PAPER_TYPE != "decision":
        return new
    new = method.clean_model_text(new, path.stem)
    return method.with_heading(new, method.first_heading(text)) if method.first_heading(text) else new


def blockers_for(path, fise):
    return fixloop.collect(None, [f for f in sections()]).get(path, [])


def render(history):
    out = ["# Peer review history (second-opinion model)\n"]
    for n, r in enumerate(history, 1):
        out += [f"## Round {n}: overall {r.get('overall')}/10, {r.get('recommendation')}\n", str(r.get("summary", "")), ""]
        out += [f"- {s.get('criterion')}: {s.get('score')} ({s.get('reason')})" for s in r.get("scores", [])]
        out += ["", "Issues:"] + [f"- [{i.get('severity')}] {i.get('section')}: {i.get('problem')} ({i.get('fix')})"
                                   for i in r.get("issues", [])] + [""]
    return "\n".join(out)


def run(venue="Target venue", rounds=None, target=None):
    rounds = config.PEER_ROUNDS if rounds is None else rounds
    target = config.PEER_TARGET if target is None else target
    fise, history, human = load_all(), [], []
    if (llm.effective(config.MODEL_PEER) or llm._norm(config.MODEL_PEER)) == (llm.effective(config.MODEL_SMART) or llm._norm(config.MODEL_SMART)):
        print("[peer] WARNING: the reviewer is the same model as the writer; set MODEL_PEER to another provider for an independent opinion.")
    for n in range(1, rounds + 2):          # rounds = revise cycles; the last pass only re-scores
        draft = _read(config.DRAFT_FILE)
        res = review_once(draft, venue)
        history.append(res)
        (config.OUT_DIR / "peer_review.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[peer] round {n}: overall {res.get('overall')}/10 ({res.get('recommendation')}), "
              f"{len(res.get('issues', []))} issue(s) [{llm.LAST_MODEL}]")
        todo, h = map_issues(res.get("issues", []), sections())
        human += h
        if (res.get("overall") or 0) >= target or not todo or n > rounds:
            break
        for f, issues in todo.items():
            old = f.read_text(encoding="utf-8")
            f.write_text(revise(f, issues, fise), encoding="utf-8")
            fixloop.rebuild(fise)
            if blockers_for(f, fise):                      # the revision broke a check: keep the old section
                f.write_text(old, encoding="utf-8")
                fixloop.rebuild(fise)
                print(f"[peer] reverted {f.name}: the revision added lint blockers")
        reviewer.run()
    (config.OUT_DIR / "peer_review.md").write_text(render(history), encoding="utf-8")
    if human:
        p = config.HUMAN_FILE
        p.write_text(_read(p).rstrip() + "\n\n## From the peer review (needs new sources or new work)\n"
                     + "\n".join(f"- [ ] {h}" for h in human) + "\n", encoding="utf-8")
    return history
