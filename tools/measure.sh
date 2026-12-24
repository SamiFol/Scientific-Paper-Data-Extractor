#!/usr/bin/env bash
# Measures liboqs and OpenSSL for the paper, several runs each, on ONE pinned core. One command, Linux only:
#     sudo apt install -y git cmake ninja-build gcc make perl curl python3
#     bash tools/measure.sh              # check, build, 5 runs, result in tools/bench_results/<date>/
#     bash tools/measure.sh --install    # the same, and copies the result to papers/perf_data
# Options: --runs N (default 5)  --seconds S (per operation, default 1.0)  --install
# With sudo rights it switches turbo off and the governor to 'performance' while it runs, and puts both back at the end.
set -euo pipefail
RUNS=5; SECS=1.0; INSTALL=""
while [ $# -gt 0 ]; do case "$1" in
  --runs) RUNS="$2"; shift 2;; --seconds) SECS="$2"; shift 2;; --install) INSTALL="--install"; shift;;
  *) echo "unknown option $1"; exit 2;; esac; done
HERE="$(cd "$(dirname "$0")" && pwd)"
WORK="${BENCH_BUILD_DIR:-$HOME/pqc-bench-build}"
OUT="$HERE/bench_results/$(date +%Y-%m-%d_%H%M%S)"
LIBOQS_COMMIT=53cad902c0e2b9104de2497c0cf2c86d1f6a2b83
OSSL_SHA=967311f84955316969bdb1d8d4b983718ef42338639c621ec4c34fddef355e99
for t in git cmake ninja gcc make perl curl python3 taskset; do command -v $t >/dev/null || { echo "missing program: $t (see the first lines of this file)"; exit 1; }; done
mkdir -p "$WORK" "$OUT"

# ---------------------------------------------------------------- the machine
VIRT="$(systemd-detect-virt 2>/dev/null || true)"; [ -n "$VIRT" ] || VIRT=unknown
if grep -qi microsoft /proc/version; then VIRT=wsl; fi
[ "$VIRT" = none ] && echo "[ok] no virtual machine" || echo "[!!] this is a virtual machine or container ($VIRT): the paper will say so"
[ "$(cat /sys/class/power_supply/A*/online 2>/dev/null | head -1)" = 0 ] && echo "[!!] running on battery: plug in the charger"
LOAD=$(cut -d' ' -f1 /proc/loadavg)
awk -v l="$LOAD" 'BEGIN{exit !(l>0.5)}' && echo "[!!] load is $LOAD: close other programs" || echo "[ok] load $LOAD"
# laptops mix fast and slow cores: take the one with the highest maximum clock
CORE=$(for c in /sys/devices/system/cpu/cpu[0-9]*; do n=${c##*cpu}; echo "$(cat $c/cpufreq/cpuinfo_max_freq 2>/dev/null || echo 0) $n"; done | sort -k1,1nr -k2,2n | head -1 | cut -d' ' -f2)
echo "[ok] core $CORE"

# ---------------------------------------------------------------- build (before the clock is fixed)
if [ ! -x "$WORK/bench" ]; then
  [ -d "$WORK/liboqs" ] || git -c advice.detachedHead=false clone -q --branch 0.17.0 --depth 1 https://github.com/open-quantum-safe/liboqs "$WORK/liboqs"
  [ "$(git -C "$WORK/liboqs" rev-parse HEAD)" = "$LIBOQS_COMMIT" ] || { echo "liboqs: unexpected commit"; exit 1; }
  cmake -S "$WORK/liboqs" -B "$WORK/liboqs/build" -GNinja -DCMAKE_BUILD_TYPE=Release -DOQS_BUILD_ONLY_LIB=ON -DOQS_USE_OPENSSL=OFF -DBUILD_SHARED_LIBS=OFF \
    -DOQS_MINIMAL_BUILD="KEM_ml_kem_512;KEM_ml_kem_768;KEM_ml_kem_1024;KEM_hqc_1;KEM_hqc_3;KEM_hqc_5;SIG_ml_dsa_44;SIG_ml_dsa_65;SIG_ml_dsa_87;SIG_falcon_512;SIG_falcon_1024;SIG_slh_dsa_pure_shake_128s;SIG_slh_dsa_pure_shake_192s;SIG_slh_dsa_pure_shake_256s;SIG_slh_dsa_pure_shake_128f;SIG_slh_dsa_pure_shake_192f;SIG_slh_dsa_pure_shake_256f" > "$OUT/build.log" 2>&1
  ninja -C "$WORK/liboqs/build" >> "$OUT/build.log" 2>&1 || { tail "$OUT/build.log"; exit 1; }
  gcc -O2 -I "$WORK/liboqs/build/include" "$HERE/bench_liboqs.c" "$WORK/liboqs/build/lib/liboqs.a" -lpthread -lm -o "$WORK/bench"
fi
if [ ! -x "$WORK/bench_ossl" ]; then
  ( cd "$WORK"; curl -fsSLO https://github.com/openssl/openssl/releases/download/openssl-3.5.4/openssl-3.5.4.tar.gz
    echo "$OSSL_SHA  openssl-3.5.4.tar.gz" | sha256sum -c --quiet; tar xzf openssl-3.5.4.tar.gz; cd openssl-3.5.4
    ./Configure no-shared no-tests no-docs -O3 && make -j"$(nproc)" build_libs ) >> "$OUT/build.log" 2>&1 || { tail "$OUT/build.log"; exit 1; }
  gcc -O2 -o "$WORK/bench_ossl" "$HERE/bench_openssl.c" -I"$WORK/openssl-3.5.4/include" -L"$WORK/openssl-3.5.4" -lcrypto -ldl -pthread
fi
echo "[ok] built"

# ---------------------------------------------------------------- fixed clock, put back at the end
FREQ=no; GOV=/sys/devices/system/cpu/cpu$CORE/cpufreq/scaling_governor; TUR=/sys/devices/system/cpu/intel_pstate/no_turbo; BST=/sys/devices/system/cpu/cpufreq/boost
OLDG=""; OLDT=""; OLDB=""
restore() { [ -z "$OLDG" ] || echo "$OLDG" | sudo tee "$GOV" >/dev/null; [ -z "$OLDT" ] || echo "$OLDT" | sudo tee "$TUR" >/dev/null; [ -z "$OLDB" ] || echo "$OLDB" | sudo tee "$BST" >/dev/null; }
trap restore EXIT
if [ -e "$GOV" ] && { [ -e "$TUR" ] || [ -e "$BST" ]; } && sudo true; then
  g=$(cat "$GOV"); if echo performance | sudo tee "$GOV" >/dev/null; then OLDG=$g; fi
  if [ -e "$TUR" ]; then t=$(cat "$TUR"); if echo 1 | sudo tee "$TUR" >/dev/null; then OLDT=$t; fi
  else b=$(cat "$BST"); if echo 0 | sudo tee "$BST" >/dev/null; then OLDB=$b; fi; fi
  if [ -n "$OLDG" ] && [ -n "$OLDT$OLDB" ]; then FREQ=yes; fi
fi
[ $FREQ = yes ] && echo "[ok] turbo off, governor performance" || echo "[!!] the clock could not be fixed: the paper will say so"

# ---------------------------------------------------------------- the runs
for r in $(seq 1 "$RUNS"); do
  echo "run $r of $RUNS (do not use the computer) ..."
  taskset -c "$CORE" "$WORK/bench" "$SECS" own:liboqs-0.17.0 > "$OUT/liboqs_run$r.csv" 2> "$OUT/liboqs_run${r}_detail.csv"
  taskset -c "$CORE" "$WORK/bench_ossl" "$SECS" own:openssl-3.5.4 > "$OUT/openssl_run$r.csv" 2> "$OUT/openssl_run${r}_detail.csv"
  taskset -c "$CORE" "$WORK/bench_ossl" "$SECS" own:openssl-3.5.4 X25519 > "$OUT/x25519_run$r.json"
done
python3 "$HERE/merge_runs.py" "$OUT" --virt "$VIRT" --freq "$FREQ" --seconds "$SECS" $INSTALL
