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
    ("Small byte budget", 1, 3000, 5),
    ("Web handshake", 3, 5000, 1),
    ("High assurance", 5, 10000, 20),
    ("Bandwidth-rich server", 3, 40000, 100),
)
DRAWS, SPREAD, STRESS, SEED = 1000, 2.0, 10.0, 20270110


def _num(s):
    return float(str(s).replace(",", ""))


# Security category the standards assign (FIPS 203 Table 2, FIPS 204 Table 1, FIPS 205 Table 2). A source may list another level (the main table lists
# ML-DSA-44 as level 1; FIPS 204 gives category 2); the model uses the category of the standard and keeps the value of the source in "level_source".
STANDARD_CATEGORY = {"ML-KEM-512": 1, "ML-KEM-768": 3, "ML-KEM-1024": 5, "ML-DSA-44": 2, "ML-DSA-65": 3, "ML-DSA-87": 5,
                     "SLH-DSA-128s": 1, "SLH-DSA-128f": 1, "SLH-DSA-192s": 3, "SLH-DSA-192f": 3, "SLH-DSA-256s": 5, "SLH-DSA-256f": 5}


# Sizes fixed by the standards: (public key, ciphertext or signature) in bytes (FIPS 203 Table 3, FIPS 204 Table 2, FIPS 205 Table 2).
STANDARD_SIZES = {"ML-KEM-512": (800, 768), "ML-KEM-768": (1184, 1088), "ML-KEM-1024": (1568, 1568),
                  "ML-DSA-44": (1312, 2420), "ML-DSA-65": (1952, 3309), "ML-DSA-87": (2592, 4627),
                  "SLH-DSA-128s": (32, 7856), "SLH-DSA-192s": (48, 16224), "SLH-DSA-256s": (64, 29792)}


def standard_size_diffs(algs):
    """Algorithms whose sizes in a table are not those of the published standard (for example ML-DSA signatures from before FIPS 204)."""
    return [{"name": a["name"], "table": a["size_bytes"], "standard": STANDARD_SIZES[a["name"]][1], "pk_table": a["pk_bytes"], "pk_standard": STANDARD_SIZES[a["name"]][0]}
            for a in algs if a["name"] in STANDARD_SIZES and (a["pk_bytes"], a["size_bytes"]) != STANDARD_SIZES[a["name"]]]


def algorithms(rows, fips_present=()):
    """rows: tuples (name, level, keygen, op1, op2, pk, size) as parsed from the source table (strings)."""
    out = []
    for name, lv, kg, o1, o2, pk, size in rows:
        fam = "SLH-DSA" if name.startswith("SLH-DSA") else "ML-KEM" if name.startswith("ML-KEM") else \
              "ML-DSA" if name.startswith("ML-DSA") else "FALCON" if name.startswith("FALCON") else "HQC"
        out.append({"name": name, "family": fam, "kind": "KEM" if name.startswith(KEM_PREFIX) else "SIG",
                    "level": STANDARD_CATEGORY.get(name, int(lv)), "level_source": int(lv), "keygen_ms": _num(kg), "op1_ms": _num(o1), "op2_ms": _num(o2),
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


def table_draws(primary, tables):
    """Table swap: one draw per further table. In a draw EVERY algorithm of the main table takes its key generation time and its two operation
    times from that one table (a whole table, so no draw mixes machines). Sizes and levels stay those of the main table, so only the times change.
    No random numbers: the draws are the tables themselves."""
    out = []
    for t in tables:
        by = {b["name"]: b for b in t}
        out.append({a["name"]: (by[a["name"]]["keygen_ms"], by[a["name"]]["op_ms"]) for a in primary})
    return out


def worst_case(primary, tables):
    """Rule on the worst values over all tables: only algorithms present in every table; bytes and operation time are the largest
    of the tables, the level the smallest. Compared with the main table cell by cell."""
    names = set(a["name"] for a in primary)
    for t in tables:
        names &= {a["name"] for a in t}
    merged = []
    for a in primary:
        if a["name"] not in names:
            continue
        rows = [a] + [b for t in tables for b in t if b["name"] == a["name"]]
        merged.append(dict(a, bytes=max(r["bytes"] for r in rows), op_ms=max(r["op_ms"] for r in rows), level=min(r["level"] for r in rows)))
    out = {"algorithms": len(merged), "cells": 0, "same": 0, "changed": 0, "infeasible": 0, "cells_fips": 0, "same_fips": 0, "changed_fips": 0, "infeasible_fips": 0, "extra_bytes_pct": []}
    for kind, lv, b, t in product(("KEM", "SIG"), LEVELS, BYTES_GRID, MS_GRID):
        for fips, sfx in ((False, ""), (True, "_fips")):
            c = pick(feasible(primary, kind, lv, b, t, fips))
            if not c:
                continue
            w = pick(feasible(merged, kind, lv, b, t, fips))
            out["cells" + sfx] += 1
            out["same" + sfx if w == c else "infeasible" + sfx if w is None else "changed" + sfx] += 1
            if w and w != c and not fips:
                m = {a["name"]: a for a in merged}
                pm = {a["name"]: a for a in primary}
                out["extra_bytes_pct"].append(round(100 * (m[w]["bytes"] / pm[c]["bytes"] - 1), 1))
    ex = sorted(out["extra_bytes_pct"])
    out["extra_bytes_pct"] = {"n": len(ex), "median": ex[len(ex) // 2] if ex else None, "max": ex[-1] if ex else None}
    return out


def grid_stability(algs, draws):
    """Mean and minimum of the stability over all grid cells that have a feasible algorithm (without the FIPS requirement)."""
    vals = []
    for kind, lv, b, t in product(("KEM", "SIG"), LEVELS, BYTES_GRID, MS_GRID):
        c = pick(feasible(algs, kind, lv, b, t))
        if c:
            vals.append(stability(algs, draws, kind, lv, b, t, False, c))
    return {"cells": len(vals), "mean": round(sum(vals) / len(vals), 3), "min": round(min(vals), 3), "threshold": 0.9, "cells_below_090": sum(v < 0.9 for v in vals),
            "cells_unanimous": sum(v == 1 for v in vals)}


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


def budget_sensitivity(algs, factor=0.2):
    """How close the grid cells are to a threshold: every budget of every cell that has a choice is changed on its own by +-factor (a budget
    of the grid is at most about 2.5 times its neighbour, so a change of 20 % only matters near a threshold). Counted: cells in which the choice
    changes or disappears when one budget becomes smaller (tighter), and cells in which it changes when one budget becomes larger (looser);
    the cells that change, by the budget whose change does it (bytes or time) and by the algorithm chosen before the change."""
    out = {"factor": factor, "cells": 0, "tighter_changes": 0, "looser_changes": 0, "any_changes": 0, "by_bytes": 0, "by_time": 0, "changed_choices": {}}
    for kind, lv, b, t in product(("KEM", "SIG"), LEVELS, BYTES_GRID, MS_GRID):
        c = pick(feasible(algs, kind, lv, b, t))
        if not c:
            continue
        ch = lambda bb, tt: pick(feasible(algs, kind, lv, bb, tt)) != c
        tight = any(ch(*x) for x in ((b * (1 - factor), t), (b, t * (1 - factor))))
        loose = any(ch(*x) for x in ((b * (1 + factor), t), (b, t * (1 + factor))))
        by_b = ch(b * (1 - factor), t) or ch(b * (1 + factor), t)
        by_t = ch(b, t * (1 - factor)) or ch(b, t * (1 + factor))
        out["cells"] += 1
        out["tighter_changes"] += tight
        out["looser_changes"] += loose
        out["any_changes"] += tight or loose
        out["by_bytes"] += by_b
        out["by_time"] += by_t
        if tight or loose:
            out["changed_choices"][c] = out["changed_choices"].get(c, 0) + 1
    out["changed_choices"] = dict(sorted(out["changed_choices"].items()))
    return out


def disagreement(algs, draws, tables):
    """Where the further tables disagree with the main table: the agreement share per kind, the cells that are not unanimous grouped by the choice of
    the main table and its time budget, and how many of those cells are also lost by the worst-case rule or by a 20 % tighter time budget. Three
    counts that come from the same cells are one finding, and the paper has to say so."""
    names = set(a["name"] for a in algs)
    for t in tables:
        names &= {a["name"] for a in t}
    merged = [dict(a, bytes=max(r["bytes"] for r in rows), op_ms=max(r["op_ms"] for r in rows), level=min(r["level"] for r in rows))
              for a in algs if a["name"] in names for rows in [[a] + [b for t in tables for b in t if b["name"] == a["name"]]]]
    kinds, split, worst, tight = {}, set(), set(), set()
    groups = {}
    for cell in product(("KEM", "SIG"), LEVELS, BYTES_GRID, MS_GRID):
        kind, lv, b, t = cell
        c = pick(feasible(algs, kind, lv, b, t))
        if not c:
            continue
        s = stability(algs, draws, kind, lv, b, t, False, c)
        kinds.setdefault(kind, []).append(s)
        if s < 1:
            split.add(cell)
            groups[(c, t)] = groups.get((c, t), 0) + 1
        if pick(feasible(merged, kind, lv, b, t)) != c:
            worst.add(cell)
        if pick(feasible(algs, kind, lv, b, t * 0.8)) != c:
            tight.add(cell)
    return {"by_kind": {k: {"cells": len(v), "mean": round(sum(v) / len(v), 3), "min": round(min(v), 3), "unanimous": sum(x == 1 for x in v)} for k, v in kinds.items()},
            "not_unanimous": [{"choice": c, "max_ms": t, "cells": n} for (c, t), n in sorted(groups.items(), key=lambda x: (x[0][0], x[0][1]))],
            "not_unanimous_cells": len(split), "also_lost_in_worst_case": len(split & worst), "also_lost_when_time_budget_20pct_tighter": len(split & tight)}


def run_sensitivity(algs, main, papers_dir):
    """The rule with each single run of the measured main table (papers/perf_data/runs/own_liboqs_run*.csv) in place of the median over the runs: in how
    many cells is the choice another one? None when there are no such files or when the main table is not their median (files of another measurement)."""
    stem = Path(main["file"]).stem
    names, runs = [a["name"] for a in algs], []
    for f in sorted((Path(papers_dir) / "perf_data" / "runs").glob(f"{stem}_run*.csv")):
        with open(f, encoding="utf-8", newline="") as fh:
            rows = {r["name"]: r for r in csv.DictReader(fh)}
        if set(names) <= set(rows):
            runs.append({n: {k: _num(rows[n][k]) for k in ("op1_ms", "op2_ms")} for n in names})
    if len(runs) < 2:
        return None
    for a in algs:
        for k in ("op1_ms", "op2_ms"):
            v = sorted(r[a["name"]][k] for r in runs)
            med = (v[(len(v) - 1) // 2] + v[len(v) // 2]) / 2
            if abs(med - a[k]) > 1e-4 + 1e-6 * a[k]:
                print(f"[3] {stem}: the files in perf_data/runs do not belong to the main table; run sensitivity left out")
                return None
    diff, other, where, cells = [0] * len(runs), set(), {}, 0
    for kind, lv, b, t in product(("KEM", "SIG"), LEVELS, BYTES_GRID, MS_GRID):
        c = pick(feasible(algs, kind, lv, b, t))
        cells += 1
        for i, r in enumerate(runs):
            x = pick(feasible([dict(a, op_ms=round(r[a["name"]]["op1_ms"] + r[a["name"]]["op2_ms"], 6)) for a in algs], kind, lv, b, t))
            if x != c:
                diff[i] += 1
                if (kind, lv, b, t) not in other:
                    other.add((kind, lv, b, t))
                    where[t] = where.get(t, 0) + 1
    return {"runs": len(runs), "cells": cells, "changed_per_run": diff, "changed_max": max(diff), "changed_any": len(other), "by_time_budget": [{"max_ms": t, "cells": n} for t, n in sorted(where.items())]}


def _run_text(rs):
    if not rs:
        return []
    where = ", all at the time budget of " + _fmt(rs["by_time_budget"][0]["max_ms"]) + " ms" if len(rs["by_time_budget"]) == 1 else ""
    return [f"With each of the {rs['runs']} single runs in place of the median, the choice differs in at most {rs['changed_max']} of the {rs['cells']} cells of the grid"
            + (f" ({rs['changed_any']} cells over all runs{where})" if rs["changed_any"] else "") + ", so the variation between runs hardly changes the selection.", ""] if rs["changed_any"] * 20 <= rs["cells"] else [
            f"With each of the {rs['runs']} single runs in place of the median, the choice differs in up to {rs['changed_max']} of the {rs['cells']} cells of the grid ({rs['changed_any']} cells over all runs).", ""]


def broken_profiles(profiles, extra):
    """Example profiles whose choice needs more time than the profile allows when the times of a further table are used."""
    out = []
    for ex in extra:
        by = {a["name"]: a for a in ex["algs"]}
        for p in profiles:
            a = by.get(p["choice"])
            if a and a["op_ms"] > p["max_ms"]:
                out.append({"table": ex["cite_key"], "own": bool(ex.get("own")), "profile": p["profile"], "kind": p["kind"], "need_fips": p["need_fips"],
                            "choice": p["choice"], "ms": round(a["op_ms"], 2), "max_ms": p["max_ms"]})
    return out


def hybrid_x25519(algs, extra):
    """Cost of combining each ML-KEM with X25519 (concatenation of the two public keys and the two ciphertexts, as in hybrid key exchange for TLS).
    Bytes: + 2 x 32. Time of a KEM operation pair: + key generation + 2 derivations of X25519 (the encapsulating side generates a key and derives, the
    other side derives). The X25519 times are measured by the authors with the same program and on the same machine as the OpenSSL table of ML-KEM, so
    the time ratio is computed within that table; the main table gives the bytes. The level is that of the ML-KEM part. None when no X25519 was measured."""
    ref = next((e for e in extra if e["own"] and (e.get("meta") or {}).get("x25519")), None)
    if not ref:
        return None
    x = ref["meta"]["x25519"]
    add_b = 2 * int(x["pk_bytes"])
    add_ms = float(x["keygen_ms"]) + 2 * float(x["derive_ms"])
    rows = []
    for a in ref["algs"]:
        if a["family"] != "ML-KEM":
            continue
        m = next((b for b in algs if b["name"] == a["name"]), None)
        rows.append({"name": a["name"], "level": a["level"], "bytes": m["bytes"] if m else a["bytes"], "bytes_hybrid": (m["bytes"] if m else a["bytes"]) + add_b,
                     "bytes_pct": round(100 * add_b / (m["bytes"] if m else a["bytes"]), 1), "ms": round(a["op_ms"], 4), "ms_hybrid": round(a["op_ms"] + add_ms, 4),
                     "ms_ratio": round((a["op_ms"] + add_ms) / a["op_ms"], 2)})
    pure = [a for a in algs if a["family"] == "ML-KEM"]
    hyb = [dict(a, bytes=a["bytes"] + add_b) for a in pure]
    cells = lost = 0
    for lv, b, t in product(LEVELS, BYTES_GRID, MS_GRID):
        if feasible(pure, "KEM", lv, b, t):
            cells += 1
            lost += not feasible(hyb, "KEM", lv, b, t)
    return {"x25519": {"pk_bytes": int(x["pk_bytes"]), "keygen_ms": float(x["keygen_ms"]), "derive_ms": float(x["derive_ms"]), "runs": int(x.get("runs", 2))}, "add_bytes": add_b,
            "add_ms": round(add_ms, 4), "rows": rows, "cells_with_ml_kem": cells, "cells_lost_bytes": lost, "source_table": ref["cite_key"]}


RAM_BUDGETS = (16, 32, 64, 128)           # KiB


def load_memory(fise, folder):
    """RAM figures from papers/ram_data/*.csv (header: cite_key,page,name,peak_operation,peak_stack_kib,total_ram_kib,code_kib). One cite key per file,
    a key of the sheets or file:<part of the PDF name>. Returns {'cite_key','page','rows':{name: row}} for the first file, or None."""
    from pathlib import Path
    cols = ("cite_key", "page", "name", "peak_operation", "peak_stack_kib", "total_ram_kib", "code_kib")
    known = {f["cite_key"] for f in fise}
    for path in sorted(Path(folder).glob("ram_data/*.csv")) if folder else []:
        with open(path, encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh))
        if not rows or set(cols) - set(rows[0]):
            raise ValueError(f"{path.name}: header must be {','.join(cols)}")
        keys = {r["cite_key"].strip() for r in rows}
        if len(keys) == 1 and next(iter(keys)).lower().startswith("file:"):
            part = next(iter(keys))[5:].strip().lower()
            hit = [f["cite_key"] for f in fise if part and part in str(f.get("source_file") or "").lower()]
            if len(hit) != 1:
                raise ValueError(f"{path.name}: 'file:{part}' matches {len(hit)} sources (the PDF must be in papers/ and extracted)")
            keys = {hit[0]}
        if len(keys) != 1 or not keys <= known:
            raise ValueError(f"{path.name}: one cite_key per file, and it must be a source in the sheets (got {sorted(keys)})")
        try:
            out = {r["name"].strip(): {"peak_stack_kib": _num(r["peak_stack_kib"]), "total_ram_kib": _num(r["total_ram_kib"]), "code_kib": _num(r["code_kib"]),
                                       "peak_operation": r["peak_operation"].strip()} for r in rows}
        except ValueError as e:
            raise ValueError(f"{path.name}: a number could not be read ({e})")
        return {"cite_key": keys.pop(), "page": rows[0]["page"].strip(), "file": path.name, "rows": out}
    return None


def ram_selection(algs, mem, budgets=RAM_BUDGETS):
    """Bytes-first choice per kind and minimum level when the total RAM must not exceed a budget (KiB), without budgets on bytes and time.
    Only algorithms with a RAM figure can be chosen (the others are unknown, not zero). Also gives the choice without a RAM budget."""
    have = [a for a in algs if a["name"] in mem["rows"]]
    rows = []
    for r in budgets:
        for kind in ("KEM", "SIG"):
            for lv in LEVELS:
                c = [a for a in have if a["kind"] == kind and a["level"] >= lv and mem["rows"][a["name"]]["total_ram_kib"] <= r]
                rows.append({"ram_kib": r, "kind": kind, "level": lv, "choice": pick(c)})
    free = {f"{k}-L{lv}": pick([a for a in algs if a["kind"] == k and a["level"] >= lv]) for k in ("KEM", "SIG") for lv in LEVELS}
    return {"cite_key": mem["cite_key"], "page": mem["page"], "budgets": list(budgets), "algorithms_with_ram": len(have), "algorithms": len(algs),
            "without_ram_data": sorted(a["name"] for a in algs if a["name"] not in mem["rows"]), "rows": rows, "unbounded_choice": free,
            "total_ram_kib": {n: v["total_ram_kib"] for n, v in sorted(mem["rows"].items())}}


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
    eff_kind = {k: {"feasible_without_fips": 0, "choice_changed": 0, "became_infeasible": 0, "choice_same": 0} for k in ("KEM", "SIG")}
    smallest, swaps = 0, {}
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
            what = "became_infeasible" if cf is None else "choice_same" if cf == c else "choice_changed"
            for e in (eff, eff_kind[kind]):
                e["feasible_without_fips"] += 1
                e[what] += 1
            smallest += c == pick([a for a in algs if a["kind"] == kind and a["level"] >= lv])      # is the choice just the smallest one of its level?
            if by["time-first"] != c:
                k_ = f"{c} -> {by['time-first']}"
                swaps[k_] = swaps.get(k_, 0) + 1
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
                  "cells_feasible_fips": feas_f, "choice_is_smallest_of_level": smallest, "time_first_swaps": dict(sorted(swaps.items())),
                  "choice_dominates_all": dom, "choice_dominates_all_fips": dom_f,
                  "choice_strict": strict, "choice_strict_fips": strict_f,
                  "differ_from_bytes_first_fips": {k: feas_f - v for k, v in agree_f.items()},
                  "selections": {k: dict(sorted(v.items())) for k, v in wins_strat.items()}}
    return {"kind": "decision_analysis", "source": source or {}, "seed": seed, "draws": draws, "spread_factor": spread,
            "stress_factor": stress, "stability_se_max": round(0.5 / math.sqrt(draws), 3), "strategies": strategies,
            "algorithms": algs, "thresholds": thresholds(algs), "budget_sensitivity": budget_sensitivity(algs),
            "pareto": {f"{k}-L{lv}": pareto(algs, k, lv) for k, lv in product(("KEM", "SIG"), LEVELS)},
            "grid_size": len(grid), "grid_empty": empty, "grid_wins": dict(sorted(wins.items())),
            "grid_wins_fips": dict(sorted(wins_fips.items())), "fips_effect": eff, "fips_effect_by_kind": eff_kind,
            "budgets_bytes": list(BYTES_GRID), "budgets_ms": list(MS_GRID), "standard_size_diffs": standard_size_diffs(algs),
            "never_selected": [n for n in names if n not in wins],
            "never_selected_fips": [n for n in names if n not in wins_fips],
            "profiles": profiles, "handshake": handshake_table(algs), "grid": grid}


def from_sources(fise, papers_dir, main_table=None):
    """Find the performance table in the PDFs and run the experiment, or None when no such table exists.

    main_table (default: config.MAIN_TABLE) names a CSV of papers/perf_data that becomes the MAIN table when it is a table measured by the authors and
    contains every algorithm of the table in the PDFs; the table of the PDFs is then one of the further tables. A measured table has one machine, one
    library and the sizes of the standards, which a survey that collects figures from several papers does not have. "source" or a missing file: the
    table found in the PDFs stays the main table."""
    from pipeline import config, method
    perf = method.find_perf_table(fise, papers_dir)
    if not perf:
        return None
    key, page, rows, _ = perf
    fips = {n for n in FIPS_OF.values() if any(f"FIPS {n}" in (f.get("title") or "") or f"fips{n}" in str(f.get("source_file") or "").lower() for f in fise)}
    survey = algorithms(rows, fips)
    refs = method.row_refs(perf[3])
    extra = load_extra(fise, papers_dir)
    want = config.MAIN_TABLE if main_table is None else main_table
    main = next((e for e in extra if e["own"] and e["file"] == want and {a["name"] for a in survey} <= {a["name"] for a in e["algs"]}), None)
    if want and want != "source" and main is None:
        print(f"[3] main table '{want}' not usable (not in perf_data, not measured by the authors, or algorithms missing): using the table of {key}")
    source = {"cite_key": key, "page": page, "own": False, "fips_in_sources": sorted(fips), "row_references": refs}
    algs = survey
    if main:
        order = [a["name"] for a in survey]
        algs = sorted((dict(a, fips=FIPS_OF.get(a["family"]) if FIPS_OF.get(a["family"]) in fips else None) for a in main["algs"] if a["name"] in order), key=lambda a: order.index(a["name"]))
        extra = [{"cite_key": key, "page": str(page), "file": "", "algs": survey, "own": False, "meta": {}, "survey": True}] + [e for e in extra if e is not main]
        source = {"cite_key": main["cite_key"], "page": main["page"], "own": True, "file": main["file"], "meta": {k: v for k, v in main["meta"].items() if k != "x25519"},
                  "fips_in_sources": sorted(fips), "survey": {"cite_key": key, "page": page, "row_references": refs, "standard_size_diffs": standard_size_diffs(survey)}}
    res = run_experiment(algs, source=source)
    res["profiles_broken_by_other_tables"] = broken_profiles(res["profiles"], extra)
    if main:
        res["run_sensitivity"] = run_sensitivity(algs, main, papers_dir)
    res["cross_dataset"] = compare_datasets(algs, extra, fips)
    res["tables"] = {"main": 1, "further": len(extra), "in_all": len(extra) + 1, "own_measured": sum(1 for e in extra if e["own"]) + bool(main), "main_is_own": bool(main)}
    diffs_ = [x for x in (e["meta"].get("repeat_op_pct", e["meta"].get("repeat_max_rel_diff_pct")) for e in extra + [main or {"meta": {}}]) if x is not None]
    res["repeat_max_rel_diff_pct_max"] = max(diffs_) if diffs_ else None
    res["repeat_pct_by_library"] = {e["meta"]["library"]: e["meta"].get("repeat_op_pct", e["meta"].get("repeat_max_rel_diff_pct")) for e in [main or {"meta": {}}] + extra if e["meta"].get("library")}
    res["violations_pooled"] = _pooled_violations(res, res["cross_dataset"])
    hy = hybrid_x25519(algs, extra)
    if hy:
        hq = [100 * hy["add_bytes"] / r["bytes"] for r in res["handshake"] if r["bytes"] and r["depth"] in (DEPTHS[0], DEPTHS[-1])]
        hy["handshake_extra_pct"] = {"min": round(min(hq), 1), "max": round(max(hq), 1)} if hq else None
        res["hybrid"] = hy
    from pipeline import config, limits
    lim = limits.analyse(algs, limits.load(papers_dir)) if config.CASE_STUDY else None
    if lim:
        res["protocol_limits"] = lim
    mem = load_memory(fise, papers_dir)
    if mem:
        res["memory"] = ram_selection(algs, mem)
    names = {a["name"] for a in algs}
    tabs = [ex["algs"] for ex in extra if names <= {a["name"] for a in ex["algs"]}]       # only tables that cover every algorithm are pooled
    if tabs:
        dr = table_draws(algs, tabs)
        res["empirical"] = {"further_tables": len(tabs), "tables": len(tabs) + 1, "tables_left_out": len(extra) - len(tabs), **grid_stability(algs, dr), "worst_case": worst_case(algs, tabs), "disagreement": disagreement(algs, dr, tabs)}
        for p in res["profiles"]:
            p["stability_empirical"] = _r3(stability(algs, dr, p["kind"], p["level"], p["max_bytes"], p["max_ms"], p["need_fips"], p["choice"]))
    return res, perf


OWN_META = ("library", "version", "commit", "cpu", "os", "compiler", "flags", "date", "min_seconds", "min_runs", "message_bytes")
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
        own = len(keys) == 1 and next(iter(keys)).lower().startswith("own:")
        meta = {}
        if own:                   # measured by the authors with tools/bench_liboqs.c; the conditions are in <file>.json
            mp = path.with_suffix(".json")
            if not mp.exists():
                raise ValueError(f"{path.name}: own measurements need {mp.name} (library, version, commit, cpu, os, compiler, flags, date, min_seconds, min_runs, message_bytes)")
            meta = json.loads(mp.read_text(encoding="utf-8"))
            miss = [k for k in OWN_META if k not in meta]
            if miss:
                raise ValueError(f"{mp.name}: missing {', '.join(miss)}")
            keys = set(keys)
        elif len(keys) == 1 and next(iter(keys)).lower().startswith("file:"):
            # the cite key is only known after extraction: "file:<part of the PDF name>" picks the sheet of that PDF
            part = next(iter(keys))[5:].strip().lower()
            hit = [f["cite_key"] for f in fise if part and part in str(f.get("source_file") or "").lower()]
            if len(hit) != 1:
                raise ValueError(f"{path.name}: 'file:{part}' matches {len(hit)} sources (the PDF must be in papers/ and extracted)")
            rows = [dict(r, cite_key=hit[0]) for r in rows]
            keys = {hit[0]}
        if len(keys) != 1 or not (own or keys <= known):
            raise ValueError(f"{path.name}: one cite_key per file, and it must be a source in the sheets (got {sorted(keys)})")
        try:
            algs = algorithms([(r["name"].strip(), r["level"], r["keygen_ms"], r["op1_ms"], r["op2_ms"], r["pk_bytes"], r["size_bytes"])
                               for r in rows], set())
        except (ValueError, KeyError) as e:
            raise ValueError(f"{path.name}: a number could not be read ({e})")
        out.append({"cite_key": keys.pop(), "page": rows[0]["page"].strip(), "file": path.name, "algs": algs, "own": own, "meta": meta})
    return out


DEPTHS = (1, 2, 3)


def handshake_options(algs, level, depth, need_fips=False):
    """All (KEM, SIG) pairs of a simplified handshake: the server sends a chain of `depth` certificates (one public key and one
    signature each, same signature scheme) and one signature that proves possession (depth + 1 signatures in all).
    bytes = pk(KEM) + ct(KEM) + depth * pk(SIG) + (depth + 1) * sig(SIG)
    ms    = enc + dec + sign + (depth + 1) * verify      (the signatures of the certificates are made offline)
    The level of a pair is the smaller of the two levels; with the FIPS requirement both parts must be covered."""
    out = []
    for k in (a for a in algs if a["kind"] == "KEM"):
        for g in (a for a in algs if a["kind"] == "SIG"):
            if min(k["level"], g["level"]) < level or (need_fips and not (k["fips"] and g["fips"])):
                continue
            out.append({"pair": f"{k['name']} + {g['name']}", "bytes": k["bytes"] + depth * g["pk_bytes"] + (depth + 1) * g["size_bytes"],
                        "ms": round(k["op_ms"] + g["op1_ms"] + (depth + 1) * g["op2_ms"], 6)})
    return out


def handshake_pick(opts, strategy="bytes-first"):
    if not opts:
        return None
    key = (lambda o: (o["bytes"], o["ms"], o["pair"])) if strategy == "bytes-first" else (lambda o: (o["ms"], o["bytes"], o["pair"]))
    return min(opts, key=key)


def handshake_table(algs):
    """For each minimum level and chain depth: the smallest pair (bytes first, then time), also with the FIPS requirement, and the
    pair that time-first would choose. The comparison has no budgets: it shows what the figures allow, not a deployment."""
    rows = []
    for lv, d in product(LEVELS, DEPTHS):
        r = {"level": lv, "depth": d}
        for tag, nf in (("", False), ("fips_", True)):
            o = handshake_options(algs, lv, d, nf)
            b, t = handshake_pick(o), handshake_pick(o, "time-first")
            r[tag + "best"] = b["pair"] if b else None
            r[tag + "bytes"] = b["bytes"] if b else None
            r[tag + "ms"] = round(b["ms"], 4) if b else None
            r[tag + "time_first"] = t["pair"] if t else None
        kg = {a["name"]: a["keygen_ms"] for a in algs}
        for tag in ("", "fips_"):                       # not in the time of the pair: a fresh KEM key per handshake would add it
            r[tag + "kem_keygen_ms"] = kg[r[tag + "best"].split(" + ")[0]] if r[tag + "best"] else None
        r["premium_pct"] = None if not (r["bytes"] and r["fips_bytes"]) else round(100 * (r["fips_bytes"] / r["bytes"] - 1), 1)
        rows.append(r)
    return rows


def handshake_agreement(primary, other):
    """Number of the 18 configurations (3 levels x 3 depths x with/without FIPS) in which another table gives the same best pair."""
    same = total = 0
    for lv, d, nf in product(LEVELS, DEPTHS, (False, True)):
        a, b = handshake_pick(handshake_options(primary, lv, d, nf)), handshake_pick(handshake_options(other, lv, d, nf))
        if a and b:
            total += 1
            same += a["pair"] == b["pair"]
    return {"same": same, "total": total}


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


def violations(primary, other):
    """Deploy the choice of the main table with the figures of another table: in how many grid cells does the chosen algorithm exceed a
    budget (time, bytes) or fall below the level? Only cells whose choice has a row in the other table are counted. A cell can break several
    budgets, so the causes can add up to more than the number of violated cells."""
    o = {a["name"]: a for a in other}
    out = {"cells": 0, "violated": 0, "time": 0, "bytes": 0, "level": 0}
    for kind, lv, b, t in product(("KEM", "SIG"), LEVELS, BYTES_GRID, MS_GRID):
        c = pick(feasible(primary, kind, lv, b, t))
        if not c or c not in o:
            continue
        r = o[c]
        bad = {"time": r["op_ms"] > t, "bytes": r["bytes"] > b, "level": r["level"] < lv}
        out["cells"] += 1
        out["violated"] += any(bad.values())
        for k, v in bad.items():
            out[k] += v
    return out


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
        viol = violations(primary, ex["algs"])
        ratios = sorted(round(a["op_ms"] / prim[a["name"]]["op_ms"], 4) for a in ex["algs"] if a["name"] in prim and prim[a["name"]]["op_ms"])
        common = sorted(a["name"] for a in ex["algs"] if a["name"] in prim)
        diffs = []
        for n in common:
            for fld, lab in (("pk_bytes", "public key"), ("size_bytes", "ciphertext" if prim[n]["kind"] == "KEM" else "signature"), ("level", "level")):
                exa = next(a for a in ex["algs"] if a["name"] == n)
                if prim[n][fld] != exa[fld]:
                    diffs.append({"name": n, "field": lab, "main": prim[n][fld], "other": exa[fld]})
        rho = {}
        for kind in ("KEM", "SIG"):
            names = [n for n in common if prim[n]["kind"] == kind]
            exm = {a["name"]: a for a in ex["algs"]}
            rho[kind] = {"n": len(names), "op_time": spearman([prim[n]["op_ms"] for n in names], [exm[n]["op_ms"] for n in names]),
                         "bytes": spearman([prim[n]["bytes"] for n in names], [exm[n]["bytes"] for n in names])}
        res.append({"cite_key": ex["cite_key"], "page": ex["page"], "algorithms": len(ex["algs"]), "common": len(common), "rank_corr": rho, "own": ex.get("own", False), "meta": ex.get("meta", {}), "names": sorted(a["name"] for a in ex["algs"]), "partial": len(common) < len(primary), "size_diffs": diffs,
                    "handshake": handshake_agreement(primary, ex["algs"]),
                    "violations": viol, "op_time_ratios": {"n": len(ratios), "min": ratios[0] if ratios else None, "max": ratios[-1] if ratios else None,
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



FIG_COLORS = ["0072B2", "E69F00", "009E73", "D55E00", "CC79A7", "56B4E9", "F0E442", "999999", "8C564B", "1B9E77", "7570B3", "E7298A", "66A61E", "A6761D"]


def grid_figure(res, number=1):
    """Heatmap of the scenario grid as a self-contained TikZ block (no external file, so nothing else has to be uploaded): one panel per kind and
    minimum level, byte budget to the right, time budget upwards, one colour per selected algorithm. A dot marks a cell where the FIPS requirement
    changes the choice, a cross a cell where it leaves no choice, blank a cell with no feasible algorithm. Returns '' without a grid."""
    grid = res.get("grid") or []
    if not grid:
        return ""
    names = sorted({g[k] for g in grid for k in ("choice", "choice_fips") if g.get(k)})
    col = {n: f"pq{chr(97 + i)}" for i, n in enumerate(names)}
    L = [r"```tikz", r"\begin{figure}[htbp]", r"\centering\scriptsize", r"\begin{tikzpicture}[x=0.30cm,y=0.22cm]"]
    L += [rf"\definecolor{{{col[n]}}}{{HTML}}{{{FIG_COLORS[i % len(FIG_COLORS)]}}}" for i, n in enumerate(names)]
    L += [r"\def\c#1#2#3{\fill[#3](#1,#2)rectangle++(1,1);}", r"\def\d#1#2#3{\fill[#3](#1+.28,#2+.25)rectangle++(.44,.5);}",
          r"\def\x#1#2{\draw[black,line width=.5pt](#1+.2,#2+.2)--++(.6,.6)(#1+.2,#2+.8)--++(.6,-.6);}"]
    nb, nm = len(BYTES_GRID), len(MS_GRID)
    cells = {(g["kind"], g["level"], g["max_bytes"], g["max_ms"]): g for g in grid}
    for r_, kind in enumerate(("KEM", "SIG")):
        for c_, lv in enumerate(LEVELS):
            ox, oy = round(c_ * (nb + 2.2), 1), round(-r_ * (nm + 3.0), 1)
            L.append(rf"\begin{{scope}}[shift={{({ox:.1f},{oy:.1f})}}]")
            body, marks = [], []
            for bi, b in enumerate(BYTES_GRID):
                for ti, t in enumerate(MS_GRID):
                    g = cells.get((kind, lv, b, t))
                    if not g or not g.get("choice"):
                        continue
                    body.append(rf"\c{{{bi}}}{{{ti}}}{{{col[g['choice']]}}}")
                    if g.get("choice_fips") is None:
                        marks.append(rf"\x{{{bi}}}{{{ti}}}")
                    elif g["choice_fips"] != g["choice"]:
                        marks.append(rf"\d{{{bi}}}{{{ti}}}{{{col[g['choice_fips']]}}}")
            L += ["".join(body), "".join(marks)]
            L += [rf"\draw[gray,line width=.3pt](0,0)rectangle({nb},{nm});", rf"\node[above] at ({nb / 2},{nm}) {{{kind}, L{lv}+}};"]
            if r_ == 1:
                L.append(rf"\node[below] at ({nb / 2},0) {{bytes $\rightarrow$}};")
            if c_ == 0:
                L.append(rf"\node[rotate=90,above] at (0,{nm / 2}) {{time $\rightarrow$}};")
            L.append(r"\end{scope}")
    ly0 = -(nm + 3.0) - 2.6
    for i, n in enumerate(names):
        x, y = (i % 3) * (nb + 2.2), ly0 - (i // 3) * 1.5
        L.append(rf"\fill[{col[n]}]({x:g},{y:g})rectangle++(.9,.9);\node[right] at ({x + .9:g},{y + .45:g}) {{{n}}};")
    L += [r"\end{tikzpicture}",
          rf"\caption{{Algorithm selected in each cell of the grid (byte budget {_fmt(BYTES_GRID[0])} to {_fmt(BYTES_GRID[-1])} B to the right, time budget {_fmt(MS_GRID[0])} to {_fmt(MS_GRID[-1])} ms upwards). The small square shows the choice with the FIPS requirement when it differs, a cross that the requirement leaves no choice, a blank cell that no algorithm is feasible. Computed by the model.}}",
          r"\end{figure}", r"```"]
    return "\n".join(L)


# ----------------------------------------------------------------------------- Markdown built from results.json
def _pooled_violations(res, cd):
    """Sum of the violation counts over the tables that are pooled (those that contain every algorithm of the main table)."""
    tot = {"cells": 0, "violated": 0, "time": 0, "bytes": 0, "level": 0}
    for c in cd:
        if not c.get("partial"):
            for k in tot:
                tot[k] += c["violations"][k]
    return tot


def _broken_text(res):
    """Which example choices exceed their time budget with the times of a further table (one sentence per table)."""
    by = {}
    for x in res.get("profiles_broken_by_other_tables") or []:
        if x["need_fips"] and any(y["profile"] == x["profile"] and y["kind"] == x["kind"] and y["choice"] == x["choice"] and not y["need_fips"]
                                  for y in res["profiles_broken_by_other_tables"] if y["table"] == x["table"]):
            continue                                                  # the same algorithm with and without the requirement: said once
        by.setdefault("our second table" if x["own"] else x["table"], []).append(x)
    if not by:
        return []
    parts = [f"with the times of {t}, " + ", ".join(f"{x['choice']} in '{x['profile']}' needs {x['ms']:g} ms (budget {_fmt(x['max_ms'])} ms)" for x in xs) for t, xs in by.items()]
    return ["The choices do not hold on every table: " + "; ".join(parts) + ".", ""]


def _budget_text(bs):
    """Which budget causes the changes of the +-20 % test, and for which algorithms."""
    if not bs["any_changes"]:
        return ""
    who = list(bs["changed_choices"].items())
    names = f"the algorithm concerned is {who[0][0]}" if len(who) == 1 else "the algorithms concerned are " + _and(f"{k} ({v})" for k, v in who)
    if bs["by_time"] == 0 or bs["by_bytes"] == 0:
        return f"; all {bs['any_changes']} are changes of the {'byte' if bs['by_bytes'] else 'time'} budget, and {names}"
    return f"; the change of the byte budget does this in {bs['by_bytes']} cells and the change of the time budget in {bs['by_time']}, and {names}"


def _swap_text(sg):
    """What time-first chooses instead, from the counts of the grid."""
    sw = sorted(sg.get("time_first_swaps", {}).items(), key=lambda x: (-x[1], x[0]))
    if not sw:
        return "The priority between bytes and operation time therefore matters in the cells where the strategies differ."
    return ("The priority between bytes and operation time therefore decides these cells. Time-first replaces "
            + _and(f"{k.split(' -> ')[0]} by {k.split(' -> ')[1]} in {n}" for k, n in sw) + " cells: the smaller signature scheme is the slower one in this table.")


def _handshake_time_text(hs):
    """The time side of the FIPS premium and the KEM key generation that the pair's time leaves out."""
    both = [r for r in hs if r["ms"] is not None and r["fips_ms"] is not None]
    fast = sum(r["fips_ms"] < r["ms"] for r in both)
    t = f"The pair with FIPS needs less operation time than the smallest pair in {'all ' + str(fast) if fast == len(both) else str(fast) + ' of the ' + str(len(both))} combinations of level and depth. " if fast else ""
    kg = [r["kem_keygen_ms"] for r in hs if r.get("kem_keygen_ms") is not None]
    return t + (f"Key generation is not counted; a fresh KEM key per handshake adds {_fmt(min(kg))} to {_fmt(max(kg))} ms. " if kg else "")


def _machine(m):
    """'Intel ... (one pinned core, inside a virtual machine, Ubuntu 26.04 LTS)': one pair of brackets."""
    cpu = m["cpu"].replace("inside a virtual machine or container", "inside a virtual machine")
    return f"{cpu[:-1]}, {m['os']})" if cpu.endswith(")") else f"{cpu} ({m['os']})"


def _measured_text(m, noun):
    """Conditions of a table measured by the authors."""
    return (f"Measurements for this {noun}: {m['library']} {m['version']} (commit {str(m['commit'])[:10]}) was built with {m['compiler']} ({m['flags']}) and run in one thread on {_machine(m)}. "
            f"Each operation ran for at least {_fmt(m['min_seconds'])} s and at least {m['min_runs']} runs after a warm-up; the table gives the median; signatures cover a message of {m['message_bytes']:,} bytes; sizes are those the library reports. "
            + _conditions(m))


def _conditions(m, short=False):
    """What was and was not controlled, from the metadata of the measurement (tools/measure.sh writes it; older files mean: a virtual machine, two runs)."""
    vm, fixed, n = m.get("virtual_machine", True), m.get("clock_fixed", False), m.get("runs", 2)
    many = "Two runs" if n == 2 else f"The medians of {n} runs"
    t = ""
    if m.get("repeat_op_pct") is not None:                     # files of tools/measure.sh: the times the model uses, and key generation apart
        t = f"The operation times (encapsulation plus decapsulation, or signing plus verification) of any two of the {n} runs differ by at most {m['repeat_op_pct']} %"
        t += "" if short else " (difference divided by the smaller value; this is not a coefficient of variation)"
        t += f"; key generation, which the model does not use, differs by up to {m['repeat_keygen_pct']} %. The table gives the median over the runs. "
    elif m.get("repeat_max_rel_diff_pct") is not None:
        t = (f"{many} differ by at most {m['repeat_max_rel_diff_pct']} %, computed in the same way. " if short else
             f"{many} on the same machine differ by at most {m['repeat_max_rel_diff_pct']} %, computed per operation as the {'difference of the two medians' if n == 2 else 'largest difference of two medians'} divided by the smaller one; this is not a coefficient of variation. ")
        t += "" if n == 2 else "The table gives the median over the runs. "
    if short:
        return t
    t += ("The process ran on one pinned core with turbo off and the performance governor. " if fixed else
          "CPU frequency scaling and other workloads of the host were not controlled" + (" and the machine was not restarted between the runs. " if vm else ". "))
    return t + ("The machine is a shared virtual machine, so the times are exploratory." if vm else "The system ran directly on the hardware, without a virtual machine; the times describe this one machine.")


def _survey_text(sv, every):
    """What the reader must know about the table of the survey: rows from different papers, sizes that are not those of the standard."""
    refs, out = sv.get("row_references") or {}, []
    if len(refs) > 1:
        out.append("The table of " + sv["cite_key"] + " attaches different references to its rows (" + "; ".join(f"{_short(v, every)}: entry {k.strip('[]')}" + (" in the reference list of that survey" if i == 0 else "") for i, (k, v) in enumerate(refs.items()))
                   + ") and does not state the hardware, so its times may come from different machines and a comparison between its rows is uncertain. ")
    d = [x for x in sv.get("standard_size_diffs") or [] if x["table"] != x["standard"]]
    if d:
        out.append("Its signature sizes differ from the published standard for " + _and(f"{x['name']} ({x['table']:,} against {x['standard']:,} bytes)" for x in d) + ". ")
    return "".join(out).strip()


def measured_tables(res, noun="paper", first_table=1):
    """Tables 1 and 2 when the main table is measured by the authors, with the conditions of the measurement."""
    from pipeline import method
    rows = [(a["name"], a["level"], _ms(a["keygen_ms"]), _ms(a["op1_ms"]), _ms(a["op2_ms"]), f"{a['pk_bytes']:,}", f"{a['size_bytes']:,}") for a in res["algorithms"]]
    m = res["source"]["meta"]
    tail = " A Falcon signature has a variable length and the library reports its maximum." if any(a["family"] == "FALCON" for a in res["algorithms"]) else ""
    return "\n".join(["### Measured performance of the algorithms", "",
                      _measured_text(m, noun) + tail + " Key-encapsulation mechanisms are compared only with each other, and signature schemes only with each other. "
                      "All rows come from one library on one machine, so they can be compared with each other; they do not describe other machines.", "",
                      method.two_tables(rows, first_table, f"Measured performance of key-encapsulation mechanisms ({m['library']} {m['version']})",
                                        f"Measured performance of signature schemes ({m['library']} {m['version']})")])


def _ms(x):
    return f"{x:,.1f}" if x >= 100 else f"{x:.2f}" if x >= 1 else f"{x:.4f}"


def writer_facts(res):
    """Facts for the sections and the abstract that a language model writes: the statements it got wrong or overstated in earlier drafts, computed here."""
    src, fe, sg, em = res["source"], res["fips_effect"], res["strategies"], res.get("empirical")
    L = ["FACTS (computed by the code; they override any general rule above; copy the numbers, never say more than this):"]
    if src.get("own"):
        m = src["meta"]
        L.append(f"- The MAIN table (Tables 1 and 2) was MEASURED for this paper with {m['library']} {m['version']} on one {'virtual machine' if m.get('virtual_machine', True) else 'machine (no virtual machine)'}; it is not a table reported by a source. "
                 f"The table of {src['survey']['cite_key']} is one of the further tables. Do not write that the selections are computed from reported figures of a source.")
    L.append("- The rule keeps the feasible algorithms and takes the smallest one. " + (f"In {sg['choice_is_smallest_of_level']} of {sg['cells_feasible']} cells that is the smallest algorithm of the level. " if "choice_is_smallest_of_level" in sg else "") + "Do not present the rule itself as new.")
    fk = (res.get("fips_effect_by_kind") or {}).get("SIG")
    if fk:
        L.append(f"- FIPS requirement, signature cells: {fk['choice_changed']} of {fk['feasible_without_fips']} move to a FIPS scheme and {fk['became_infeasible']} keep NO choice. Whenever you say that it changes the choice, also say how many cells keep none.")
    d = sg["differ_from_bytes_first"]
    L.append(f"- Other strategies differ from the rule in {d['time-first']} (time-first), {d['weighted-sum']} (weighted sum) and {d['TOPSIS']} (TOPSIS) of {sg['cells_feasible']} cells."
             + (" This is a main finding: byte priority and time priority do not choose the same signature scheme." if any(d.values()) else ""))
    if em:
        dg = em["disagreement"]
        k = dg["by_kind"]
        L.append(f"- Agreement: {em['cells_unanimous']} of {em['cells']} cells are unanimous over {em['further_tables']} further tables with all algorithms; {em['tables_left_out']} tables without some algorithms are NOT part of this number. "
                 + "; ".join(f"{n}: mean {v['mean']}, lowest {v['min']}" for n, v in k.items()) + ". Give the signature value next to the overall mean. "
                 f"{dg['also_lost_in_worst_case']} of the {dg['not_unanimous_cells']} cells that are not unanimous are also changed by the worst-case rule: this is one finding, not two.")
    if res.get("repeat_max_rel_diff_pct_max") is not None:
        L.append(f"- Repeated runs of the SAME build on the same machine differ, in the times the model uses, by up to " + ", ".join(f"{v} % ({k})" for k, v in res.get("repeat_pct_by_library", {}).items()) + f". Always name the library with its own value; never use the larger value of key generation. This is run-to-run variation. It is not evidence of a difference between implementations.")
    pl = res.get("protocol_limits")
    if pl:
        n = pl["combinations"]
        L.append("- Case study with PUBLISHED limits (not chosen by the authors) on the first flight of the server; of " + str(n) + " combinations of level and chain depth these fit: "
                 + "; ".join(f"{x['name']} ({x['bytes']:,} bytes {x['cite_key']}): {pl['fits'][x['short']]['any']} without and {pl['fits'][x['short']]['fips']} with the FIPS requirement" for x in pl["limits"])
                 + ". This is the most practical result: name it in the abstract (without citation), the contributions, the discussion and the conclusion. The flight leaves out framing, so meeting a limit in the model is necessary, not sufficient.")
    rs = res.get("run_sensitivity")
    if rs:
        L.append(f"- With each single run as main table the choice differs in at most {rs['changed_max']} of {rs['cells']} cells: say this next to the run-to-run difference.")
    br = [x for x in res.get("profiles_broken_by_other_tables") or [] if x["kind"] == "KEM" and not x["need_fips"]]
    if br:
        L.append(f"- The choices do not carry over to microcontrollers: with {br[0]['table']} {br[0]['choice']} needs {br[0]['ms']:g} ms where the profile allows {_fmt(br[0]['max_ms'])} ms.")
    L.append("- The times of a profile are encapsulation + decapsulation (or signing + verification). A key-exchange time of a source that includes key generation is another quantity: never compare it with a budget.")
    if src.get("own"):
        L.append("- The Comparative Analysis describes the SOURCES only: no result of the model, no agreement share, no FIPS count in it. Threats to validity: the main table is measured by the authors on one virtual machine (not 'reported figures').")
    L.append("- The abstract has no citations. Do not write 'optimal' or 'robust'. The model computes, it does not prove or demonstrate.")
    L.append("- Related work: name every source of the sheets that already recommends algorithms per device class or scenario and say in one sentence what this paper computes beyond it. Never write that no selection aid exists.")
    return "\n".join(L)


def _short(names, every):
    """'ML-DSA-44, ML-DSA-65, ML-DSA-87' -> 'all ML-DSA sets' when the list holds every set of that family; other names stay."""
    fam = lambda n: n.rsplit("-", 1)[0]
    out = []
    for n in names:
        whole = [x for x in every if fam(x) == fam(n)]
        lab = f"all {fam(n)} sets" if len(whole) > 1 and set(whole) <= set(names) else n
        if lab not in out:
            out.append(lab)
    return ", ".join(out)


def _sets(names, every):
    """The same list as text: 'all FALCON and HQC sets', 'ML-DSA-65, all SLH-DSA sets and all HQC sets'."""
    labs = _short(names, every).split(", ")
    if len(labs) > 1 and all(x.startswith("all ") and x.endswith(" sets") for x in labs):
        labs = [x[4:-5] for x in labs]
        return "all " + ", ".join(labs[:-1]) + " and " + labs[-1] + " sets"
    return _and(labs)


def _and(items):
    items = list(items)
    return ", ".join(items[:-1]) + " and " + items[-1] if len(items) > 1 else "".join(items)


def _lab(c):
    """Label of a further table: its citation, or 'This work' for the measurements made for the paper."""
    n = f"This work ({c['meta'].get('library', 'measured')} {c['meta'].get('version', '')})" if c.get("own") else c["cite_key"]
    return n + " (not pooled)" if c.get("partial") else n


COMPACT = (
    (r"This paper adds a small decision model on top of the review\. It takes (.*?), and asks a practical question: given hard constraints of a deployment, which algorithm is left\.", r"The model takes \1, and asks which of them a deployment with hard constraints can use."),
    (r" The stability of a choice is the share of draws with the same choice as the unperturbed data; a profile with no feasible algorithm has no stability value \(n/a\)\. The FIPS flag does not depend on times\.", " The stability of a choice is the share of draws that keep it (n/a without a feasible algorithm)."),
    (r"These distributions are assumptions that show sensitivity, not estimates of the probability of a choice on real hardware; with ([\d,]+) draws the standard error is at most ([\d.]+), and the seed is fixed \((\d+)\)\.", r"These spreads are assumptions, not estimates for real hardware; the standard error is at most \2 and the seed is \3."),
    (r" It does not say that an implementation has been validated or that a deployment is authorized, and it is not an assessment of regulatory approval\.", " It does not say that an implementation is validated or a deployment authorized."),
    (r"TOPSIS scales each criterion over \$S\$ by its Euclidean norm, applies the weight 0\.5, takes the best value of each criterion as the ideal point and the worst as the anti-ideal point, and returns the largest (\$[^$]+\$), where [^.]*? are the distances to these two points\. In all four, ties go to the smaller \$b\(a\)\$, then to the name; scores are compared within one deployment only\.",
     r"TOPSIS uses Euclidean normalisation over $S$, weights of 0.5 and the distances $d^{+}$ and $d^{-}$ to the best and the worst values, and returns the largest \1. Ties go to the smaller $b(a)$, then to the name."),
    (r"This extension is a simplified model, not a protocol specification: a server sends", "In this simplified model a server sends"),
    (r" The chain depth is an assumption\. Framing, extensions, revocation data and the root certificate are ignored, so the bytes are lower bounds\.", " Framing, extensions, revocation data and the root certificate are ignored, so the bytes are lower bounds."),
    (r"“Rows” counts all rows of a table and “In main” those whose name also occurs in the main table .*?\(exact match; SPHINCS\+ variants with SHAKE are named SLH-DSA-\*\)\. The same levels, budgets, FIPS flags \(by family\) and rule were applied to every table, each with its own set \$A\$\. The sources differ in hardware, library, version, compiler settings and message size, so the comparison shows how the rule reacts to different published figures, not how one machine behaves\.",
     "“In main” counts the rows whose name also occurs in the main table (SPHINCS+ with SHAKE is named SLH-DSA-*). Every table keeps its own sizes. The sources differ in hardware, library and message size, so the comparison shows how the rule reacts to different figures, not how one machine behaves."),
    (r" \(encapsulation plus decapsulation, or signing plus verification\) of any two of the (\d+) runs differ by at most ([\d.]+) %; key generation, which the model does not use, differs by up to", r" of any two of the \1 runs differ by at most \2 %, those of key generation by up to"),
    (r" These figures describe the disagreement between sources, not the variation of one system\.", ""),
    (r"Where it provides the same algorithm, its sizes and levels equal those of the main table\.\n+", ""),
    (r" Each table is used whole, so no draw mixes machines; with so few tables the shares take few values\.", " Each table is used whole."),
    (r"A source that reports the total RAM of (\d+) of the (\d+) algorithms (\[[^\]]+\]) allows a further constraint: the total RAM, that is the peak stack of the cryptographic call \(stack painting\) plus the buffers of keys and ciphertext or signature, must not exceed a budget\. It excludes the interrupt stack, the runtime, the C library and the application\. It was measured for reference C on a Cortex-M0\+ \(RP2040\); optimised implementations were not measured\.",
     r"One source reports the total RAM (peak stack plus the buffers of keys and ciphertext or signature) of \1 of the \2 algorithms \3, for reference C on a Cortex-M0+."),
)


def _compact(text):
    import re
    for rx, new in COMPACT:
        text = re.sub(rx, new, text, flags=re.S)
    return text


def _ram_sentence(mm):
    """The RAM table as one sentence: the smallest budget of the list under which each kind and level has a choice."""
    parts, never = [], []
    for k in ("KEM", "SIG"):
        for lv in LEVELS:
            hit = next((x for x in mm["rows"] if x["kind"] == k and x["level"] == lv and x["choice"]), None)
            parts.append(f"{hit['ram_kib']} KiB for {k} L{lv}+ ({hit['choice']})") if hit else never.append(f"{k} L{lv}+")
    return (f"With RAM budgets of {', '.join(str(b) for b in mm['budgets'])} KiB and no other budget, the smallest one that leaves a choice is " + ", ".join(parts)
            + (f"; none is enough for {', '.join(never)}" if never else "") + ". ")


def _cells_text(rows):
    """'FALCON-1024 at 0.5 ms (8) and, all at 0.1 ms, ML-DSA-44 (4) and ML-KEM-512 (6)'."""
    by = {}
    for x in rows:
        by.setdefault(x["max_ms"], []).append(x)
    one = [f"{x['choice']} at {_fmt(ms)} ms ({x['cells']})" for ms, xs in by.items() if len(xs) == 1 for x in xs]
    many = [f"all at {_fmt(ms)} ms, " + _and(f"{x['choice']} ({x['cells']})" for x in xs) for ms, xs in by.items() if len(xs) > 1]
    if len(many) == 1 and one:
        return ", ".join(one) + " and, " + many[0]
    return "; ".join(one + many)


def _one_finding(em):
    """Agreement per kind, and the sentence that the table swap and the worst-case rule point at the same cells."""
    dg = em.get("disagreement")
    if not dg:
        return ""
    k = dg["by_kind"]
    t = " By kind, the mean share is " + " and ".join(f"{v['mean']:.3f} for {'key encapsulation' if n == 'KEM' else 'signatures'}" for n, v in k.items()) + "."
    if dg["not_unanimous"]:
        cells = _cells_text(dg["not_unanimous"])
        t += (f" The cells that are not unanimous are {cells}; "
              f"{'all ' + str(dg['not_unanimous_cells']) if dg['also_lost_in_worst_case'] == dg['not_unanimous_cells'] else str(dg['also_lost_in_worst_case']) + ' of these ' + str(dg['not_unanimous_cells'])} cells are also lost under the worst-case rule, so both analyses show the same dependence on the time budget.")
    return t


NUMBER = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine"}


def _stv(p):
    v = [p["stability"], p["stability_stress"], p["stability_uniform"]] + ([p["stability_empirical"]] if "stability_empirical" in p else [])
    return " / ".join(_st(x) for x in v)


def _st(x):
    return "n/a" if x is None else f"{x:.2f}"


def _fmt(v):
    if v is None:
        return "n/a"
    return f"{v:,}" if isinstance(v, int) else (f"{v:g}")


def _never(names, after=False, every=()):
    lead = "the algorithms never selected are" if after else "Algorithms never selected in any cell of the grid are"
    if not names:
        return "every algorithm is selected in at least one cell." if after else "every algorithm is selected in at least one cell."
    return f"{lead} {_and(_short(names, every).split(', '))}."


def sections(res, noun="paper", first_table=4):
    """Two sections written by code from results.json: 'Decision Model' and 'Evaluation'. No model, no re-typing."""
    src = res["source"]
    own_main = bool(src.get("own"))
    cite = "Table 1 and Table 2, measured for this " + noun if own_main else f"[{src['cite_key'].strip('[]')}, p. {src['page']}]"
    n = len(res["algorithms"])
    every = [a["name"] for a in res["algorithms"]]
    kems = sum(a["kind"] == "KEM" for a in res["algorithms"])
    own_t = any(c.get("own") for c in res.get("cross_dataset") or [])
    model = [
        "## Decision Model", "",
        f"This {noun} adds a small decision model on top of the review. It takes the {n} parameter sets "
        f"({kems} key-encapsulation mechanisms and {n - kems} signature schemes) of "
        + ("" if own_main else "the performance table in ") +
        f"{cite}, and asks a practical question: given hard constraints of a deployment, which algorithm is left. "
        + ("The selections below use only these figures; the tables of other sources and a second library are used only in the comparison of tables. " if own_main else
           f"The selections below use only the figures reported in that table; the measurements made for this {noun} are used only in the comparison of tables. "
           if own_t else f"The model uses only the figures reported in that table. No timing was measured for this {noun}. ")
        + ("" if own_main else "The table does not state the hardware or implementation behind its times."), "",
        "A deployment is described by four constraints: a minimum NIST security level, a budget for the bytes sent, a "
        "budget for the time of the two operations done on every use, and optionally the requirement that a FIPS "
        "standard for the algorithm exists among the reviewed sources. Bytes are the public key plus the ciphertext "
        "(key encapsulation) or the public key plus the signature (signatures). Operation time is encapsulation plus "
        "decapsulation, or signing plus verification. Key generation time is kept apart. "
        + ("" if res.get("protocol_limits") else "An algorithm is feasible when it meets every constraint; among the feasible ones the rule selects the smallest number of bytes and, on a "
        "tie, the smaller operation time. Key encapsulation mechanisms and signatures are never compared with each other."), "",
        ("Times differ between machines and runs" if own_main else "The hardware behind the table is unknown") + f", so each of the three reported times of an algorithm (key generation and the two operation times) is multiplied, in each of "
        f"{res['draws']:,} draws, by an independent log-uniform factor between 1/{_fmt(res['spread_factor'])} and {_fmt(res['spread_factor'])}; sizes stay exact. "
        f"The stability of a choice is the share of draws with the same choice as the unperturbed data; a profile with no feasible algorithm has no stability value (n/a). "
        f"The FIPS flag does not depend on times. A stress run uses factors between 1/{_fmt(res['stress_factor'])} and {_fmt(res['stress_factor'])}, a third run a uniform factor between 1/{_fmt(res['spread_factor'])} and {_fmt(res['spread_factor'])}. "
        f"These distributions are assumptions that show sensitivity, not estimates of the probability of a choice on real hardware; with {res['draws']:,} draws the standard error is at most {res['stability_se_max']:g}, and the seed is fixed ({res['seed']}). "
        "The budgets of the four example profiles are illustrative values chosen by the authors, not measured deployments.", ""]
    cov = sorted({a["name"] for a in res["algorithms"] if a.get("fips")})
    nof = sorted({a["name"] for a in res["algorithms"] if not a.get("fips")})
    fipsdef = ("The flag is true for " + (_sets(cov, every) if cov else "no algorithm") + ", which are covered by FIPS 203, 204 or 205 among the reviewed sources, and false for "
               + (_sets(nof, every) if nof else "no algorithm") + ". The flag records only this coverage by the standards. It does not say that an implementation "
               "has been validated or that a deployment is authorized, and it is not an assessment of regulatory approval.")
    lvl_diff = [a for a in res["algorithms"] if a.get("level_source") not in (None, a["level"])]
    lvl_note = (" The main table lists " + ", ".join(f"{a['name']} as level {a['level_source']}" for a in lvl_diff) + "; the standards give category "
                + ", ".join(f"{a['level']} for {a['name']}" for a in lvl_diff) + ", which the model uses (this changes no choice at the minimum levels of the grid).") if lvl_diff else ""
    formal = [
        "### Formal definition", "",
        "Let $A$ be the set of algorithms of one kind (key encapsulation or signature). Each algorithm $a$ has a NIST level "
        r"$\ell(a)$, a size $b(a)$ in bytes, an operation time $t(a)$ in milliseconds and a flag $f(a)$. " + fipsdef + lvl_note + " A deployment is a tuple "
        "$(L, B, T, F)$ of a minimum level, a byte budget, a time budget and a Boolean $F$ that switches the FIPS requirement on. "
        r"The feasible set is $S = \{a \in A : \ell(a) \ge L,\ b(a) \le B,\ t(a) \le T,\ F \Rightarrow f(a)\}$. If $S$ is empty there is no choice. "
        "Otherwise the rule returns the element of $S$ with the smallest pair $(b(a), t(a))$ in lexicographic order, ties broken by name.", "",
        "The alternatives use the same set $S$. Time-first returns the smallest pair $(t(a), b(a))$. The weighted sum scales $b$ and $t$ over $S$ to $[0, 1]$ by min-max (to 0 when all values are equal), giving $b'$ and $t'$, "
        r"and returns the smallest $0.5\,b'(a) + 0.5\,t'(a)$. TOPSIS scales each criterion over $S$ by its Euclidean norm, applies the weight 0.5, takes the best value of each criterion as the ideal point and the worst as the anti-ideal point, "
        "and returns the largest $d^{-}/(d^{+} + d^{-})$, where $d^{+}$ and $d^{-}$ are the distances to these two points. In all four, ties go to the smaller $b(a)$, then to the name; scores are compared within one deployment only.", ""]
    cdk = [_lab(c).replace(" (not pooled)", "") for c in res.get("cross_dataset") or []]
    if cdk:
        cited_ = [c["cite_key"].strip("[]") for c in res["cross_dataset"] if not c["own"]]
        own_ = ["our own " + " ".join(x for x in (c["meta"].get("library"), c["meta"].get("version")) if x) + " measurements" for c in res["cross_dataset"] if c["own"]]
        which = _and(([f"{NUMBER.get(len(cited_), len(cited_))} from [{'; '.join(cited_)}]"] if cited_ else []) + own_)
        formal.append(f"The selections are computed from the main table only; {len(cdk)} further tables ({which}) are used for the comparison of tables.")
        formal.append("")
    prof = ["| Profile | Kind | Constraints | Choice | Stability | Choice with FIPS | Stability |", "|---|---|---|---|---|---|---|"]
    by = {}
    for p in res["profiles"]:
        by.setdefault((p["profile"], p["kind"]), {})[p["need_fips"]] = p
    for (name, kind), d in by.items():
        p0, p1 = d[False], d[True]
        prof.append(f"| {name} | {kind} | L{p0['level']}+, {_fmt(p0['max_bytes'])} B, {_fmt(p0['max_ms'])} ms | "
                    f"{p0['choice'] or 'none'} | {_stv(p0)} | "
                    f"{p1['choice'] or 'none'} | {_stv(p1)} |")
    g = res["grid_size"]
    wins = ", ".join(f"{n_} {c}" for n_, c in sorted(((c, n_) for n_, c in res["grid_wins"].items() if n_ != "none"), reverse=True))
    fe = res["fips_effect"]
    sg = res["strategies"]
    d1, d2 = sg["differ_from_bytes_first"], sg["differ_from_bytes_first_fips"]
    strat = (f"They differ from the rule in {d1['time-first']}, {d1['weighted-sum']} and {d1['TOPSIS']} of {sg['cells_feasible']} cells respectively "
             + (f"({d2['time-first']}, {d2['weighted-sum']} and {d2['TOPSIS']} of {sg['cells_feasible_fips']} with the FIPS requirement). " if any(d2.values()) else
                f"(in none of the {sg['cells_feasible_fips']} cells with the FIPS requirement). ")
             + (f"In {sg['choice_dominates_all']} of the {sg['cells_feasible']} cells ({sg['choice_dominates_all_fips']} of {sg['cells_feasible_fips']} with FIPS) the chosen algorithm is at least as good as every other feasible one on both bytes and operation time, "
                f"and in {sg['choice_strict']} ({sg['choice_strict_fips']}) strictly better than each competitor on one of them, so every strategy that prefers smaller values must choose it. "
                "The agreement follows from dominance in this table and does not show that the strategies are equivalent."
                if not any(d1.values()) and not any(d2.values()) else
                _swap_text(sg)))
    nofips = sorted({a["family"] for a in res["algorithms"] if not a["fips"]})
    lim = res.get("protocol_limits")
    more = 1 if lim else 0
    t2, th, tl, t4, t5 = first_table, first_table + 1, first_table + 2, first_table + 2 + more, first_table + 3 + more      # Table of the limits and the Pareto table were dropped to keep the paper within its pages
    hs = res.get("handshake") or []
    hs_text = []
    hs = [r for r in hs if r["best"]]                       # levels with no feasible pair have nothing to show
    pr = [r["premium_pct"] for r in hs if r["premium_pct"] is not None]
    if hs and pr:
        same_tf = sum(r["best"] == r["time_first"] for r in hs) + sum(r["fips_best"] == r["fips_time_first"] for r in hs)
        hs_rows = ["| Level | Chain depth | Smallest pair (bytes, ms) | Smallest pair with FIPS (bytes, ms) | Extra bytes with FIPS |", "|---|---|---|---|---|"]
        for r in (x for x in hs if x["depth"] in (DEPTHS[0], DEPTHS[-1])):
            f = lambda b_, n_, m_: "none" if not b_ else f"{b_} ({n_:,}, {_fmt(m_)})"
            hs_rows.append(f"| L{r['level']}+ | {r['depth']} | {f(r['best'], r['bytes'], r['ms'])} | {f(r['fips_best'], r['fips_bytes'], r['fips_ms'])} | "
                           f"{'n/a' if r['premium_pct'] is None else str(r['premium_pct']) + ' %'} |")
        hs_text = [
            "### Handshake extension", "",
            "A handshake needs a key encapsulation and a signature. This extension is a simplified model, not a protocol specification: a server sends a chain of $d$ certificates, each with one public key and one signature of the same scheme, "
            "and one more signature that proves possession of its key ($d+1$ signatures in all). "
            r"The bytes of a pair are $\mathrm{pk}_{\mathrm{KEM}} + \mathrm{ct}_{\mathrm{KEM}} + d\,\mathrm{pk}_{\mathrm{SIG}} + (d+1)\,\mathrm{sig}_{\mathrm{SIG}}$, its time is $\mathrm{enc} + \mathrm{dec} + \mathrm{sign} + (d+1)\,\mathrm{verify}$, "
            "its level is the smaller of the two levels, and with the FIPS requirement both parts must be covered. The chain depth is an assumption. "
            "Framing, extensions, revocation data and the root certificate are ignored, so the bytes are lower bounds.", "",
            f"Table {th} gives, per level and for chain depth {DEPTHS[0]} and {DEPTHS[-1]} (depth {DEPTHS[1]} lies between), the pair with the fewest bytes, with and without the FIPS requirement. "
            f"Requiring coverage by a FIPS among the reviewed sources adds {min(pr)} % to {max(pr)} % to the bytes of the smallest pair, " + ("because the smallest signature scheme, FALCON, is not covered by a FIPS among the reviewed sources. " if all(r["best"] and "FALCON" in r["best"] for r in hs) else "")
            + f"Time-first chooses the same pair as bytes-first in {same_tf} of the {2 * len(hs)} configurations. "
            + _handshake_time_text(hs) + "The chain depth changes the number of bytes but does not change the pair on these figures.", "",
            f"Table {th}: Smallest handshake pair per level and chain depth, computed by the model", "", *hs_rows, ""]

    hy = res.get("hybrid")
    if hy:
        hr = hy["rows"]
        hp = hy.get("handshake_extra_pct")
        hs_text += [
            f"*Hybrid key exchange.* Combining ML-KEM with X25519 adds {hy['add_bytes']} bytes, {min(r['bytes_pct'] for r in hr)} % to {max(r['bytes_pct'] for r in hr)} % of the bytes of ML-KEM"
            + (f" and {hp['min']} % to {hp['max']} % of those of the smallest handshake pair" if hp else "") + f", and removes the ML-KEM choice in {hy['cells_lost_bytes']} of the {hy['cells_with_ml_kem']} cells that have one. "
            f"In the OpenSSL table (X25519: key generation {hy['x25519']['keygen_ms']} ms, derivation {hy['x25519']['derive_ms']} ms, {hy['x25519'].get('runs', 2)} runs) one key generation and two derivations add {hy['add_ms']} ms, "
            f"{min(r['ms_ratio'] for r in hr)} to {max(r['ms_ratio'] for r in hr)} times the time of ML-KEM alone when both are counted. "
            "The level of a hybrid is that of its ML-KEM.", ""] if res.get("protocol_limits") else [
            f"*Hybrid key exchange.* A hybrid combines each ML-KEM with X25519. Concatenating the two public keys and the two ciphertexts adds {hy['add_bytes']} bytes, "
            f"{min(r['bytes_pct'] for r in hr)} % to {max(r['bytes_pct'] for r in hr)} % of the bytes of ML-KEM in the main table"
            + (f", and {hp['min']} % to {hp['max']} % of the bytes of the smallest handshake pair at chain depth {DEPTHS[0]} and {DEPTHS[-1]}" if hp else "") + ". "
            f"We measured X25519 with the program of the OpenSSL table (key generation {hy['x25519']['keygen_ms']} ms, one derivation {hy['x25519']['derive_ms']} ms; "
            f"{hy['x25519'].get('runs', 2)} runs). As for ML-KEM, the key generation of the receiver is not counted: one key generation of the encapsulating side and two derivations add {hy['add_ms']} ms, "
            f"which multiplies the time of the pair in the OpenSSL table (one machine) by {min(r['ms_ratio'] for r in hr)} to {max(r['ms_ratio'] for r in hr)}; the main table comes from another library and is not combined with it. "
            f"Under the byte budgets of the grid, the {hy['add_bytes']} additional bytes remove the feasible ML-KEM choice in {hy['cells_lost_bytes']} of the {hy['cells_with_ml_kem']} cells that have one. "
            "The level of a hybrid is that of its ML-KEM.", ""]

    gb, gt = res.get("budgets_bytes") or BYTES_GRID, res.get("budgets_ms") or MS_GRID
    fk = (res.get("fips_effect_by_kind") or {}).get("SIG")
    fips_kind = (f"All of the changes are in the signature cells: of {fk['feasible_without_fips']} signature cells, {fk['choice_changed']} change and {fk['became_infeasible']} keep no choice. "
                 if fk and fk["choice_changed"] == fe["choice_changed"] and fk["became_infeasible"] == fe["became_infeasible"] else "")
    sm = sg.get("choice_is_smallest_of_level")
    small = "" if sm is None else (f"In {sm} of the {sg['cells_feasible']} cells the choice is the smallest algorithm of the required level, so the time budget only decides whether that algorithm is allowed; "
                                   + (f"in the other {sg['cells_feasible'] - sm} it is too slow and a larger one is chosen. " if sm < sg["cells_feasible"] else "it never leads to a larger one. "))
    bs = res["budget_sensitivity"]
    ev = [
        "## Evaluation", "",
        f"The grid covers 2 kinds, {len(LEVELS)} levels, {len(BYTES_GRID)} byte budgets and {len(MS_GRID)} time budgets, "
        f"{g} cells in total. The byte budgets are {', '.join(_fmt(x) for x in gb)} B and the time budgets {', '.join(_fmt(x) for x in gt)} ms. {res['grid_empty']} cells have no feasible algorithm. "
        f"Where an algorithm is selected, the counts per algorithm are: {wins}. {small}", "",
        *(["Figure 1 shows the selected algorithm in every cell.", "", grid_figure(res), ""] if res.get("grid") else []),
        f"The complete grid and the further tables are supplementary material (decision_grid.csv, extra_tables.csv). {_never(res['never_selected'], every=every)} "
        f"A change of one budget by {int(res['budget_sensitivity']['factor'] * 100)} % changes the choice in {res['budget_sensitivity']['any_changes']} of {res['budget_sensitivity']['cells']} cells "
        f"({res['budget_sensitivity']['tighter_changes']} when it is tightened, {res['budget_sensitivity']['looser_changes']} when it is loosened){_budget_text(bs)}. Cells without a feasible algorithm are not counted here. Of the {fe['feasible_without_fips']} cells that have a feasible algorithm without the FIPS requirement, the requirement leaves the choice unchanged in {fe['choice_same']}, changes it in {fe['choice_changed']} "
        f"and leaves none in {fe['became_infeasible']}. {fips_kind}Among the reviewed sources, no FIPS covers {' or '.join(nofips) or 'none of the algorithms'}; this describes the reviewed set only.", "",
        *_run_text(res.get("run_sensitivity")),
        "### Selection in four example profiles", "",
        f"Table {t2} applies the rule to four illustrative profiles, with and without the FIPS requirement. "
        "Stability is the share of draws with the same choice, for the log-uniform spread, the stress spread and the uniform spread"
        + (", and, as a fourth value, the share of the further tables that give the same choice when they replace the times of the main table (table swap, below)." if res.get("empirical") else "."), "",
        *_broken_text(res),
        f"Table {t2}: Selection in the example profiles, computed by the model", "", *prof, "",
        "### Other selection strategies", "",
        f"The priority of bytes over time is an assumption of the rule, so the same feasible sets were also resolved by time-first, a weighted sum of min-max normalised bytes and time, and TOPSIS (equal weights). {strat}", "",
        *hs_text,
    ]
    if lim:
        from pipeline import limits
        ev += limits.text(lim, tl)
    cd = res.get("cross_dataset") or []
    own_par, seen_diffs = [], set()
    if own_main:
        sv = _survey_text(src["survey"], every)
        own_par += [sv, ""] if sv else []
    elif src.get("row_references") or res.get("standard_size_diffs"):
        sv = _survey_text({"cite_key": src["cite_key"], "row_references": src.get("row_references"), "standard_size_diffs": res.get("standard_size_diffs")}, every)
        own_par += [sv, ""] if sv else []
    main_first = own_main
    n_par = len(own_par)
    for c in cd:
        if not c["own"]:
            continue
        m = c["meta"]
        first = len(own_par) == n_par and not main_first
        rep_ = _conditions(m, short=True)
        if first:
            own_par += [_measured_text(m, noun), ""]
        else:
            own_par += [f"A second implementation, {m['library']} {m['version']} ({m['flags']}), was measured on the same machine in the same way (message of {m['message_bytes']:,} bytes, median). " + rep_, ""]
        dif = c["size_diffs"]
        sz = [d for d in dif if d["field"] != "level"]
        lv = [d for d in dif if d["field"] == "level"]
        names = {d["name"] for d in sz}
        key_ = {(d["name"], d["field"], d["other"]) for d in dif}
        if not first and key_ <= seen_diffs:
            own_par += ["Where it provides the same algorithm, its sizes and levels equal those of the main table."]      # the next sentence belongs to this paragraph
        else:
            own_par += [f"Of the {c['common']} algorithms of the main table that the library also provides, {c['common'] - len(names)} have the same sizes. "
                        + ("The sizes differ for " + "; ".join(f"{d['name']} ({d['field']} {d['main']:,} against {d['other']:,})" for d in sz) + ". " if sz else "")
                        + ("The levels differ for " + "; ".join(f"{d['name']} (level {d['main']} against {d['other']})" for d in lv) + ". " if lv else "")
                        + ("A Falcon signature has a variable length and the library reports its maximum. " if any("FALCON" in d["name"] for d in dif) else "") + "Each table keeps its own sizes.", ""]
        seen_diffs |= key_
    if cd:
        ev += ["### Robustness across performance tables", "",
               f"Table {t4} repeats the grid with {len(cd)} further tables, {sum(not c['own'] for c in cd)} transcribed from other sources"
               f"{' and ' + str(sum(c['own'] for c in cd)) + ' measured for this paper' if any(c['own'] for c in cd) else ''}, and counts the cells in which the rule selects the same algorithm as with the main table. "
               "“Rows” counts all rows of a table and “In main” those whose name also occurs in the main table "
               f"{'' if own_main else 'of ' + src['cite_key'] + ' '}(exact match; SPHINCS+ variants with SHAKE are named SLH-DSA-*). The same levels, budgets, FIPS flags (by family) and rule were applied to every table, each with its own set $A$. "
               "The sources differ in hardware, library, version, compiler settings and message size, so the comparison shows how the rule reacts to different published figures, not how one machine behaves.", "",
               *own_par,
               *([] if lim else ["Agreement of the selected algorithm does not show that the ordering of the algorithms or the absolute times are preserved; the last columns of Table " + str(t4) + " address both.", ""]),
               f"Table {t4}: Agreement of the further tables with the main table, computed by the model", "",
               "| Source | Rows | In main | Cells compared | Same choice | Same choice with FIPS | Main choice breaks a budget | Time ratio, median (min to max) |", "|---|---|---|---|---|---|---|---|"]
        fm = lambda x: "n/a" if x is None else f"{x:.2f}"
        for c in cd:
            r_ = c.get("op_time_ratios") or {}
            ev.append(f"| {_lab(c)}{'' if c['own'] else ' (p. ' + c['page'] + ')'} | {c['algorithms']} | {c['common']} | {c['cells_both_feasible']} | {c['same_choice']} | "
                      f"{c['same_choice_fips']} of {c['cells_both_feasible_fips']} | {c['violations']['violated']} of {c['violations']['cells']} | "
                      f"{_fmt(r_.get('median'))} ({_fmt(r_.get('min'))} to {_fmt(r_.get('max'))}) |")
        ev.append("")
        rc_ = [f"{('our ' + c['meta'].get('library', 'own') + ' table') if c['own'] else c['cite_key']} {fm((c['rank_corr'].get('KEM') or {}).get('op_time'))} and {fm((c['rank_corr'].get('SIG') or {}).get('op_time'))}" for c in cd]
        ev += [f"The last two columns deploy the choice of the main table with the figures of the other table (cells whose choice is absent from it are not counted) "
               f"and divide the operation times of the other table by those of the main table; the sensitivity analysis assumed 1/{_fmt(res['spread_factor'])} to {_fmt(res['spread_factor'])}, the stress spread 1/{_fmt(res['stress_factor'])} to {_fmt(res['stress_factor'])}. "
               + (lambda v: f"In the pooled tables the choice breaks a budget in {v['violated']} of {v['cells']} cells (time in {v['time']}, bytes in {v['bytes']}, level in {v['level']}). " if v["cells"] else "")(_pooled_violations(res, cd))
               + "The rank correlations of the operation times with the main table (KEM, then SIG) are " + "; ".join(rc_) + "; they are computed on few algorithms. "
               "These figures describe the disagreement between sources, not the variation of one system.", ""]
        part = [c for c in cd if c["common"] < len(res["algorithms"])]
        if lim and part:
            say = []
            for c in part:
                miss = sorted({a["name"] for a in res["algorithms"]} - set(c.get("names") or []))
                say.append(f"{_lab(c).replace(' (not pooled)', '')} lacks {_short(miss, every)}" + (f" and has no feasible algorithm in {c['feasible_only_primary']} of the {c['feasible_only_primary'] + c['cells_both_feasible']} cells with a choice, because it describes a slower class of device" if c["op_time_ratios"]["min"] > res["stress_factor"] else ""))
            ev += ["Two tables are not pooled because they miss algorithms: " .replace("Two", {1: "One", 2: "Two"}.get(len(part), str(len(part)))) + "; ".join(say) + ".", ""]
            part = []
        for c in part:
            r_ = c["op_time_ratios"]
            far = r_["min"] > res["stress_factor"] or r_["max"] < 1 / res["stress_factor"]
            miss = sorted({a["name"] for a in res["algorithms"]} - {n for n in (c.get("names") or [])}) if c.get("names") else []
            ev += [f"{'Our ' + c['meta'].get('library', 'own') + ' table' if c['own'] else 'The table of ' + c['cite_key']} (not pooled) has {c['algorithms']} rows and operation times {_fmt(r_['min'])} to {_fmt(r_['max'])} times those of the main table"
                   + (", outside both spreads. " if far else ". ")
                   + (f"In {c['feasible_only_primary']} of the {c['feasible_only_primary'] + c['cells_both_feasible']} cells with a choice in the main table no algorithm of this table is feasible: it describes a different class of device, and a choice does not carry over. "
                      if far else
                      f"It lacks {_sets(miss, every)}, so cells whose choice is one of them cannot match. "), ""]
        em = res.get("empirical")
        if em:
            wc = em["worst_case"]
            ev += [f"Two further analyses use these differences instead of an assumed spread. In the table swap, each of the {em['further_tables']} further tables that contain all algorithms of the main table "
                   f"replaces in turn the three times of every algorithm; sizes and levels stay those of the main table, and a table with only some algorithms is not used. "
                   f"The share of these tables that give the choice of the main table is {em['mean']:.2f} on average over the {em['cells']} cells that have a choice; "
                   f"in {em['cells_unanimous']} of them every table agrees, {em['cells_below_090']} cells keep the choice in fewer than 0.90 of the tables, and the lowest value is {em['min']:.2f}. "
                   "Each table is used whole, so no draw mixes machines; with so few tables the shares take few values. "
                   f"In the worst-case rule, only the {wc['algorithms']} algorithms present in every table are used, with the largest bytes and operation time of any table and the lowest level. "
                   f"Compared with the main table alone it gives the same choice in {wc['same']} of {wc['cells']} cells, another algorithm in {wc['changed']} and none in {wc['infeasible']}; with the FIPS requirement the numbers are {wc['same_fips']}, {wc['changed_fips']} and {wc['infeasible_fips']} of {wc['cells_fips']}."
                   + _one_finding(em) + (f" Where it chooses another algorithm, the worst-case choice has a median of {wc['extra_bytes_pct']['median']} % more bytes than the choice of the main table (largest {wc['extra_bytes_pct']['max']} %)." if wc["extra_bytes_pct"]["n"] else "")
                   , ""]
    else:
        ev += ["### Scope of the evidence", "",
               "Every figure comes from one performance table of one source. The results therefore describe that table; they do not show "
               "that the same choices would follow from other measurements, other hardware or other implementations.", ""]
    mm = res.get("memory")
    if mm:
        tm = t5 if cd else t4
        lab = lambda lv, k: f"{k} L{lv}+"
        head = "| RAM budget (KiB) | " + " | ".join(lab(lv, k) for k in ("KEM", "SIG") for lv in LEVELS) + " |"
        mrows = [head, "|---" * (1 + 2 * len(LEVELS)) + "|"]
        for r in mm["budgets"]:
            cells = [next(x["choice"] for x in mm["rows"] if x["ram_kib"] == r and x["kind"] == k and x["level"] == lv) or "none" for k in ("KEM", "SIG") for lv in LEVELS]
            mrows.append(f"| {r} | " + " | ".join(cells) + " |")
        tr = mm["total_ram_kib"]
        ev += ["### RAM budget", "",
               f"The main table has no memory column. A source that reports the total RAM of {mm['algorithms_with_ram']} of the {mm['algorithms']} algorithms [{mm['cite_key'].strip('[]')}, p. {mm['page']}] allows a further constraint: "
               f"the total RAM, that is the peak stack of the cryptographic call (stack painting) plus the buffers of keys and ciphertext or signature, must not exceed a budget. "
               f"It excludes the interrupt stack, the runtime, the C library and the application. It was measured for reference C on a Cortex-M0+ (RP2040); optimised implementations were not measured. It ranges from {min(tr.values())} KiB (ML-KEM-512) to {max(tr.values())} KiB (ML-DSA-87). "
               + (_ram_sentence(mm) if lim else f"Table {tm} gives the choice of the model (fewest bytes, then time) under a RAM budget alone, without budgets on bytes and time. ")
               + f"An algorithm without a RAM figure ({_sets(mm['without_ram_data'], every)}) cannot be chosen, because its memory is unknown, not zero.", "",
               *([] if lim else [f"Table {tm}: Choice under a RAM budget, computed by the model from the RAM figures of [{mm['cite_key'].strip('[]')}]", "", *mrows, ""])]
    if lim:                                       # the case study needs the space: the same facts in fewer words
        return _compact("\n".join(model + formal)), _compact("\n".join(ev))
    return "\n".join(model + formal), "\n".join(ev)
