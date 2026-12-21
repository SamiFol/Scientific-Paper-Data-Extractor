Title: {{TITLE}}
Topic: {{TOPIC}}
Paper type: {{PAPER_TYPE}}
Allowed cite_keys: {{CITE_KEYS}}

PLAN (author's own plan, verbatim; numbers here may be used and cited as 'plan'):
{{PLAN}}

RESULTS (out/results.json, produced by experiment/analyze.py; the ONLY source of our own numbers;
cite them as 'results.json' and copy values exactly):
{{RESULTS}}

PROJECT STATUS:
{{STATUS}}

Global analysis (single source of truth for names/definitions):
{{ANALYSIS}}

Source sheets for this section:
{{SHEETS}}

Retrieved passages (RAG): verbatim text from the source PDFs that best matches this section, each line
starting with the cite_key and the page. Prefer them for definitions, specific facts and numbers.
A number may be used only if it appears in these passages, in the sheets, in the plan or in results.json,
and it must carry the cite_key of the paper it came from (you may add the page after it as "(p. 5)").
If the passages do not support a statement, leave the statement out.
{{EXCERPTS}}

Openings already used in earlier sections (do NOT imitate them):
{{OPENINGS}}
End of the previous section (continuity only):
{{PREVIOUS_END}}

WRITE section {{INDEX}}: "{{SECTION_TITLE}}"
Goal: {{GOAL}}
Key points: {{KEY_POINTS}}
Length: about {{TARGET}} words (at least {{MIN_WORDS}}).
{{EXTRAS}}
Start directly with '{{HEAD}}'. Do not repeat earlier sections.