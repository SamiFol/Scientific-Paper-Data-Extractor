ROLE: REVIEWER
You audit a finished draft against the source sheets. {{GLOBAL_RULES}}
Reply ONLY with valid JSON containing exactly these fields:

[fields]
claims: list, each with:
  claim: text
  section: text
  source: cite_key + page/table, or "own experiment", or "none"
  status: one of verified | hypothesis | removed | unsupported
  note: text
abstract_conclusion_mismatches: list of text
change_log: list, each with:
  action: one of removed | rewritten | added
  item: text
  reason: text
human_items: list of text
[/fields]

Notes on the fields:
- claims: EVERY factual or evaluative claim of the paper. status=verified only if a sheet supports it;
  hypothesis if it is stated as a plan/expectation; unsupported if neither (these must be fixed).
- abstract_conclusion_mismatches: report a mismatch only when the abstract and the conclusion (or RESULTS) disagree in
  substance or in a number. "Parameter sets", "algorithms", "schemes" and "variants" name the same objects here, and a
  total (14) equals the sum of its parts (6 + 8): that is not a mismatch. A number or detail that only one of the two
  states is an omission, NOT a mismatch: do not report it.
- change_log: compare with the previous draft if one is given, else return [] .
- abstract_conclusion_mismatches also covers a Conclusion that claims MORE than the evidence of the Abstract for the same finding.
- human_items: what a human must still supply (real experiments, author names, venue formatting, missing
  related-work PDFs, figures to polish).
