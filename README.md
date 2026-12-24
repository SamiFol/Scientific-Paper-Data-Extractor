# paper_project

## Layout
    main.py              the only command you run
    pipeline/            all pipeline code (agents/, checks, export, llm, config)
    experiment/          optional ReAct-vs-memory experiment (python -m experiment.run / .analyze)
    tests/               offline tests (python -m pytest -q tests)
    docs/                preregistration
    prompts/             all LLM prompts as readable text files (see prompts/INDEX.txt)
    papers/              your source PDFs
    out/                 generated files (created automatically)
    .env  plan.txt       your keys and plan (copy from the .example files)

Agent pipeline: source PDFs -> sheets -> analysis -> (literature) -> draft -> review -> fix loop -> lint -> **gate** -> LaTeX -> PDF.
Optional `experiment/` subproject produces the only numbers of our own (`out/results.json`).

## Setup
    pip install -r requirements.txt          # + pytest to run the tests
    cp .env.example .env                     # fill at least one key: GEMINI_API_KEY (free) and/or ANTHROPIC_API_KEY (Claude)
    cp plan.txt.example plan.txt             # optional: your own decided plan/budgets (used verbatim)
    python -m pytest -q tests                # offline, no keys needed

## Run order
1. Put PDFs in `papers/`.
2. `python main.py --type position --name MYNAME --pages 8 "Topic" "Venue"` runs everything:
   extract -> analyze -> literature -> write -> review -> fix (max 2 rounds) -> gate -> latex -> pdf.
   Single steps: `--step index|extract|analyze|literature|write|review|fix|peer|audit|lint|gate|latex|pdf|submit`.
   `--step peer`: a second model (set `MODEL_PEER` to another provider) reviews the draft like a committee reviewer, the criticised sections are revised from the existing sources only, and issues that need new sources or new work go to `out/human_todo.md` (history in `out/peer_review.md`). `--step audit --manuscript file.md`: scientific audit and research design. `--step submit`: go/no-go checklist for a conference. Set `DOC_NOUN=paper` for conference wording.
3. Read `out/review.json`, `out/claims_vs_evidence.md`, `out/lint_report.md`, `out/human_todo.md`, `out/reading_list.md`.
4. Experiment (empirical papers):
       python -m experiment.run --data data/hotpot_dev_distractor_v1.json --pilot --n 10   # debug
       # fill docs/preregistration.md, then:  python -m experiment.run --lock
       python -m experiment.run --data data/hotpot_dev_distractor_v1.json                  # main (prints call/cost estimate)
       python -m experiment.analyze                                                        # writes out/results.json
   then re-run `python main.py --fresh --step write ...` so the writer can use `results.json`.

## Using Claude
Put `ANTHROPIC_API_KEY=...` in `.env`. To make Claude the main model also add
`MODEL_FAST=anthropic:claude-haiku-5-5` and `MODEL_SMART=anthropic:claude-sonnet-5-5`.
Without those lines Claude is only a last-resort fallback after the free models.

## Useful flags
`--fresh` (drop analysis/sections/draft) · `--strict-extract` · `--force` (export despite gate blockers, loud) ·
`--no-fix` · `--no-literature` · `--download` (fetch arXiv PDFs) · `--template-dir DIR` · `--anonymous` · `--bib FILE` ·
`--allow-fallback` (PDF: TikZ-as-text / HTML, draft quality only).

## Rules the code enforces
- No result of our own without `results.json`/`plan.txt`; every number in a cited sentence must be in the cited sheet.
- Export is blocked by: placeholders, unsupported own-results claims, unknown citations, numbers not in the cited source,
  untraced result-like numbers, unsupported claims or abstract/conclusion mismatches in the review, a stale review.
- `refs.bib` contains only references resolved from a real record (PDF metadata, arXiv, DBLP).
- LaTeX export fails on `[TODO]` and unresolved citations; PDF build fails if LaTeX fails.

## Human checklist before submitting
- [ ] Read the whole paper; check every claim in `claims_vs_evidence.md` against the PDF.
- [ ] Add the PDFs listed in `out/reading_list.md`, re-run extract/analyze, check `missing_related_work` is empty.
- [ ] Sheets marked `"truncated": true` or extracted by a weaker fallback model: re-extract (`--strict-extract`).
- [ ] Run the real experiment, or keep the paper a position paper; never edit `results.json` by hand.
- [ ] Download the venue template, run with `--template-dir`, `--anonymous` if double-blind; check page limit and format.
- [ ] Verify every entry in `refs.bib` (key, venue, year); fix author names.
- [ ] Figures: open the PDF and check TikZ diagrams.
- [ ] Check ethics/compute/reproducibility statements the venue requires; write the acknowledgments yourself.


### Conference paper with an own contribution (`--type decision`)

    python main.py --type decision --pages 6 --anonymous "Quantum-resistant algorithms" "CIIT 2027"

Short IEEE two-column paper (CIIT 2027: up to 6 pages, IEEE template; SACI 2027: check its call for papers PDF for the limit).
Besides the compact review it contains a decision model computed by `pipeline/decision.py`: a constraint-first selection of
post-quantum algorithms (security level, byte budget, time budget, optional FIPS requirement) evaluated on a scenario grid
from one main performance table, with a seeded perturbation of the timings.
The main table is `papers/perf_data/own_liboqs.csv` (your own measurements: one machine, one library, FIPS sizes); the table found in the
PDFs is then one of the further tables. `--main-table source` goes back to the table in the PDFs, `--main-table FILE.csv` uses another measured table.
`out/results.json` holds every number of the paper's own; the sections "Decision Model" and "Evaluation" and their tables are
written by code, not by the model. The writer also gets a block of computed FACTS, and the gate blocks known overclaims (`overclaims` in `pipeline/lint.py`).

Free pipeline first, better model last:

    python main.py --fresh --type decision --pages 6 --anonymous "Topic" "CIIT 2027"     # free models only
    python main.py --step final --type decision --pages 6 "Topic"                        # optional: MODEL_FINAL edits the finished sections once
    python main.py --step latex --type decision --pages 6 --anonymous "Topic"            # paper.tex for Overleaf

Write the text in a chat instead (Claude, Grok, Gemini, ChatGPT; no API key needed):

    python main.py --step prepare --type decision --pages 6 "Topic" "CIIT 2027"    # writes out/chat/send_to_chat.md
    (upload that file to a new chat, save the whole answer as out/chat/answer.md)
    python main.py --step import --type decision --pages 6 "Topic" "CIIT 2027"     # checks the answer, then puts it into the paper
    python main.py --step ask --type decision --pages 6 "Topic" "CIIT 2027"        # the same through the API, one request (MODEL_SMART or --model provider:name)

`--improve` adds the present text and asks for a better version; `--full` sends every sheet in full. An answer with a wrong number, an unknown
citation or a missing section is not used: `out/chat/send_back.md` holds the corrections to paste into the same chat. `prepare` needs the sheets and `out/analysis.json` (steps extract and analyze).

`--fresh` saves the earlier text in `out/backups/`. `--keep introduction,discussion` (or `--keep all`) protects sections you edited yourself.
`python main.py --step restore --type decision --from 2026-12-23_205212 "Topic"` brings the prose of a backup back and computes the tables again.
`out/sentence_check.md` lists every sentence with a number or a citation that a second model could not confirm in the sources.
`--case-study` (or `CASE_STUDY=1` in `.env`) adds a case study with the published QUIC and TCP limits of `papers/limits/` (see its README.txt); it is off by default.
In an IEEE export a citation that is part of the sentence gets the name of the author: "Song et al. [1] rank ...".
The IEEE template folder is `templates/ieee` (class IEEEtran; Overleaf has it built in, upload `out/paper.tex` and `out/refs.bib`).
