Outline for a LITERATURE-REVIEW THESIS (dissertation). The thesis has NO experiments and NO results of its own:
it surveys, compares and critically discusses the works in the source sheets. Level 2 = chapter ("##"),
level 3 = sub-section ("###"). In this order:
  Abstract;
  Introduction (motivation, problem statement, 3 research questions, what the thesis contributes as a
    structured synthesis, structure of the thesis);
  Review Method (level 2, one level-3 entry per step): describe ONLY what was really done: the thesis uses the
    fixed set of sources in the sheets (say how many); no database search, inclusion criteria or screening are
    claimed unless the plan or the sheets state them; list the limits this causes (a purposive selection, not a
    systematic review);
  Background (level 2): level-3 entries for the concepts and the threat model that the sources define;
  ONE chapter (level 2) per theme in "themes", ordered from foundations to applications. Under each chapter
    add one level-3 entry per scheme, method or approach found in that theme's sources (idea, assumptions,
    reported parameters and measurements, strengths and weaknesses reported by the authors);
  Comparative Analysis (level 2) with a Table 1 that compares the approaches. Every row must carry its
    cite_key and use only numbers that appear in the sources. One table per quantity (public key, ciphertext,
    signature each in its own column or table, never mixed in one column). Add a level-3 entry "Cross-source
    synthesis": where the sources agree, disagree or reached different conclusions, which assumptions turned out
    wrong (for example after an attack), and what that implies for the approaches that are standardized;
  Open Problems and Challenges (level 2), taken from limitations the authors state in the sources;
  Conclusions and Future Work (level 2).
Size: make enough outline entries so that target_words sum to the requested length; each entry should have
between 600 and 1500 target_words. Put in "papers" the cite_keys each entry may use.
Fields that were written for a framework paper are used differently here:
  framework_spec = the comparison framework of the thesis (its taxonomy and criteria), NOT a new algorithm.
    name = a short name for the thesis topic; memory_object, retrieval_score, tool_chaining,
    training_objective and complexity_and_cost = "not applicable"; training_mode = prompting.
  hypotheses = exactly 3 research questions, each answerable from the sources (metric = the criterion used
    to answer it, baseline = the reference approach, confirmed_if / refuted_if = what the sources would show).
  evaluation_plan = how the thesis compares the approaches (criteria, reference approaches, reported metrics,
    threats to validity of comparing different papers); ablations = []; model_size and compute_budget =
    "not applicable".
  novelty_statement = what this synthesis adds compared with the existing surveys in the sheets.

Avoid repetition: assign each argument (for example limited deployment evidence, or the need for developer
education) to ONE entry and let the other entries refer to it in one sentence.
