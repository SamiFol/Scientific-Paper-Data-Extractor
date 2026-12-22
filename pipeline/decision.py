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
import csv
import json
import math
import random
from itertools import product
from pathlib import Path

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


def _strict(a, b):
    """a is at least as good as b on bytes and operation time, and strictly better on at least one."""
    return a["bytes"] <= b["bytes"] and a["op_ms"] <= b["op_ms"] and (a["bytes"], a["op_ms"]) != (b["bytes"], b["op_ms"])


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
    dom, dom_f, strict, strict_f = 0, 0, 0, 0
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
            strict += all(_strict(top, a) for a in cands if a is not top)
        if cf:
            candsf, feas_f = feasible(algs, kind, lv, b, t, True), feas_f + 1
            topf = next(a for a in candsf if a["name"] == cf)
            dom_f += all(topf["bytes"] <= a["bytes"] and topf["op_ms"] <= a["op_ms"] for a in candsf)
            strict_f += all(_strict(topf, a) for a in candsf if a is not topf)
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
                  "choice_strict": strict, "choice_strict_fips": strict_f,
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
    res = run_experiment(algs, source={"cite_key": key, "page": page, "fips_in_sources": sorted(fips)})
    res["cross_dataset"] = compare_datasets(algs, load_extra(fise, papers_dir), fips)
    return res, perf


CSV_COLS = ("cite_key", "page", "name", "level", "keygen_ms", "op1_ms", "op2_ms", "pk_bytes", "size_bytes")


def load_extra(fise, folder):
    """Further performance tables, transcribed by the author from OTHER sources into papers/perf_data/*.csv
    (header: cite_key,page,name,level,keygen_ms,op1_ms,op2_ms,pk_bytes,size_bytes). Each row must name a source that is in
    the sheets, so that every figure can be cited. Returns [{'cite_key','page','file','algs'}]; raises ValueError on a bad row."""
    from pathlib import Path
    known = {f["cite_key"] for f in fise}
    out = []
    for path in sorted(Path(folder).glob("perf_data/*.csv")) if folder else []:
        with open(path, encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh))
        if not rows or set(CSV_COLS) - set(rows[0]):
            raise ValueError(f"{path.name}: header must be {','.join(CSV_COLS)}")
        keys = {r["cite_key"].strip() for r in rows}
        if len(keys) == 1 and next(iter(keys)).lower().startswith("file:"):
            # the cite key is only known after extraction: "file:<part of the PDF name>" picks the sheet of that PDF
            part = next(iter(keys))[5:].strip().lower()
            hit = [f["cite_key"] for f in fise if part and part in str(f.get("source_file") or "").lower()]
            if len(hit) != 1:
                raise ValueError(f"{path.name}: 'file:{part}' matches {len(hit)} sources (the PDF must be in papers/ and extracted)")
            rows = [dict(r, cite_key=hit[0]) for r in rows]
            keys = {hit[0]}
        if len(keys) != 1 or not keys <= known:
            raise ValueError(f"{path.name}: one cite_key per file, and it must be a source in the sheets (got {sorted(keys)})")
        try:
            algs = algorithms([(r["name"].strip(), r["level"], r["keygen_ms"], r["op1_ms"], r["op2_ms"], r["pk_bytes"], r["size_bytes"])
                               for r in rows], set())
        except (ValueError, KeyError) as e:
            raise ValueError(f"{path.name}: a number could not be read ({e})")
        out.append({"cite_key": keys.pop(), "page": rows[0]["page"].strip(), "file": path.name, "algs": algs})
    return out


def _ranks(xs):
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    r = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        for k in range(i, j + 1):
            r[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return r


def spearman(xs, ys):
    """Spearman rank correlation (average ranks for ties); None when it is undefined."""
    if len(xs) < 3:
        return None
    rx, ry = _ranks(xs), _ranks(ys)
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    sx = math.sqrt(sum((a - mx) ** 2 for a in rx))
    sy = math.sqrt(sum((b - my) ** 2 for b in ry))
    return None if not sx or not sy else round(sum((a - mx) * (b - my) for a, b in zip(rx, ry)) / (sx * sy), 3)


def compare_datasets(primary, extra, fips_primary):
    """Per further table: the share of grid cells in which it selects the same algorithm as the primary table.
    FIPS flags of the primary are applied by name, because they come from the standards and not from a measurement."""
    flag = {a["name"]: a["fips"] for a in primary}      # names of the main table
    res = []
    for ex in extra:
        for a in ex["algs"]:           # FIPS flags follow the family (standards), not the measurements
            a["fips"] = FIPS_OF.get(a["family"]) if FIPS_OF.get(a["family"]) in fips_primary else None
        both = same = only_p = only_e = 0
        both_f = same_f = 0
        for kind, lv, b, t in product(("KEM", "SIG"), LEVELS, BYTES_GRID, MS_GRID):
            cp, ce = pick(feasible(primary, kind, lv, b, t)), pick(feasible(ex["algs"], kind, lv, b, t))
            if cp and ce:
                both += 1
                same += cp == ce
            only_p += bool(cp) and not ce
            only_e += bool(ce) and not cp
            fp, fe = pick(feasible(primary, kind, lv, b, t, True)), pick(feasible(ex["algs"], kind, lv, b, t, True))
            if fp and fe:
                both_f += 1
                same_f += fp == fe
        prim = {a["name"]: a for a in primary}
        ratios = sorted(round(a["op_ms"] / prim[a["name"]]["op_ms"], 4) for a in ex["algs"] if a["name"] in prim and prim[a["name"]]["op_ms"])
        common = sorted(a["name"] for a in ex["algs"] if a["name"] in prim)
        rho = {}
        for kind in ("KEM", "SIG"):
            names = [n for n in common if prim[n]["kind"] == kind]
            exm = {a["name"]: a for a in ex["algs"]}
            rho[kind] = {"n": len(names), "op_time": spearman([prim[n]["op_ms"] for n in names], [exm[n]["op_ms"] for n in names]),
                         "bytes": spearman([prim[n]["bytes"] for n in names], [exm[n]["bytes"] for n in names])}
        res.append({"cite_key": ex["cite_key"], "page": ex["page"], "algorithms": len(ex["algs"]), "common": len(common), "rank_corr": rho,
                    "op_time_ratios": {"n": len(ratios), "min": ratios[0] if ratios else None, "max": ratios[-1] if ratios else None,
                                       "median": ratios[len(ratios) // 2] if ratios else None,
                                       "within_spread": sum(1 / SPREAD <= r <= SPREAD for r in ratios),
                                       "within_stress": sum(1 / STRESS <= r <= STRESS for r in ratios)},
                    "names_missing_from_primary": sorted({a["name"] for a in ex["algs"]} - set(flag)),
                    "cells_both_feasible": both, "same_choice": same, "feasible_only_primary": only_p, "feasible_only_extra": only_e,
                    "cells_both_feasible_fips": both_f, "same_choice_fips": same_f})
    return res


def extra_csv(papers_dir):
    """All further performance tables (papers/perf_data/*.csv) as one CSV with the file name as first column; '' when there are none."""
    rows, header = [], None
    for f in sorted((Path(papers_dir) / "perf_data").glob("*.csv")):
        lines = [ln for ln in f.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.startswith("#")]
        if not lines:
            continue
        header = header or lines[0]
        rows += [f"{f.name},{ln}" for ln in lines[1:]]
    return "" if not rows else "file," + header + "\n" + "\n".join(rows) + "\n"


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
        f"Because the hardware is unknown, the three reported times of each algorithm (key generation and the two operation times) are each multiplied in every one of "
        f"{res['draws']:,} draws by an independent log-uniform factor between 1/{_fmt(res['spread_factor'])} and "
        f"{_fmt(res['spread_factor'])}; byte sizes stay exact. Only the two operation times can change the choice, because key generation time is not used by the rule. The stability of a choice is the share of draws that give "
        f"the same choice as the unperturbed data. A profile with no feasible algorithm has no choice to keep and therefore no "
        f"stability value (shown as n/a); it is not counted as stable. The FIPS filter does not depend on timings, so it is applied unchanged. A stress run repeats this with factors between 1/{_fmt(res['stress_factor'])} and {_fmt(res['stress_factor'])}, "
        f"and a third run draws the factor uniformly between 1/{_fmt(res['spread_factor'])} and {_fmt(res['spread_factor'])}. "
        f"None of these distributions is derived from measurements; they are assumptions that show how sensitive a choice is, "
        f"not estimates of the probability of a choice on real hardware. With {res['draws']:,} draws the standard error of a stability value is at most {res['stability_se_max']:g}. The seed is fixed ({res['seed']}), so a rerun gives the same numbers. The byte and time "
        "budgets of the four example profiles are illustrative values chosen by the author, not measured deployments.", ""]
    cov = sorted({a["name"] for a in res["algorithms"] if a.get("fips")})
    nof = sorted({a["name"] for a in res["algorithms"] if not a.get("fips")})
    fipsdef = ("The flag is true for " + (", ".join(cov) if cov else "no algorithm") + ", which are covered by FIPS 203, 204 or 205 among the reviewed sources, and false for "
               + (", ".join(nof) if nof else "no algorithm") + ". The flag records only this coverage by the standards. It does not say that an implementation "
               "has been validated or that a deployment is authorized, and it is not an assessment of regulatory approval.")
    formal = [
        "### Formal definition", "",
        "Let A be the set of algorithms of one kind (key encapsulation or signature). Each algorithm a has a NIST level "
        "level(a), a size b(a) in bytes, an operation time t(a) in milliseconds and a flag fips(a). " + fipsdef + " A deployment is a tuple "
        "(L, B, T, F) of a minimum level, a byte budget, a time budget and a Boolean F that switches the FIPS requirement on. "
        "The feasible set is S = { a in A : level(a) >= L, b(a) <= B, t(a) <= T, and fips(a) if F }. If S is empty there is no choice. "
        "Otherwise the rule returns the element of S with the smallest pair (b(a), t(a)) in lexicographic order, ties broken by name.", "",
        "The alternatives use the same set S. Time-first returns the smallest pair (t(a), b(a)). The weighted sum scales b and t "
        "over S to [0, 1] with x' = (x - min) / (max - min), or to 0 when max = min, and returns the smallest 0.5 b'(a) + 0.5 t'(a). "
        "TOPSIS scales each criterion over S by its Euclidean norm, multiplies by the weight 0.5, takes the smallest value of each "
        "criterion as the ideal point and the largest as the anti-ideal point, computes the distances d+ and d- of each algorithm to them, "
        "and returns the largest d- / (d+ + d-); the quotient is 0 when both distances are 0. In all four, ties go to the smaller b(a), then to the name. "
        "Scaling is done separately for each deployment, using only its own feasible set S, so weighted-sum and TOPSIS scores are for comparison within one deployment and not across deployments.", ""]
    cdk = [c["cite_key"] for c in res.get("cross_dataset") or []]
    if cdk:
        formal.append(f"The main table is the only one the selections and Tables below are computed from. {len(cdk)} further performance table(s) "
                      f"({', '.join(cdk)}) are used only for the comparison in the section on robustness across performance tables.")
        formal.append("")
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
                f"algorithm on both bytes and operation time, and in {sg['choice_strict']} and {sg['choice_strict_fips']} of them respectively "
                "it is also strictly better than each competitor on at least one of the two, so no exact tie occurs; where that holds, every strategy that prefers a smaller value on these "
                "criteria must choose it, so the agreement follows from dominance in this table and is not evidence that the strategies are equivalent. "
                "This is a property of the figures and of the grid, not of post-quantum selection in general. Because no cell exists in which the choice changes, the data "
                "contain no profile in which the priority between size and time would change the selected algorithm, and no such example is given. "
                "This describes the one table used here and does not show that the priority never matters."
                if not any(d1.values()) and not any(d2.values()) else
                "The priority between bytes and operation time therefore matters in the cells where the strategies differ."))
    nofips = sorted({a["family"] for a in res["algorithms"] if not a["fips"]})
    t1, t2, t3, t4 = first_table, first_table + 1, first_table + 2, first_table + 3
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
        "generation time that any algorithm reaches. A byte budget or a time budget below the corresponding minimum leaves no feasible algorithm, whatever the "
        "selection strategy. The key generation values are shown for comparison only: key generation time is not a constraint of the model and is not used by the rule.", "",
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
        f"Table {t3} is a separate three-criterion comparison, not part of the selection rule. For each kind and each minimum level (L1 and above, "
        "L3 and above, L5 and above) it lists the algorithms of that kind with at least that level that no other such algorithm beats on bytes, operation time "
        "and key generation time at once. Here an algorithm a is beaten by another algorithm b when b is no worse than a on all three criteria and not identical to a on all three, that is, b is strictly better on at least one. "
        "An algorithm that is beaten on all three criteria cannot be the unique optimum of a weighted sum with non-negative weights on these criteria. "
        "The statement concerns these three criteria and the algorithms of the table, not every requirement of a deployment.", "",
        f"Table {t3}: Algorithms not beaten on bytes, operation time and key generation, computed by the model", "", *par, "",
    ]
    cd = res.get("cross_dataset") or []
    if cd:
        ev += ["### Robustness across performance tables", "",
               f"Table {t4} repeats the grid with {len(cd)} further performance table(s), transcribed from other sources, and counts the cells in which "
               "the rule selects the same algorithm as with the main table. The transcription and the comparison follow these steps. "
               "Each row of a further table was copied into a CSV file with the source, the page, the algorithm name, the level, the key generation, operation and size values; "
               "times reported in microseconds were divided by 1,000 to give milliseconds, and sizes are in bytes. The table of [1] has 14 parameter sets; a further table may have "
               "other rows, so the column Rows counts all rows transcribed and the column In main counts those whose name also occurs in the main table. "
               "Names were matched exactly (SPHINCS+ variants that use SHAKE are named SLH-DSA-* in the files, as in the main table). The same levels, the same byte and time budgets and the same FIPS flags "
               "by algorithm family were applied to every table, and the rule is the same. A further table is not mapped onto the 14 parameter sets: its own rows form the set A of that table. "
               "A row that is absent from one table is simply absent from the feasible set of that table, so a cell in which only one table has a feasible algorithm is counted separately and not compared. "
               "The measurements were not made under comparable conditions: the sources differ in hardware, library, version, compiler settings and message size, so the comparison shows how the rule reacts to different published figures, not how one machine behaves. "
               "The transcribed values are supplementary material (extra_tables.csv).", "",
               "Agreement of the selected algorithm is one property; the others are different. Agreement of the ordering of all feasible algorithms, similarity of absolute operation times and generalization across hardware are not established by it. "
               "For the first of these, the Spearman rank correlation between the main table and a further table over the algorithms that occur in both is given for operation time and for size in the text below. "
               "The counts show agreement in the final selection under these constraints and these tables; they do not show that the complete rankings or the absolute times are preserved across platforms.", "",
               f"Table {t4}: Agreement of the further tables with the main table, computed by the model", "",
               "| Source | Rows | In main | Cells compared | Same choice | Same choice with FIPS | Feasible only in one table |", "|---|---|---|---|---|---|---|"]
        for c in cd:
            ev.append(f"| {c['cite_key']} (p. {c['page']}) | {c['algorithms']} | {c['common']} | {c['cells_both_feasible']} | {c['same_choice']} | "
                      f"{c['same_choice_fips']} of {c['cells_both_feasible_fips']} | {c['feasible_only_primary'] + c['feasible_only_extra']} |")
        ev.append("")
        rk = []
        for c in cd:
            fm = lambda x: "n/a" if x is None else f"{x:.2f}"
            parts = [f"{kd} (n = {v['n']}): operation time {fm(v['op_time'])}, size {fm(v['bytes'])}" for kd, v in c["rank_corr"].items()]
            rk.append(f"{c['cite_key']}: " + "; ".join(parts))
        ev += ["Rank correlation of the further tables with the main table over the common algorithms: " + ". ".join(rk) + ". "
               "A coefficient of 1 means the same ordering; it is computed on few algorithms and should be read only as a rough indication.", ""]
        rr = [(c["cite_key"], c["op_time_ratios"]) for c in cd if c.get("op_time_ratios", {}).get("n")]
        if rr:
            ev += ["The perturbation of the sensitivity analysis can be compared with the real differences between sources. For the same algorithm, "
                   "the operation time reported by another table divided by the one of the main table is "
                   + "; ".join(f"between {_fmt(r['min'])} and {_fmt(r['max'])} (median {_fmt(r['median'])}) in {k}, where {r['within_spread']} of {r['n']} "
                                f"ratios lie within the spread of 1/{_fmt(res['spread_factor'])} to {_fmt(res['spread_factor'])} and {r['within_stress']} of {r['n']} "
                                f"within the stress spread of 1/{_fmt(res['stress_factor'])} to {_fmt(res['stress_factor'])}" for k, r in rr)
                   + ". The tables come from different hardware, library versions and measurement methods, so these ratios describe the "
                   "disagreement between sources and not the variation of one system.", ""]
    else:
        ev += ["### Scope of the evidence", "",
               "Every figure comes from one performance table of one source. The results therefore describe that table; they do not show "
               "that the same choices would follow from other measurements, other hardware or other implementations.", ""]
    return "\n".join(model + formal), "\n".join(ev)
