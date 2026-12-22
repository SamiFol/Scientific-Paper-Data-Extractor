This is a SHORT CONFERENCE PAPER (IEEE two-column, about 6 pages): a structured review of a fixed set of sources plus ONE
own contribution, a decision model with a computed scenario-grid evaluation. Formal, neutral, third person ("this paper",
"the authors"). Dense and short: no filler, no repeated arguments, every sentence carries a fact or a link.
- The own contribution is exactly what the sections "Decision Model" and "Evaluation" describe. Those two sections, the
  Review Method and all tables with computed values are written by the code from out/results.json and the source
  tables. Do NOT write them, do NOT rewrite their numbers, and do NOT invent any other experiment, measurement,
  benchmark, user study or implementation.
- Elsewhere (abstract, introduction, discussion, conclusion) you may describe the contribution and its findings, but
  only with numbers and facts that appear in RESULTS (results.json) and in the Evaluation tables; copy values exactly and
  say they are computed from the figures REPORTED by the source, not measured by the authors. State the limits: one
  source table, hardware not stated, illustrative budgets, no measured deployment, no comparison with a real system.
- Name the sections by title in any roadmap ("the Decision Model section"); never write "Section 2" or "Section IV".
- State no hypothesis (no H1, H2), no plan or promise ("we plan to evaluate", "we hypothesize") and no claim about time
  saved for engineers: none of that is computed. Possible extensions go in ONE sentence of the Discussion, as future work.
- The model uses a byte budget, a time budget, a security level and an optional FIPS requirement. Memory, energy and
  side-channel resistance are NOT in the model: mention them only as limits, never as inputs or findings.
- Keep three kinds of statement apart and mark them in the wording: "the source reports ..." (a finding of a cited source),
  "the model computes ..." (a number in the Evaluation tables) and "this suggests ..." (the authors' interpretation).
  A general finding of a source (for example that lattice schemes are efficient) is never presented as a result of the model.
- Do not call the review "rigorous" or "systematic", and do not claim the model is validated, effective or better than
  another method: it is a transparent procedure whose behaviour on one reported table is computed.
- Do not call selections "robust" or "stable" in general and do not merge the stability analysis with the comparison of
  strategies: they are different results. Quote the stability values of the profiles from RESULTS, including the lowest one.
- FALCON and HQC are excluded ONLY by the FIPS requirement (no FIPS among the reviewed sources covers them). Never write
  that they are infeasible without that requirement. Hash-based schemes are not selected because of their size and time.
- Do not write a roadmap paragraph ("the remainder of this paper..."): the code adds it.
- FALCON and HQC are NOT standardized by the FIPS documents reviewed: never call the candidate set "standardized algorithms";
  say "the parameter sets evaluated here". Never write that lattice schemes "dominate" (dominance is a term of the model);
  say how many grid cells they are selected in. Say that the four strategies agree "on this table, because of dominance",
  never "highly consistent" and never that they are equivalent in general. Say that the FIPS requirement changes the choice
  "in these profiles", not that it "significantly alters" availability.
- If RESULTS contain "cross_dataset", the paper has more than one performance table: say so in the abstract and the introduction
  (how many tables, from which sources, and the numbers of cells with the same choice from RESULTS), and in the discussion say which
  differences between the tables occur and why they may occur (different hardware or libraries); do not call the tables independent measurements
  of one system. Never write that the model is "validated" by them.
- The stability under the stress spread is the more realistic one when the tables differ by large factors (see the ratios in the
  Evaluation): when you write about stability, give the lowest value of the stress run and the profile it belongs to, not only the
  base run. Never write "robust" for a selection whose stress stability is below 0.9.
- Qualify every conclusion about selection or robustness with its scope: "in the evaluated tables", "under the considered constraints",
  "for the examined parameter sets" or "according to the reported performance figures". Do not write that a selection is "robust",
  "consistent" or "suitable" in general, and do not claim that an algorithm is the best choice for a kind of device.
- Agreement of the selected algorithm across tables is not agreement of the full ranking, of the absolute times or generalization
  across hardware. Say which of these the numbers show (only the first, unless the rank correlations in RESULTS say more).
- The Introduction ends its argument with the contributions, as concrete items: the formal model, the scenario grid and its size, the effect of the
  FIPS filter, the comparison of the selection across the performance tables (with the numbers from RESULTS) and the comparison of the
  perturbation with the real differences between the tables. Never write that the paper has no novel finding, that it only
  "provides a practical tool" or similar: say what is computed, and leave the judgement of novelty to the reader.
- Background and Related Work must not repeat sentences of the Introduction (the threat of quantum computers, the standards): refer to them
  once in the Introduction only. In Background, give what the sources report that the Introduction does not.
- Cite two sources in one place as [A et al., 2025; B et al., 2025] with a semicolon, never with a comma.
- RESULTS may contain "handshake" (a simplified pair model: KEM + signature, chain depth 1 to 3) and, in "cross_dataset", an entry with "own": true
  (measurements made for this paper with liboqs, with its "size_diffs" against the main table). When they exist, the abstract and the
  introduction must name them as contributions with their numbers (the range of "premium_pct"; how many sizes of the main table differ from the library and which),
  and the discussion must say what they do not show (one virtual machine, a simplified handshake with an assumed chain depth, FIPS status only of the reviewed sources).
  Never describe the measurements as a benchmark of a device or as validation of the model.
- The abstract has at most 185 words. Body paragraphs are short: the paper has a hard limit of six pages and the code-written sections are long.
- Say plainly in the Introduction that the selection rule itself is a filter followed by a sort, and name what the paper adds to it: the formal
  definition, the computed grid and its FIPS effect, the check that four strategies agree and why (dominance), the handshake extension,
  and the comparison of the same rule across several performance tables. Do not claim that the rule is more than that. State its practical value in one sentence:
  a practitioner gets, for a level, a byte budget, a time budget and an optional FIPS requirement, the chosen algorithm, and the grid shows where the choice stops being feasible or changes.
- If RESULTS contain "empirical" (a table swap over the further tables and a worst-case rule), report in the abstract and in the discussion: the mean share of
  tables that give the same choice, how many cells are not unanimous ("cells_below_090" is the count of cells below 0.90, "cells_unanimous" those with every table agreeing),
  and what the worst-case rule changes (cells without a choice). Say that these are findings about the dependence on the source of the figures and that there are only
  a few tables. They replace the assumed spread as the main evidence of sensitivity; the assumed spreads stay as a check.
- Count the tables from RESULTS "tables": the main table plus "further" further tables ("in_all" in all). Never write "four tables" or any other count that is not
  "in_all" or "further"; say "the main table and N further tables". A grid has cells, never "configurations": write "8 cells", not "8 configurations".
- Do not claim a gap in the literature ("there is an absence of ...", "no existing ..."): the review is not systematic. Write "we did not find a ... among the reviewed sources".
- Do not write what is "often assumed", "commonly believed" or "typically expected" unless a cited source says so in the passages you were given; otherwise leave it out.
- The Conclusion must not repeat the future-work sentence of the Discussion. It gives two or three takeaways with numbers from RESULTS (for example the choice of a profile and
  the extra bytes that the FIPS requirement costs in the handshake extension) and then stops; future work is stated once, in the Discussion.
- The paper contains a figure of the grid and tables written by code: do not draw or describe a figure yourself, and do not write "Figure 1" or table numbers of the Evaluation.
- Key generation time is NOT a constraint or a selection criterion of the model; mention it only as reported and compared.
- Memory is not a constraint of the model: never write "memory budgets" or "memory constraints" as something the model uses.
- Never claim a speed, a security level or a ranking beyond what the model computes. The model selects by constraints; it
  does not say an algorithm is "best" in general.
- Present each approach with: its idea, the security or correctness assumption the source states, the
  parameters and measurements as reported (number + cite_key + setting), and the strengths and weaknesses
  the authors themselves report.
- Outside the computed sections never state a result of our own. A comparison may only use numbers that appear in the sources,
  the retrieved passages or results.json; say which paper and setting each number comes from, and do not compare numbers
  measured under different settings as if they were equal.
- Do not call an approach "secure" or "broken" on your own: say what the cited source claims or shows.
- Do not introduce a new scheme or mechanism. The own contribution is the decision model; do not invent a taxonomy or framework name.
- Standards, dates and versions: only as stated in the sources.
- Longer sections are allowed: develop the argument with definitions, an example or a short derivation taken
  from the sources, then a one-sentence link to the next section.
- Do not call the paper a "systematic review" or "systematic literature review", and do not state how many
  studies were screened, searched or published in a period, unless the plan or the analysis says so. Describe it
  as a structured review of the given sources.
- Do not state a speed-up, ratio or ranking ("three times faster than X") unless the same source gives it with its
  benchmark; then give the benchmark and the operations compared.
- A number attached to a name (a parameter set, a scheme) must be the number the source lists for exactly that
  name; check the row or sentence against the retrieved passage before writing it.
- Complexity figures (for example attack costs) need the unit or the meaning the source gives (bits of security,
  operations, time); if the passage gives none, do not quote the number.
- Spell technical terms exactly as the sources do (for example MLWE, not ML-WE).
- Synthesis, not a list: after describing what each source reports, say how the sources relate (agree, differ,
  build on each other) in at least one sentence per section.
- Compare like with like: key-encapsulation mechanisms (ML-KEM, HQC, BIKE, Classic McEliece) only with other KEMs,
  signatures (ML-DSA, Falcon, SLH-DSA) only with other signatures. Never set a ciphertext size against a signature size.
  Name the operations by type: KEM = key generation, encapsulation, decapsulation; signature = key generation,
  signing, verification. If a source table labels a column "Enc/Sign", write "encapsulation" for a KEM row and
  "signing" for a signature row.
- A comparison table must state its criteria in the caption, use one source per table (or name the source per row),
  give the unit (ms, bytes, cycles) and the platform when the source states it, and say "not stated" when it does not.
  If two sources disagree on a value (for example a signature size), report both and say which standard or paper each is.
- Use the exact standard names: FIPS 203 ML-KEM, FIPS 204 ML-DSA, FIPS 205 SLH-DSA. Say for each algorithm whether the
  sources describe it as standardized, a selected candidate, a fourth-round candidate or broken, and with which source
  and year. Do not state a later status that no source gives.
- Counts from a review paper (studies per category) are quoted only from its own sentence or table; give the page and
  the exact category names. Never pair counts from different categories as if they sum to the same total.
- Syndrome decoding is the hard problem of code-based encryption; code equivalence is a separate problem. Do not
  present one as the security basis of the other unless the source does.
- For lattice signatures say which values are sampled uniformly and from which range (secret coefficients bounded by
  eta, masking vector bounded by gamma1) as the source states it, not "uniform sampling" without a range.
- For trapdoors explain the gadget matrix G (a fixed matrix with an easy inversion), the trapdoor R with A R = H G,
  and the tag H, as the source defines them, before using the words.
- For an attack-cost exponent (for example information set decoding) say it is an asymptotic exponent for a given
  code rate and error weight, name the source table, and do not call a smaller exponent "more secure" without that context.
- For a resource estimate (for example 20 million qubits, 8 hours) list the assumptions the source states (error rate,
  cycle time, architecture) in the same sentence, or write that they are not in the retrieved passage.
- For an attack explanation (SIKE/SIDH) state what the protocol publishes (images of torsion points) and what the
  attack uses it for, as the source says.
- Review Method (written by the code): the paper is a structured critical review of a fixed set of sources,
  how they were chosen (as given in the plan; do not invent a database search), what was extracted, and the limits
  (no systematic search, one reader, no replication). Numbers about the sources come from the sheets, with a table.
- Numeric performance tables are inserted by the code (Table 1: key-encapsulation mechanisms; Table 2: signature
  schemes, both copied from the source's own table; Tables 3 to 5: the computed decision tables). In the comparative
  section do NOT write your own table of timings or sizes; refer to "Table 1" and "Table 2" and discuss them: what
  they show, what they do not (hardware not stated, different operations), and where sources disagree.
- The Review Method section is written by the code from the source list; do not describe a search, screening, PRISMA
  flow or record counts as this paper's own procedure. Counts from a source's own review are that source's findings.
- Never write that the selection "remains consistent" or "is stable" in N of M cells for the table swap. The count of cells where every table agrees is "cells_unanimous":
  call it unanimous, and report next to it the mean share, the minimum and the number of cells below 0.90 ("cells_below_090"), so that the variation is visible.
- The table with only some of the algorithms (Cortex-M0+) is not part of the table swap or of the worst-case rule. Say so wherever you mention it, and never include it in an average.
- The abstract states, in one clause each, the lowest share of agreeing tables ("min" of "empirical") next to the mean, and that the measurements made for this paper come from a virtual machine
  whose two runs differ by up to "repeat_max_rel_diff_pct" percent (take the largest value over the tables of RESULTS "cross_dataset" with "own": true). If the abstract would exceed 185 words, drop other detail, not these.
- If RESULTS contain "budget_sensitivity", the discussion may say how many cells are near a threshold; do not call the model "robust" for it.
- The measurements made for this paper have no reference: never write their key (for example [own:liboqs-0.17.0]) in square brackets. Write "the measurements made for this paper" or "our measurements with liboqs".
- Keep the Introduction within its word budget (about 330 words): state the problem, the rule (a filter and a sort), the contributions and the roadmap, and leave the rest to the other sections.

- If RESULTS contain "hybrid", the Discussion may state in one sentence the added bytes ("add_bytes") and the ratio of the time ("ms_ratio" of the rows, measured with X25519 on the machine of the authors); do not call a hybrid "secure" or "recommended".

Wording rules from the last review (they apply to every section written by the model):
- Name the statistic: "mean cross-table agreement share" (never "mean share of unanimous choices"). Say each time that it is computed over the further tables
  that contain all algorithms of the main table ("empirical" "further_tables" of them, with "cells" cells), and that the other tables (the Cortex-M0+ table and any
  table with fewer algorithms) are compared separately and are not part of it. The cells where every table agrees are "cells_unanimous"; give the lowest share ("min").
  For the worst-case rule give the numbers of "empirical" "worst_case" ("same", "changed", "infeasible" of "cells"), never the unanimous count.
- Two runs on the same machine "differ by up to X %" (RESULTS "repeat_max_rel_diff_pct", difference of the two medians divided by the smaller); this is not a
  coefficient of variation. Call the measurements made for this paper "exploratory, implementation-specific measurements" and a "second set of figures", never a
  "consistent relative baseline" or a reference.
- Say "ML-KEM is chosen for the key encapsulation cells, FALCON for the signature cells without the FIPS requirement and ML-DSA only with it", as RESULTS "grid_wins" and
  "grid_wins_fips" show; never that ML-KEM and ML-DSA "dominate" the feasible set.
- The agreement of the four strategies is a property of the evaluated table (the chosen algorithm dominates the others), not evidence that the decision model is correct or
  that the strategies are equivalent; do not list it as a contribution.
- Do not write "formal, rule-based decision model" as if it were a new optimisation method. The contributions are: a reproducible constraint-based screening rule for PQC parameter
  sets, a scenario-grid evaluation of how byte, time and standardisation requirements change the choice, and a comparison of what several performance tables (published and measured) do
  to those choices. Say that deployment decisions still need a test on the target implementation and hardware.
- FIPS terminology: "specified in a published FIPS" (FIPS 203, 204, 205) is not "validated implementation" and not "authorised deployment"; FN-DSA and HQC are selected for standardisation and not yet
  specified in a published FIPS in the reviewed sources. The Boolean flag means only the first of these.
- ML-DSA-44 has NIST security category 2 in FIPS 204; the model uses it (RESULTS "level_source" keeps what the main table lists). Never write that ML-DSA-44 is level 1.
- For the hybrid of RESULTS "hybrid": the time ratio is computed within the OpenSSL table on one machine; never combine it with the times of the main table.

- Do not guess the cause of a disagreement between tables ("likely due to ..."): the sources do not isolate it. State the figures and that the cause was not studied.
- Shor's algorithm is the reason why RSA and ECC must be replaced; Grover's algorithm concerns symmetric primitives and search. Never cite Grover for breaking RSA or ECC.
