"""Scientific audit of a manuscript + proposed contributions, architecture and evaluation design -> out/audit.json, out/audit.md.
Nothing here is a result: designs are proposals, literature claims need a sheet or passage."""
import json
from pathlib import Path

from pipeline import config, evidence, llm, prompts
from pipeline.agents.extractor import load_all
from pipeline.rules import GLOBAL_RULES

SYSTEM = prompts.load("auditor", global_rules=GLOBAL_RULES)
DEFAULT_TOPICS = ("PQC migration; cryptographic asset discovery; CBOM; crypto-agility; application-level crypto-agility; "
                  "cryptographic dependency analysis; PQC in the SDLC; automated migration tools; socio-technical security")


def _list(items):
    return "\n".join(f"- {i}" for i in items) or "- none"


def _table(rows, cols):
    cell = lambda v: str(v).replace("|", "/").replace("\n", " ")
    head = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    return "\n".join(head + ["| " + " | ".join(cell(r.get(c, "")) for c in cols) + " |" for r in rows])


def render(d):
    out = ["# Scientific audit (proposal, no results)\n", "## Audit by question\n",
           _table(d.get("audit", []), ["question", "verdict", "finding", "evidence"]),
           "\n## Major weaknesses\n" + _list(d.get("major_weaknesses", [])),
           "\n## Minor weaknesses\n" + _list(d.get("minor_weaknesses", [])),
           "\n## Unsupported claims\n" + _list(d.get("unsupported_claims", [])),
           "\n## Technical inaccuracies\n" + _table(d.get("technical_inaccuracies", []), ["statement", "correction", "evidence"]),
           "\n## Missing literature (to search, not verified)\n" + _list(d.get("missing_literature", [])),
           "\n## Potentially redundant contributions\n" + _list(d.get("redundant_contributions", [])),
           "\n## Opportunities for originality\n" + _list(d.get("originality_opportunities", [])),
           "\n## Contributions\n" + _table(d.get("contributions", []), ["name", "demonstrable_by"]),
           f"\n**Central research question:** {d.get('research_question_central', '')}\n",
           "**Supporting questions:**\n" + _list(d.get("research_questions_supporting", [])),
           "\n## Architecture (proposal)\n" + _table(d.get("architecture", []),
               ["component", "purpose", "inputs_outputs", "existing_tool_or_custom", "how_tested", "needed_for_minimum_prototype"]),
           "\n**Selection logic:** " + str(d.get("selection_logic", "")),
           "\n## Hypotheses\n" + _table(d.get("hypotheses", []), ["id", "statement", "metric", "baseline", "confirmed_if", "refuted_if"]),
           "\n## Evaluation design\n" + _table(d.get("evaluation_design", []), ["element", "plan"]),
           "\n## LLM use\n" + str(d.get("llm_use", "")),
           "\n## For the authors to supply\n" + "\n".join(f"- [ ] {h}" for h in d.get("human_items", []))]
    return "\n".join(out) + "\n"


def run(manuscript=None, topics=DEFAULT_TOPICS):
    config.ensure_dirs()
    path = Path(manuscript) if manuscript else None
    if path is None or not path.exists():
        raise SystemExit("audit needs --manuscript <file.md|txt> (the manuscript text to audit)")
    print("[audit] auditing the manuscript (weaknesses, contribution, architecture, evaluation design)")
    prompt = prompts.load("auditor_input", manuscript=path.read_text(encoding="utf-8"), topics=topics,
                          sheets=json.dumps(load_all(), ensure_ascii=False),
                          evidence=evidence.as_text() or "NONE (RAG was off)")
    data = json.loads(llm.call(config.MODEL_SMART, prompt, SYSTEM, json_out=True, max_tokens=config.MAX_OUT_ANALYZE))
    (config.OUT_DIR / "audit.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    (config.OUT_DIR / "audit.md").write_text(render(data), encoding="utf-8")
    print(f"  {len(data.get('major_weaknesses', []))} major weaknesses; written out/audit.md")
    return data
