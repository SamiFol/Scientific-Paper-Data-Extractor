"""Constraint-first selection of post-quantum algorithms: a scenario-grid experiment computed by code.

Input: the performance table of one source (found in the PDFs by pipeline.method.find_perf_table). Every number the
experiment uses is a figure REPORTED by that source; nothing is measured here and nothing comes from a model.
Output: out/results.json (the only place the paper's own numbers come from) and Markdown sections built from it.

Model. A deployment states hard constraints: a minimum NIST security level, a byte budget for what is sent, a time
budget for the two operations done on every use, and optionally 'a FIPS standard exists among the reviewed
sources'. An algorithm is feasible when it meets all of them. Among feasible algorithms the rule picks the smallest
bytes (tie: smallest operation time). Key encapsulation mechanisms (KEM) and signatures are never mixed.
  bytes  = public key + (ciphertext | signature)
  op_ms  = encapsulation + decapsulation (KEM) | signing + verification (signature)
  keygen = key generation time, kept separate
Because the source does not state the hardware, timings are perturbed: each of the three times of each algorithm is
multiplied by an independent log-uniform factor in [1/F, F] (default F = 2), bytes stay exact, and the share of
draws that give the same choice is reported as 'stability'. Draws use a fixed seed, so the output is reproducible.
"""
import json
import math
import random
from itertools import product

KEM_PREFIX = ("ML-KEM", "HQC")
FIPS_OF = {"ML-KEM": "203", "ML-DSA": "204", "SLH-DSA": "205"}      # FIPS number per family (family names are in the standards' titles)
LEVELS = (1, 3, 5)
BYTES_GRID = (1000, 2000, 3000, 5000, 10000, 20000, 40000)
MS_GRID = (0.1, 0.5, 1, 5, 20, 100, 1000)
# Illustrative budgets chosen by the author of the paper. They are NOT measured deployments.
PROFILES = (
    ("Constrained device", 1, 3000, 5),
    ("Web handshake", 3, 5000, 1),
    ("High assurance", 5, 10000, 20),
    ("Bandwidth-rich server", 3, 40000, 100),
)
DRAWS, SPREAD, STRESS, SEED = 1000, 2.0, 10.0, 20270110


def _num(s):
    return float(str(s).replace(",", ""))


def algorithms(rows, fips_present=()):
    """rows: tuples (name, level, keygen, op1, op2, pk, size) as parsed from the source table (strings)."""
    out = []
    for name, lv, kg, o1, o2, pk, size in rows:
        fam = "SLH-DSA" if name.startswith("SLH-DSA") else "ML-KEM" if name.startswith("ML-KEM") else \
              "ML-DSA" if name.startswith("ML-DSA") else "FALCON" if name.startswith("FALCON") else "HQC"
        out.append({"name": name, "family": fam, "kind": "KEM" if name.startswith(KEM_PREFIX) else "SIG",
                    "level": int(lv), "keygen_ms": _num(kg), "op1_ms": _num(o1), "op2_ms": _num(o2),
                    "pk_bytes": int(_num(pk)), "size_bytes": int(_num(size)),
                    "bytes": int(_num(pk)) + int(_num(size)), "op_ms": round(_num(o1) + _num(o2), 6),
                    "fips": FIPS_OF.get(fam) if FIPS_OF.get(fam) in fips_present else None})
    return out


def feasible(algs, kind, level, max_bytes, max_ms, need_fips=False):
    return [a for a in algs if a["kind"] == kind and a["level"] >= level and a["bytes"] <= max_bytes
            and a["op_ms"] <= max_ms and (a["fips"] or not need_fips)]


def _r3(x):
    return None if x is None else round(x, 3)


STRATEGIES = ("bytes-first", "time-first", "weighted-sum", "TOPSIS")


def _norm01(vals):
    lo, hi = min(vals), max(vals)
    return [0.0 if hi == lo else (v - lo) / (hi - lo) for v in vals]


def pick(cands, strategy="bytes-first"):
    """Choose among feasible algorithms. bytes-first: smallest bytes, then smaller operation time (the paper's rule).
    time-first: the reverse priority. weighted-sum: equal weights on min-max normalised bytes and operation time.
    TOPSIS: closeness to the ideal point, equal weights, vector normalisation. Ties: bytes, then name."""
    if not cands:
        return None
    if strategy == "bytes-first":
        return min(cands, key=lambda a: (a["bytes"], a["op_ms"], a["name"]))["name"]
    if strategy == "time-first":
        return min(cands, key=lambda a: (a["op_ms"], a["bytes"], a["name"]))["name"]
    b, t = [a["bytes"] for a in cands], [a["op_ms"] for a in cands]
    if strategy == "weighted-sum":
        score = [0.5 * x + 0.5 * y for x, y in zip(_norm01(b), _norm01(t))]
        return min(zip(score, [a["bytes"] for a in cands], [a["name"] for a in cands]))[2]
    if strategy == "TOPSIS":
        nb, nt = math.sqrt(sum(x * x for x in b)), math.sqrt(sum(x * x for x in t))
        v = [(x / nb * 0.5, y / nt * 0.5) for x, y in zip(b, t)]
        ib, it = min(x for x, _ in v), min(y for _, y in v)
        wb, wt = max(x for x, _ in v), max(y for _, y in v)
        close = []
        for (x, y), a in zip(v, cands):
            dp, dm = math.hypot(x - ib, y - it), math.hypot(x - wb, y - wt)
            close.append((-(dm / (dp + dm)) if dp + dm else 0.0, a["bytes"], a["name"]))
        return min(close)[2]
    raise ValueError(f"unknown strategy {strategy}")


def pareto(algs, kind, level):
    """Algorithms of this kind with level >= `level` that no other one beats on bytes, op_ms and keygen at once."""
    pool = [a for a in algs if a["kind"] == kind and a["level"] >= level]
    key = lambda a: (a["bytes"], a["op_ms"], a["keygen_ms"])
    return sorted((a["name"] for a in pool if not any(
        all(x <= y for x, y in zip(key(b), key(a))) and key(b) != key(a) for b in pool)), key=lambda n: n)


def _draws(algs, n, spread, seed, dist="loguniform"):
    """dist loguniform: factor = exp(U(log 1/F, log F)); uniform: factor = U(1/F, F)."""
    rng = random.Random(seed)
    lo = math.log(1 / spread)
    hi = math.log(spread)
    out = []
    for _ in range(n):
        d = {}
        for a in algs:
            f = [math.exp(rng.uniform(lo, hi)) if dist == "loguniform" else rng.uniform(1 / spread, spread) for _ in range(3)]
            d[a["name"]] = (a["keygen_ms"] * f[0], (a["op1_ms"] * f[1]) + (a["op2_ms"] * f[2]))
        out.append(d)
    return out


def stability(algs, draws, kind, level, max_bytes, max_ms, need_fips, chosen):
    """Share of draws in which the same algorithm is chosen. A cell with no feasible algorithm has no choice to keep,
    so it has no stability value (None); counting it as stable would inflate the table."""
    if chosen is None:
        return None
    same = 0
    for d in draws:
        pert = [dict(a, op_ms=d[a["name"]][1], keygen_ms=d[a["name"]][0]) for a in algs]
        same += pick(feasible(pert, kind, level, max_bytes, max_ms, need_fips)) == chosen
    return same / len(draws)


def thresholds(algs):
    """Per kind and level: the smallest bytes, the smallest op_ms and the smallest keygen any algorithm reaches."""
    out = {}
    for kind, lv in product(("KEM", "SIG"), LEVELS):
        pool = [a for a in algs if a["kind"] == kind and a["level"] >= lv]
        if pool:
            lo = lambda f: min(pool, key=lambda a: (a[f], a["name"]))
            out[f"{kind}-L{lv}"] = {f: {"algorithm": lo(f)["name"], "value": lo(f)[f]} for f in ("bytes", "op_ms", "keygen_ms")}
    return out


def run_experiment(algs, draws=DRAWS, spread=SPREAD, seed=SEED, source=None, stress=STRESS):
    dr, dr_stress = _draws(algs, draws, spread, seed), _draws(algs, draws, stress, seed + 1)
    dr_uni = _draws(algs, draws, spread, seed + 2, "uniform")
    wins, wins_fips, grid, empty = {}, {}, [], 0
    agree = {k: 0 for k in STRATEGIES[1:]}
    agree_f, feas_f = {k: 0 for k in STRATEGIES[1:]}, 0
    dom, dom_f = 0, 0
    wins_strat = {k: {} for k in STRATEGIES}
    eff = {"feasible_without_fips": 0, "choice_changed": 0, "became_infeasible": 0, "choice_same": 0}
    for kind, lv, b, t in product(("KEM", "SIG"), LEVELS, BYTES_GRID, MS_GRID):
        c = pick(feasible(algs, kind, lv, b, t))
        cf = pick(feasible(algs, kind, lv, b, t, True))
        cands = feasible(algs, kind, lv, b, t)
        by = {k: pick(cands, k) for k in STRATEGIES}
        grid.append({"kind": kind, "level": lv, "max_bytes": b, "max_ms": t, "choice": c, "choice_fips": cf,
                     **{f"choice_{k}": v for k, v in by.items() if k != "bytes-first"}})
        if c:
            top = next(a for a in cands if a["name"] == c)
            dom += all(top["bytes"] <= a["bytes"] and top["op_ms"] <= a["op_ms"] for a in cands)
        if cf:
            candsf, feas_f = feasible(algs, kind, lv, b, t, True), feas_f + 1
            topf = next(a for a in candsf if a["name"] == cf)
            dom_f += all(topf["bytes"] <= a["bytes"] and topf["op_ms"] <= a["op_ms"] for a in candsf)
            for k in STRATEGIES[1:]:
                agree_f[k] += pick(candsf, k) == cf
        if c:
            for k in STRATEGIES:
                wins_strat[k][by[k]] = wins_strat[k].get(by[k], 0) + 1
                if k != "bytes-first":
                    agree[k] += by[k] == c
        wins[c or "none"] = wins.get(c or "none", 0) + 1
        wins_fips[cf or "none"] = wins_fips.get(cf or "none", 0) + 1
        empty += c is None
        if c:
            eff["feasible_without_fips"] += 1
            eff["became_infeasible" if cf is None else "choice_same" if cf == c else "choice_changed"] += 1
    profiles = []
    for name, lv, b, t in PROFILES:
        for kind in ("KEM", "SIG"):
            for fips in (False, True):
                cands = feasible(algs, kind, lv, b, t, fips)
                c = pick(cands)
                profiles.append({"profile": name, "kind": kind, "level": lv, "max_bytes": b, "max_ms": t,
                                 "need_fips": fips, "feasible": sorted(a["name"] for a in cands), "choice": c,
                                 "stability": _r3(stability(algs, dr, kind, lv, b, t, fips, c)),
                                 "stability_stress": _r3(stability(algs, dr_stress, kind, lv, b, t, fips, c)),
                                 "stability_uniform": _r3(stability(algs, dr_uni, kind, lv, b, t, fips, c)),
                                 "strategy_choices": {k: pick(cands, k) for k in STRATEGIES}})
    names = [a["name"] for a in algs]
    strategies = {"cells_feasible": eff["feasible_without_fips"], "agree_with_bytes_first": agree,
                  "differ_from_bytes_first": {k: eff["feasible_without_fips"] - v for k, v in agree.items()},
                  "cells_feasible_fips": feas_f,
                  "choice_dominates_all": dom, "choice_dominates_all_fips": dom_f,
                  "differ_from_bytes_first_fips": {k: feas_f - v for k, v in agree_f.items()},
                  "selections": {k: dict(sorted(v.items())) for k, v in wins_strat.items()}}
    return {"kind": "decision_analysis", "source": source or {}, "seed": seed, "draws": draws, "spread_factor": spread,
            "stress_factor": stress, "stability_se_max": round(0.5 / math.sqrt(draws), 3), "strategies": strategies,
            "algorithms": algs, "thresholds": thresholds(algs),
            "pareto": {f"{k}-L{lv}": pareto(algs, k, lv) for k, lv in product(("KEM", "SIG"), LEVELS)},
            "grid_size": len(grid), "grid_empty": empty, "grid_wins": dict(sorted(wins.items())),
            "grid_wins_fips": dict(sorted(wins_fips.items())), "fips_effect": eff,
            "never_selected": [n for n in names if n not in wins],
            "never_selected_fips": [n for n in names if n not in wins_fips],
            "profiles": profiles, "grid": grid}


def from_sources(fise, papers_dir):
    """Find the performance table in the PDFs and run the experiment, or None when no such table exists."""
    from pipeline import method
    perf = method.find_perf_table(fise, papers_dir)
    if not perf:
        return None
    key, page, rows, _ = perf
    fips = {n for n in FIPS_OF.values() if any(f"FIPS {n}" in (f.get("title") or "") or f"fips{n}" in str(f.get("source_file") or "").lower() for f in fise)}
    algs = algorithms(rows, fips)
    return run_experiment(algs, source={"cite_key": key, "page": page, "fips_in_sources": sorted(fips)}), perf


def grid_csv(grid):
    """The complete grid as CSV text: one row per cell with the choice of every strategy and with the FIPS requirement."""
    cols = ["kind", "level", "max_bytes", "max_ms", "choice", "choice_fips", "choice_time-first", "choice_weighted-sum", "choice_TOPSIS"]
    return "\n".join([",".join(cols)] + [",".join("" if g.get(c) is None else str(g[c]) for c in cols) for g in grid]) + "\n"


def save(res, path):
    """results.json holds everything except the full grid detail that is large; the grid stays for audit."""
    path.write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")


# ----------------------------------------------------------------------------- Markdown built from results.json
def _st(x):
    return "n/a" if x is None else f"{x:.2f}"


def _fmt(v):
    return f"{v:,}" if isinstance(v, int) else (f"{v:g}")


def _never(names, after=False):
    lead = "the algorithms never selected are" if after else "Algorithms never selected in any cell of the grid:"
    if not names:
        return "every algorithm is selected in at least one cell." if after else "every algorithm is selected in at least one cell."
    return f"{lead} {', '.join(names)}." if after else f"{lead} {', '.join(names)}."


def sections(res, noun="paper", first_table=4):
    """Two sections written by code from results.json: 'Decision Model' and 'Evaluation'. No model, no re-typing."""
    src = res["source"]
    cite = f"[{src['cite_key'].strip('[]')}, p. {src['page']}]"
    n = len(res["algorithms"])
    kems = sum(a["kind"] == "KEM" for a in res["algorithms"])
    model = [
        "## Decision Model", "",
        f"This {noun} adds a small decision model on top of the review. It takes the {n} parameter sets "
        f"({kems} key-encapsulation mechanisms and {n - kems} signature schemes) of the performance table in "
        f"{cite}, and asks a practical question: given hard constraints of a deployment, which algorithm is left. "
        f"The model uses only the figures reported in that table. No timing was measured for this {noun}, and the "
        "table does not state the hardware or implementation behind its times.", "",
        "A deployment is described by four constraints: a minimum NIST security level, a budget for the bytes sent, a "
        "budget for the time of the two operations done on every use, and optionally the requirement that a FIPS "
        "standard for the algorithm exists among the reviewed sources. Bytes are the public key plus the ciphertext "
        "(key encapsulation) or the public key plus the signature (signatures). Operation time is encapsulation plus "
        "decapsulation, or signing plus verification. Key generation time is kept apart. An algorithm is feasible when "
        "it meets every constraint; among the feasible ones the rule selects the smallest number of bytes and, on a "
        "tie, the smaller operation time. Key encapsulation mechanisms and signatures are never compared with each other.", "",
        f"Because the hardware is unknown, each of the three times of each algorithm is multiplied in every one of "
        f"{res['draws']:,} draws by an independent log-uniform factor between 1/{_fmt(res['spread_factor'])} and "
        f"{_fmt(res['spread_factor'])}; byte sizes stay exact. The stability of a choice is the share of draws that give "
        f"the same choice as the unperturbed data. A profile with no feasible algorithm has no choice to keep and therefore no "
        f"stability value (shown as n/a); it is not counted as stable. The FIPS filter does not depend on timings, so it is applied unchanged. A stress run repeats this with factors between 1/{_fmt(res['stress_factor'])} and {_fmt(res['stress_factor'])}, "
        f"and a third run draws the factor uniformly between 1/{_fmt(res['spread_factor'])} and {_fmt(res['spread_factor'])}. "
        f"None of these distributions is derived from measurements; they are assumptions that show how sensitive a choice is, "
        f"not estimates of the probability of a choice on real hardware. With {res['draws']:,} draws the standard error of a stability value is at most {res['stability_se_max']:g}. The seed is fixed ({res['seed']}), so a rerun gives the same numbers. The byte and time "
        "budgets of the four example profiles are illustrative values chosen by the author, not measured deployments.", ""]
    formal = [
        "### Formal definition", "",
        "Let A be the set of algorithms of one kind (key encapsulation or signature). Each algorithm a has a NIST level "
        "level(a), a size b(a) in bytes, an operation time t(a) in milliseconds and a flag fips(a). A deployment is a tuple "
        "(L, B, T, F) of a minimum level, a byte budget, a time budget and a Boolean F that switches the FIPS requirement on. "
        "The feasible set is S = { a in A : level(a) >= L, b(a) <= B, t(a) <= T, and fips(a) if F }. If S is empty there is no choice. "
        "Otherwise the rule returns the element of S with the smallest pair (b(a), t(a)) in lexicographic order, ties broken by name.", "",
        "The alternatives use the same set S. Time-first returns the smallest pair (t(a), b(a)). The weighted sum scales b and t "
        "over S to [0, 1] with x' = (x - min) / (max - min), or to 0 when max = min, and returns the smallest 0.5 b'(a) + 0.5 t'(a). "
        "TOPSIS scales each criterion over S by its Euclidean norm, multiplies by the weight 0.5, takes the smallest value of each "
        "criterion as the ideal point and the largest as the anti-ideal point, computes the distances d+ and d- of each algorithm to them, "
        "and returns the largest d- / (d+ + d-); the quotient is 0 when both distances are 0. In all four, ties go to the smaller b(a), then to the name.", ""]
    th = res["thresholds"]
    rows = ["| Kind | Level | Smallest bytes | Smallest operation time (ms) | Smallest key generation (ms) |", "|---|---|---|---|---|"]
    for k, v in th.items():
        kind, lv = k.split("-L")
        rows.append(f"| {kind} | L{lv}+ | {_fmt(v['bytes']['value'])} ({v['bytes']['algorithm']}) | "
                    f"{_fmt(v['op_ms']['value'])} ({v['op_ms']['algorithm']}) | "
                    f"{_fmt(v['keygen_ms']['value'])} ({v['keygen_ms']['algorithm']}) |")
    prof = ["| Profile | Kind | Constraints | Choice | Stability | Choice with FIPS | Stability |", "|---|---|---|---|---|---|---|"]
    by = {}
    for p in res["profiles"]:
        by.setdefault((p["profile"], p["kind"]), {})[p["need_fips"]] = p
    for (name, kind), d in by.items():
        p0, p1 = d[False], d[True]
        prof.append(f"| {name} | {kind} | L{p0['level']}+, {_fmt(p0['max_bytes'])} B, {_fmt(p0['max_ms'])} ms | "
                    f"{p0['choice'] or 'none'} | {_st(p0['stability'])} / {_st(p0['stability_stress'])} / {_st(p0['stability_uniform'])} | "
                    f"{p1['choice'] or 'none'} | {_st(p1['stability'])} / {_st(p1['stability_stress'])} / {_st(p1['stability_uniform'])} |")
    par = ["| Kind | Level | Algorithms not beaten on bytes, operation time and key generation |", "|---|---|---|"]
    par += [f"| {k.split('-L')[0]} | L{k.split('-L')[1]}+ | {', '.join(v) or 'none'} |" for k, v in res["pareto"].items()]
    g = res["grid_size"]
    wins = ", ".join(f"{n_} {c}" for n_, c in sorted(((c, n_) for n_, c in res["grid_wins"].items() if n_ != "none"), reverse=True))
    fe = res["fips_effect"]
    sg = res["strategies"]
    d1, d2 = sg["differ_from_bytes_first"], sg["differ_from_bytes_first_fips"]
    strat = (f"Without the FIPS requirement, time-first differs from the rule in {d1['time-first']} of {sg['cells_feasible']} cells, "
             f"the weighted sum in {d1['weighted-sum']} and TOPSIS in {d1['TOPSIS']}. With the FIPS requirement the numbers are "
             f"{d2['time-first']}, {d2['weighted-sum']} and {d2['TOPSIS']} of {sg['cells_feasible_fips']} cells. "
             + ("On these figures the priority between bytes and operation time therefore does not change the selection. "
                f"In {sg['choice_dominates_all']} of the {sg['cells_feasible']} cells (and {sg['choice_dominates_all_fips']} of the "
                f"{sg['cells_feasible_fips']} cells with the FIPS requirement) the chosen algorithm is at least as good as every other feasible "
                "algorithm on both bytes and operation time; where that holds, every strategy that prefers a smaller value on these "
                "criteria must choose it, so the agreement follows from dominance in this table and is not evidence that the strategies are equivalent. "
                "This describes the one table used here and does not show that the priority never matters."
                if not any(d1.values()) and not any(d2.values()) else
                "The priority between bytes and operation time therefore matters in the cells where the strategies differ."))
    nofips = sorted({a["family"] for a in res["algorithms"] if not a["fips"]})
    t1, t2, t3 = first_table, first_table + 1, first_table + 2
    ev = [
        "## Evaluation", "",
        f"The grid covers 2 kinds, {len(LEVELS)} levels, {len(BYTES_GRID)} byte budgets and {len(MS_GRID)} time budgets, "
        f"{g} cells in total. {res['grid_empty']} of them have no feasible algorithm. "
        f"Where an algorithm is selected, the counts per algorithm are: {wins}. These are results of the model on the reported "
        "figures and say nothing about speed on any particular machine.", "",
        f"The complete grid, with the choice of every strategy in each cell, is provided as supplementary material (decision_grid.csv). "
        f"{_never(res['never_selected'])} Adding the FIPS requirement, {_never(res['never_selected_fips'], True)} "
        f"Of the {fe['feasible_without_fips']} cells that have a feasible algorithm without the FIPS requirement, the "
        f"requirement leaves the choice unchanged in {fe['choice_same']}, changes it in {fe['choice_changed']} and leaves "
        f"no feasible algorithm in {fe['became_infeasible']}. Among the reviewed sources, no FIPS covers {', '.join(nofips) or 'none of the algorithms'}; "
        "this describes the reviewed set, not the status of these algorithms elsewhere.", "",
        "### Limits set by the figures", "",
        f"Table {t1} gives, for each kind and level, the smallest bytes, the smallest operation time and the smallest key "
        "generation time that any algorithm reaches. A budget below these values has no feasible algorithm, whatever the rule.", "",
        f"Table {t1}: Smallest value per criterion (algorithm in brackets), computed from the reported figures", "", *rows, "",
        "### Selection in four example profiles", "",
        f"Table {t2} applies the rule to four illustrative profiles, with and without the FIPS requirement. "
        "Stability gives the share of the perturbed draws with the same choice for three assumptions: log-uniform with the spread of 1/2 to 2, log-uniform with the stress spread, and uniform with the spread of 1/2 to 2.", "",
        f"Table {t2}: Selection in the example profiles, computed by the model", "", *prof, "",
        "### Other selection strategies", "",
        f"The priority of bytes over operation time is an assumption of the rule. To see whether it matters on these figures, the "
        f"same feasible sets were also resolved by time-first (smallest operation time, then bytes), by a weighted sum of "
        f"min-max normalised bytes and operation time with equal weights, and by TOPSIS with equal weights. {strat}", "",
        "### Algorithms not beaten on any criterion", "",
        f"Table {t3} lists the algorithms that no other algorithm of the same kind and level beats on all three criteria at once. "
        "An algorithm outside this list cannot be the unique best choice for any non-negative weights on these criteria.", "",
        f"Table {t3}: Algorithms not beaten on bytes, operation time and key generation, computed by the model", "", *par, "",
    ]
    return "\n".join(model + formal), "\n".join(ev)
