"""Optional last step with ONE better (paid) model: --step final. Only the model-written sections and the abstract are sent, one call each. A version is kept
only if a program finds no new number, the same citations, no new blocker and no extra length; otherwise the free version stays."""
import re

from pipeline import cache, config, fixloop, gate, lint, llm, method, prompts
from pipeline.agents import writer
from pipeline.agents.extractor import load_all
from pipeline.common import CITE_RE, cite_parts


def _nums(t):
    return set(re.findall(r"\d+(?:,\d{3})*(?:\.\d+)?", CITE_RE.sub(" ", t)))


def _cites(t):
    return {k for m in CITE_RE.finditer(t) for k in cite_parts(m.group(1))}


def problems(old, new):
    """Why a polished version is refused; [] = accepted (the blockers of the whole draft are compared separately)."""
    out = []
    if _nums(new) - _nums(old):
        out.append(f"new numbers {sorted(_nums(new) - _nums(old))[:4]}")
    if _cites(new) != _cites(old):
        out.append("other citations")
    if len(new.split()) > 1.05 * len(old.split()) + 5:
        out.append("longer")
    if len(new.split()) < 0.5 * len(old.split()):
        out.append("more than half of the text is gone")
    return out


def _blockers(fise):
    res = lint.lint(config.DRAFT_FILE.read_text(encoding="utf-8"), fise, config.PAPER_TYPE, fixloop._read(config.PLAN_FILE), fixloop._read(config.RESULTS_FILE), passages=gate.evidence.load())
    return sum(n for _, n in lint.blocking(res))


def run():
    spec = config.MODEL_FINAL
    if not spec:
        raise RuntimeError("--step final needs MODEL_FINAL in .env, for example MODEL_FINAL=anthropic:claude-sonnet-5-6, and the key of that provider")
    if not llm.has_key(spec):
        raise RuntimeError(f"MODEL_FINAL={spec}: no key for this provider in .env")
    if not config.DRAFT_FILE.exists():
        raise RuntimeError("no draft: run the free pipeline first")
    fise = load_all()
    files = [f for f in sorted(config.SECTIONS_DIR.glob("*.md")) if not method.is_code_file(f, config.PAPER_TYPE) and not method.is_kept(f)]
    print(f"[final] {spec}: {len(files)} sections, {sum(len(f.read_text(encoding='utf-8').split()) for f in files)} words; one call per section")
    print(f"[final] backup: {cache.backup()}")
    fixloop.rebuild(fise)
    before, done = _blockers(fise), 0
    for f in files:
        old = f.read_text(encoding="utf-8")
        head, table = method.split_tables(old)                         # code-written tables are not sent
        new = llm.call(spec, prompts.load("final_polish", guidance=writer.guidance(method.section_title(old)), section=head),
                       "You edit one section of a scientific paper.", max_tokens=config.MAX_OUT_WRITE, temperature=0.3, only=True)
        if config.PAPER_TYPE == "decision":
            new = method.clean_model_text(new, f.stem)
        new = method.with_heading(new, method.first_heading(old)) if method.first_heading(old) else new
        why = problems(head, new)
        if not why:
            f.write_text(new.rstrip() + ("\n\n" + table if table else "\n"), encoding="utf-8")
            fixloop.rebuild(fise)
            after = _blockers(fise)
            if after > before:
                why = ["new blocker in the checks"]
                f.write_text(old, encoding="utf-8")
                fixloop.rebuild(fise)
            else:
                before, done = after, done + 1
        print(f"  {f.name}: " + ("improved" if not why else f"kept as it was ({'; '.join(why)})"))
    print(f"[final] {done} of {len(files)} sections improved")
    return done
