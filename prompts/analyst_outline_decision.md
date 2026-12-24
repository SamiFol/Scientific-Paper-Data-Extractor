Outline for a SHORT CONFERENCE PAPER (IEEE two-column, about 6 pages) that combines a compact review of the fixed
set of sources with ONE own contribution: a decision model (constraint-first selection of post-quantum algorithms) and
its computed scenario-grid evaluation. The code writes the sections "Review Method", "Decision Model" and "Evaluation"
and the tables of "Comparative Analysis" from the source tables and from out/results.json; you only plan them.
Use level 2 ("##") only, no level-3 entries. In this order, with these exact titles:
  Abstract (target_words 0);
  Introduction (about 330 words): the practical problem (an engineer must choose among post-quantum algorithms under
    constraints), the gap the sources leave (they describe algorithms and adoption, not constraint-driven selection),
    exactly 2 research questions, both answered by the computed Evaluation tables (for example: how much does the
    choice of rule or the FIPS requirement change the selected algorithm; which algorithms are never selected), the
    contribution in one paragraph (a compact review + a decision model evaluated on a scenario grid computed from the
    main performance table, which is measured for this paper or reported by one source, as RESULTS say + a handshake extension (KEM and signature, chain depth) + a case study with published protocol limits when RESULTS contain "protocol_limits" + a comparison with further performance tables, including
    measurements made for this paper with liboqs when the results contain them), and the structure of the paper, which names sections by title and never by number;
  Background and Related Work (about 280 words): the quantum threat, the algorithm families and their status as the
    sources state it, notable breaks as the sources report them, existing adoption studies and tools named in the sources;
  Review Method (target_words 0, written by the code);
  Comparative Analysis (about 250 words of prose; the code inserts the two tables): what the reported performance
    table shows, what it does not (hardware not stated, different operations), where sources disagree;
  Decision Model (target_words 0, written by the code);
  Evaluation (target_words 0, written by the code);
  Discussion and Limitations (about 300 words, no more: the evaluation tables need the space): what the computed findings mean for a practitioner, threats to
    validity (one main source table, perturbation instead of measurement, illustrative budgets, no real deployment, and the run-to-run difference of the measurements made for this paper, taken from RESULTS "repeat_max_rel_diff_pct_max"), and what
    would be needed to extend this work;
  Conclusion (about 150 words).
The sum of target_words over the sections you plan must be about 50 percent of the requested length, because the code
sections and the tables take the rest. Put in "papers" the cite_keys each entry may use.
Fields written for a framework paper are used differently here:
  framework_spec = the decision model, in these exact words for the inputs: "a minimum NIST security level, a byte
    budget (public key plus ciphertext or signature), a time budget for the two operations done on every use
    (encapsulation plus decapsulation, or signing plus verification) and an optional requirement that a FIPS
    standard exists among the reviewed sources"; rule = "among the feasible algorithms, the smallest bytes, then the
    smaller operation time"; output = the chosen algorithm. name = a short descriptive name for the decision model.
    memory_object, retrieval_score, tool_chaining, training_objective and complexity_and_cost = "not applicable";
    training_mode = "prompting". The model does NOT use memory, energy or side-channel data: never list them as inputs.
  hypotheses = [] (an empty list). The paper states no hypotheses, no H1/H2 labels and no plan to evaluate anything
    that the code does not compute.
  evaluation_plan = the scenario grid, the perturbation of the timings and the example profiles, as the code runs them;
    ablations = []; model_size and compute_budget = "not applicable".
  novelty_statement = what the decision model adds compared with the surveys and tools named in the sheets, stated
    modestly: it is a transparent selection procedure applied to reported figures, not a validated engineering framework;
    if the sheets do not show that no such model exists, say that the claim is limited to the reviewed sources.
Avoid repetition: assign each argument to ONE entry and let the other entries refer to it in one sentence.
