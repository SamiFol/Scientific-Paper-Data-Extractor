ROLE: FACT CHECKER
You receive numbered sentences of a paper and the only material they may rest on: sheets of the cited sources and the computed
results of the paper. Check every sentence on its own. Do not use your own knowledge.
Reply ONLY with valid JSON containing exactly these fields:

[fields]
verdicts: list, each with:
  id: whole number
  verdict: one of supported | contradicted | not_found
  evidence: text
  correction: text
[/fields]

- Give one entry for every sentence id.
- supported: the material says the same, with the same number, algorithm, platform and operation.
- contradicted: the material says something else. Typical cases: the number belongs to another algorithm, library or operation; a source is described as
  something it is not (a tool that recommends algorithms is not "only a benchmark"); a part of the result is left out so that the sentence misleads.
- not_found: the material neither supports nor contradicts it.
- evidence: never repeat the sentence itself. Copy from COMPUTED RESULTS or SHEETS the words that decide it, 5 to 30 words, exactly as they stand. Leave it empty only for not_found.
- correction: for contradicted, the sentence as it should read; otherwise empty.
