"""Merge the runs of tools/measure.sh: per operation the median over the runs, and the largest difference between two runs.
Writes own_liboqs.csv/.json and own_openssl.csv/.json into the run folder; --install also copies them to papers/perf_data.
Usage: python3 tools/merge_runs.py tools/bench_results/<date> [--install]     (standard library only)"""
import argparse
import csv
import json
import platform
import re
import shutil
import statistics
import subprocess
from datetime import date
from pathlib import Path

TIMES = ("keygen_ms", "op1_ms", "op2_ms")
LIBS = {
    "liboqs": ("0.17.0", "53cad902c0e2b9104de2497c0cf2c86d1f6a2b83",
               "-O3, static library of the 17 algorithms, no OpenSSL, CPU-optimised code paths enabled"),
    "openssl": ("3.5.4", "release tarball openssl-3.5.4, sha256 967311f84955316969bdb1d8d4b983718ef42338639c621ec4c34fddef355e99",
                "OpenSSL built static with Configure no-shared -O3, EVP API, benchmark compiled with -O2, context creation inside the timed operation"),
}


def spread(values):
    """Largest difference between two runs, in percent of the smaller value."""
    return 100 * (max(values) - min(values)) / min(values)


def merge(files):
    """-> (rows with the median over the runs, [(difference in %, algorithm, operation)] sorted, largest first)."""
    runs = []
    for f in files:
        with open(f, encoding="utf-8", newline="") as fh:
            runs.append({r["name"]: r for r in csv.DictReader(fh)})
    if len(runs) < 2 or any(set(r) != set(runs[0]) for r in runs):
        raise SystemExit("at least two complete runs with the same algorithms are needed")
    rows, diffs = [], []
    for name, first in runs[0].items():
        row = dict(first)
        for t in TIMES:
            v = [float(r[name][t]) for r in runs]
            row[t] = f"{statistics.median(v):.4f}"
            diffs.append((round(spread(v), 1), name, t))
        rows.append(row)
    return rows, sorted(diffs, reverse=True)


def op_and_keygen(files):
    """(largest difference of the operation time enc + dec or sign + verify, largest difference of key generation) over all algorithms, in %."""
    ops, kg = {}, {}
    for f in files:
        with open(f, encoding="utf-8", newline="") as fh:
            for r in csv.DictReader(fh):
                ops.setdefault(r["name"], []).append(float(r["op1_ms"]) + float(r["op2_ms"]))
                kg.setdefault(r["name"], []).append(float(r["keygen_ms"]))
    return tuple(round(max(spread(x) for x in v.values()), 1) for v in (ops, kg))


def used(files):
    """[(difference in %, algorithm)], largest first, for the operation time of the families that the model selects."""
    v = {}
    for f in files:
        with open(f, encoding="utf-8", newline="") as fh:
            for r in csv.DictReader(fh):
                if r["name"].startswith(("ML-KEM", "ML-DSA", "FALCON")):
                    v.setdefault(r["name"], []).append(float(r["op1_ms"]) + float(r["op2_ms"]))
    return sorted(((round(spread(x), 1), n) for n, x in v.items()), reverse=True)


def machine(virt):
    def out(*cmd):
        try:
            return subprocess.run(cmd, capture_output=True, text=True).stdout.strip()
        except OSError:
            return ""
    model = re.search(r"model name\s*:\s*(.+)", Path("/proc/cpuinfo").read_text()) if Path("/proc/cpuinfo").exists() else None
    cpu = re.sub(r"\((R|TM)\)|\bCPU\b|@.*", "", model.group(1) if model else platform.machine())
    cpu = " ".join(cpu.split())
    osr = Path("/etc/os-release")
    pretty = re.search(r'PRETTY_NAME="([^"]+)"', osr.read_text()) if osr.exists() else None
    gcc = re.search(r"(\d+\.\d+\.\d+)", out("gcc", "-dumpfullversion"))
    where = "one pinned core, no virtual machine" if virt == "none" else "one pinned core, inside a virtual machine or container"
    return f"an {cpu} processor ({where})", pretty.group(1) if pretty else platform.platform(), f"gcc {gcc.group(1) if gcc else 'unknown'}"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder")
    p.add_argument("--virt", default="unknown")
    p.add_argument("--freq", default="no")
    p.add_argument("--seconds", type=float, default=1.0)
    p.add_argument("--install", action="store_true")
    a = p.parse_args()
    d = Path(a.folder)
    cpu, os_, cc = machine(a.virt)
    for lib, (version, commit, flags) in LIBS.items():
        files = sorted(d.glob(f"{lib}_run*[0-9].csv"))
        rows, diffs = merge(files)
        with open(d / f"own_{lib}.csv", "w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]), lineterminator="\n")
            w.writeheader()
            w.writerows(rows)
        meta = {"library": "OpenSSL" if lib == "openssl" else lib, "version": version, "commit": commit, "cpu": cpu, "os": os_, "compiler": cc, "flags": flags,
                "date": date.today().isoformat(), "min_seconds": a.seconds, "min_runs": 10, "message_bytes": 1024, "runs": len(files),
                "virtual_machine": a.virt != "none", "clock_fixed": a.freq == "yes", "repeat_max_rel_diff_pct": diffs[0][0]}
        meta["repeat_op_pct"], meta["repeat_keygen_pct"] = op_and_keygen(files)
        if lib == "openssl":
            xs = [json.loads(f.read_text(encoding="utf-8")) for f in sorted(d.glob("x25519_run*.json"))]
            meta["x25519"] = {"name": "X25519", "pk_bytes": xs[0]["pk_bytes"], "runs": len(xs), "keygen_ms": round(statistics.median(x["keygen_ms"] for x in xs), 4),
                              "derive_ms": round(statistics.median(x["derive_ms"] for x in xs), 4)}
        (d / f"own_{lib}.json").write_text(json.dumps(meta, indent=1) + "\n", encoding="utf-8")
        use = used(files)
        print(f"\n{meta['library']}, times the model uses (enc + dec, sign + verify) of ML-KEM, ML-DSA and FALCON: largest difference {use[0][0]} % ({use[0][1]})"
              + (" - good" if use[0][0] <= 5 else " - more than 5 %: check with several runs whether the choices change (the paper reports it)"))
        over = sum(x[0] > 5 for x in diffs)
        print(f"{meta['library']}, all operations: {len(files)} runs, largest difference {diffs[0][0]} % ({diffs[0][1]}, {diffs[0][2]}); {over} of {len(diffs)} operations differ by more than 5 %")
        for x in diffs[1:4]:
            print(f"   next: {x[0]} % ({x[1]}, {x[2]})")
    if a.install:
        dest = Path(__file__).resolve().parent.parent / "papers" / "perf_data"
        dest.mkdir(parents=True, exist_ok=True)
        for lib in LIBS:
            for ext in ("csv", "json"):
                shutil.copyfile(d / f"own_{lib}.{ext}", dest / f"own_{lib}.{ext}")
        (dest / "runs").mkdir(exist_ok=True)
        for old in (dest / "runs").glob("own_liboqs_run*.csv"):
            old.write_text("", encoding="utf-8")                       # emptied, not deleted: an empty file is ignored
        for i, f in enumerate(sorted(d.glob("liboqs_run*[0-9].csv")), 1):
            shutil.copyfile(f, dest / "runs" / f"own_liboqs_run{i}.csv")
        print(f"\ncopied to {dest}")
    else:
        print(f"\nresult in {d}; to use it: python3 tools/merge_runs.py {d} --virt {a.virt} --freq {a.freq} --seconds {a.seconds} --install")


if __name__ == "__main__":
    main()
