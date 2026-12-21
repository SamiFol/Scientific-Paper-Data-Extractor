from pipeline import lint
SHEET = {"cite_key": "[Yao et al., 2023]", "results": [{"value": "71"}]}


def run(body, **kw):
    md = "# T\n\n## Intro\n\n" + body + "\n\n## References\n\n- [Yao et al., 2023] Yao.\n"
    return lint.lint(md, [SHEET], kw.pop("t", "position"), **kw)


def test_placeholder():
    assert run("Fill [TODO: x].")[lint.PLACEHOLDERS]


def test_unknown_citation():
    assert run("See [Nobody et al., 2020].")[lint.UNKNOWN_CITES] == ["[Nobody et al., 2020]"]


def test_cited_number_must_match_cited_source():
    assert not run("It reaches 71% [Yao et al., 2023].")[lint.CITED_NUMBERS]
    assert run("It reaches 93% [Yao et al., 2023].")[lint.CITED_NUMBERS]


def test_results_json_allows_number():
    assert run("We measured 12.5 EM.")[lint.UNTRACED]
    assert not run("We measured 12.5 EM.", results_text='{"em": 12.5}')[lint.UNTRACED]


def test_own_claims_blocked_unless_hedged():
    assert run("Our experiments show gains.")[lint.OWN_CLAIMS]
    assert not run("Our experiments would show gains if tested.")[lint.OWN_CLAIMS]


def test_long_abstract_is_advisory():
    md = "# T\n\n## Abstract\n\n" + "word " * 260 + "\n\n## Intro\n\nok.\n"
    r = lint.lint(md, [SHEET], "position")
    assert r[lint.ABSTRACT_LONG] and lint.ABSTRACT_LONG not in lint.BLOCKING


def test_page_reference_is_not_a_cited_number():
    assert not run("It reaches 71% [Yao et al., 2023] (p. 48).")[lint.CITED_NUMBERS]
    assert not run("See [Yao et al., 2023] (pp. 12-14).")[lint.CITED_NUMBERS]
    assert run("It reaches 93% [Yao et al., 2023] (p. 48).")[lint.CITED_NUMBERS]


def test_page_reference_does_not_split_sentence():
    body = "A is 71% [Yao et al., 2023] (p. 26), while B is 93% [Yao et al., 2023] (p. 53)."
    assert len(lint.units(body)) == 1


SHEETS_T = [{"cite_key": "[Chhetri et al., 2025]",
             "claims_table": [{"claim": "ML-DSA-44 public key 1,312 signature 2,420 ML-DSA-65 public key 1,952 signature 3,293"}]}]


def run_table(rows):
    md = "# T\n\n## Cmp\n\n| Algorithm | PK |\n|---|---|\n" + rows + "\n\nSee [Chhetri et al., 2025].\n\n## References\n\n- [Chhetri et al., 2025] C.\n"
    return lint.lint(md, SHEETS_T, "thesis")


def test_table_row_number_must_stand_next_to_its_label():
    assert not run_table("| ML-DSA-65 | 1,952 |")[lint.TABLE_MISMATCH]
    bad = run_table("| ML-DSA-65 | 1,312 |")[lint.TABLE_MISMATCH]
    assert bad and "ML-DSA-65" in bad[0]


def test_table_row_with_unknown_label_is_only_reported():
    r = run_table("| Falcon-512 | 897 |")
    assert not r[lint.TABLE_MISMATCH] and r[lint.TABLE_UNVERIFIED]


def test_math_brackets_are_not_citations():
    r = run("The code [6960, 5413] has long keys.")
    assert not r[lint.UNKNOWN_CITES]


def test_term_watch_flags_known_wording_errors():
    from pipeline.lint import term_watch
    hits = term_watch("The ML-WE problem and Enc/Sign times; a systematic review; 3x faster.")
    assert len(hits) == 4
    assert term_watch("MLWE, encapsulation, signing.") == []


def test_standard_names_are_not_numbers_and_row_checked_at_every_label_mention():
    from pipeline.lint import lint, table_checks
    fise = [{"cite_key": "NIST, 2024"}]
    r = lint("## A\nFIPS 203, FIPS 204 and SP 800-57 apply [NIST, 2024].\n", fise, "thesis")
    assert not r["Cited numbers not found in the cited source"]
    src = {"NIST, 2024": ["ML-KEM-512 (security category 1) ML-KEM-768 (security category 3)"]}
    look = lambda label, keys: ["Table 3 ML-KEM-512 800 1632 768 32"]
    bad, _ = table_checks("| ML-KEM-512 | 800 | [NIST, 2024] |\n", src, lookup=look)
    assert not bad


def test_negated_systematic_review_is_not_flagged():
    from pipeline.lint import term_watch
    assert term_watch("It is not a systematic literature review.") == []
    assert term_watch("No systematic search was run.") == []


def test_term_watch_speed_ratio_and_source_systematic_review():
    from pipeline.lint import term_watch
    assert term_watch("ML-KEM executes approximately three times faster than X25519.")
    assert term_watch("Their systematic review of 25 studies shows gaps.") == []
    assert term_watch("This thesis is a systematic literature review of PQC.")
