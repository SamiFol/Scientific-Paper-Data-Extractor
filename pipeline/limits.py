"""Case study of the decision paper: does the first flight of a server fit a limit that a protocol standard states? The limits are not chosen by the
authors: they come from papers/limits/protocol_limits.csv, each with the standard behind it (papers/limits/standards.json). No model, no time budget."""
import csv
import json
from itertools import product
from pathlib import Path


def standards(papers_dir):
    """Sheets of the standards (written by hand, not extracted by a model); [] when the folder does not exist."""
    p = Path(papers_dir) / "limits" / "standards.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else []


def load(papers_dir):
    p = Path(papers_dir) / "limits" / "protocol_limits.csv"
    if not p.exists():
        return []
    with open(p, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    known = {s["cite_key"] for s in standards(papers_dir)}
    out = []
    for r in rows:
        if r["cite_key"] not in known:
            raise ValueError(f"{p.name}: {r['cite_key']} is not in standards.json")
        out.append({"name": r["name"], "short": r["short"], "bytes": int(r["bytes"]), "cite_key": r["cite_key"], "rule": r["rule"]})
    return sorted(out, key=lambda x: x["bytes"])


def flight(kem, sig, depth):
    """Bytes the server sends: the ciphertext, `depth` certificates (one public key and one signature each) and the signature of the handshake."""
    return kem["size_bytes"] + depth * sig["pk_bytes"] + (depth + 1) * sig["size_bytes"]


def analyse(algs, limits, levels=(1, 3, 5), depths=(1, 2, 3)):
    if not limits:
        return None
    rows = []
    for lv, d in product(levels, depths):
        r = {"level": lv, "depth": d}
        for tag, need in (("", False), ("fips_", True)):
            opts = [(flight(k, s, d), f"{k['name']} + {s['name']}") for k in algs if k["kind"] == "KEM" for s in algs if s["kind"] == "SIG"
                    if min(k["level"], s["level"]) >= lv and (not need or (k["fips"] and s["fips"]))]
            best = min(opts) if opts else (None, None)
            r[tag + "bytes"], r[tag + "pair"] = best
            r[tag + "fits"] = [x["short"] for x in limits if best[0] is not None and best[0] <= x["bytes"]]
        rows.append(r)
    count = {x["short"]: {"any": sum(x["short"] in r["fits"] for r in rows), "fips": sum(x["short"] in r["fips_fits"] for r in rows)} for x in limits}
    return {"limits": limits, "rows": rows, "combinations": len(rows), "fits": count,
            "lost_with_fips": {x["short"]: count[x["short"]]["any"] - count[x["short"]]["fips"] for x in limits}}


def text(res, table):
    """The subsection of the Evaluation, written from results.json."""
    if not res:
        return []
    n, c = res["combinations"], res["fits"]
    cites = {}
    for x in res["limits"]:
        cites.setdefault(x["cite_key"], []).append(x)
    lim = "; ".join(f"{x['name']}: {x['bytes']:,} bytes {x['cite_key']}" for x in res["limits"])
    big = res["limits"][-1]
    names = lambda f: ", ".join(f) if f else "none"
    t = ["| Level | Chain depth | Smallest pair | First flight (bytes) | Limits met | Smallest pair with FIPS | First flight (bytes) | Limits met |", "|---|---|---|---|---|---|---|---|"]
    for r in res["rows"]:
        side = lambda tag: f"{r[tag + 'pair'] or 'none'} | {'n/a' if r[tag + 'bytes'] is None else format(r[tag + 'bytes'], ',')} | {names(r[tag + 'fits'])}"
        t.append(f"| L{r['level']}+ | {r['depth']} | {side('')} | {side('fips_')} |")
    return ["### Published protocol limits", "",
            f"The budgets of the grid are illustrative; the limits of this case study are not. They are rules of transport protocols on what a server may send before it has to wait for the client: {lim}. "
            "The QUIC values follow from the rule that a server sends at most 3 times the bytes received until the address of the client is validated, with client datagrams of at least 1,200 bytes; the TCP value is the initial window with segments of 1,460 bytes. "
            "The first flight of the server is ct(KEM) + d pk(SIG) + (d + 1) sig(SIG); the public key of the KEM travels in the other direction. No time budget is used.", "",
            f"Table {table} gives the pair with the smallest first flight. The number of the {n} combinations of level and chain depth that meet each limit, without and with the FIPS requirement, is: "
            + "; ".join(f"{x['name']}, {c[x['short']]['any']} and {c[x['short']]['fips']}" for x in res["limits"]) + ". "
            f"For the largest limit ({big['bytes']:,} bytes) the FIPS requirement therefore costs {res['lost_with_fips'][big['short']]} of the {n} combinations an additional round trip in this model. "
            "Framing, extensions and the other handshake messages are left out, so a real flight is larger: a combination that meets a limit here may still miss it, while one that misses it would need another chain or other schemes (FALCON signatures are counted at their maximum size).", "",
            f"Table {table}: First flight of the server against published protocol limits, computed by the model", "", *t, ""]
