# Own measurements with liboqs

`bench_liboqs.c` measures key generation and the two operations of 17 parameter sets (ML-KEM, HQC, ML-DSA, FALCON, SLH-DSA-SHAKE s and f)
and takes the sizes from the library. Output on stdout is a CSV in the format of `papers/perf_data`; on stderr a detail table
(n, median, mean, 5th and 95th percentile in ms).

## Quick way: one command (Linux, best without a virtual machine)

```
sudo apt install -y git cmake ninja-build gcc make perl curl python3
bash tools/measure.sh --install
```

It checks the machine, builds both libraries, pins the fastest core, fixes the clock (sudo; put back at the end), makes 5 runs, and writes the median
over the runs, the largest difference between two runs and the conditions to `papers/perf_data`. The paper takes its wording from that metadata.
On Windows, double-click `tools/measure_wsl.bat`: it does the same inside WSL, keeps the laptop awake, asks before it uses the result and saves the earlier
files in `tools/bench_results/replaced_*`. WSL is a virtual machine and the paper will say so.

## By hand (Linux, macOS or WSL)

```
git clone --branch 0.17.0 --depth 1 https://github.com/open-quantum-safe/liboqs && cd liboqs && mkdir build && cd build
cmake -GNinja -DCMAKE_BUILD_TYPE=Release -DOQS_BUILD_ONLY_LIB=ON -DOQS_USE_OPENSSL=OFF -DBUILD_SHARED_LIBS=OFF \
  -DOQS_MINIMAL_BUILD="KEM_ml_kem_512;KEM_ml_kem_768;KEM_ml_kem_1024;KEM_hqc_1;KEM_hqc_3;KEM_hqc_5;SIG_ml_dsa_44;SIG_ml_dsa_65;SIG_ml_dsa_87;SIG_falcon_512;SIG_falcon_1024;SIG_slh_dsa_pure_shake_128s;SIG_slh_dsa_pure_shake_192s;SIG_slh_dsa_pure_shake_256s;SIG_slh_dsa_pure_shake_128f;SIG_slh_dsa_pure_shake_192f;SIG_slh_dsa_pure_shake_256f" ..
ninja
gcc -O2 -I include ../../tools/bench_liboqs.c lib/liboqs.a -lpthread -o bench
# the run takes about 2.5 minutes; split it if your shell has a time limit:
./bench 1.0 own:liboqs-0.17.0 KEM  > kem.csv 2> kem_detail.csv
./bench 1.0 own:liboqs-0.17.0 SIG  > sig.csv 2> sig_detail.csv     # no header line: cat kem.csv sig.csv > own_liboqs.csv
```

Then copy `own_liboqs.csv` to `papers/perf_data/` and write `own_liboqs.json` next to it (library, version, commit, cpu, os, compiler,
flags, date, min_seconds, min_runs, message_bytes; optional repeat_max_rel_diff_pct). The paper then states the conditions from that file.
Run it on your own machine to replace the numbers delivered here (they come from a shared virtual machine). Keep the cite key `own:...`.

## What was delivered

`bench_results/run1_*` is the table used by the paper, measured on the authors' laptop (Intel Core Ultra 7 255U, a Linux virtual machine with 4 virtual cores, Ubuntu 22.04, gcc 11.4.0);
`run2_*` is a second run of the same program. The largest difference between the medians of the two runs is 33.4 % (SLH-DSA-128s key generation, which has only about 10 runs of 0.15 s);
a virtual machine on a laptop has no fixed clock, so differences of this size are plausible. Falcon: the library reports the maximum signature size (752 and 1,462 bytes); real signatures are shorter.
HQC: sizes follow the library's version of the specification.

## Second implementation: OpenSSL 3.5 (`bench_openssl.c`)

OpenSSL 3.5 provides ML-KEM, ML-DSA and SLH-DSA (no HQC, no FALCON), so this table is partial and is compared with the main table but not pooled.
Same method as above (single thread, at least 1 s and 10 runs per operation, median, message of 1,024 bytes). The timing of every operation includes the creation of
the EVP context. The NIST categories are the ones the standards assign (they are written in the program, not measured).

```
curl -LO https://github.com/openssl/openssl/releases/download/openssl-3.5.4/openssl-3.5.4.tar.gz && tar xzf openssl-3.5.4.tar.gz && cd openssl-3.5.4
./Configure no-shared no-tests no-docs -O3 && make -j4 build_libs
gcc -O2 -o bench_ossl ../tools/bench_openssl.c -Iinclude -L. -lcrypto -ldl -pthread
./bench_ossl 1.0 own:openssl-3.5.4 KEM  > run.csv   2> detail_kem.csv
./bench_ossl 1.0 own:openssl-3.5.4 SIG  | tail -n +1 >> run.csv   # the SIG part prints no header
```

Copy the CSV to `papers/perf_data/own_openssl.csv` and describe the build in `own_openssl.json` (library, version, commit, cpu, os, compiler, flags, date, min_seconds, min_runs, message_bytes, repeat_max_rel_diff_pct).

### X25519 (classical part of a hybrid)
`./bench_ossl 1.0 own:openssl-3.5.4 X25519` prints one JSON line (key generation and one derivation of X25519, EVP API, context creation timed). The two runs of 2026-12-22 gave
keygen 0.0432 and 0.0451 ms and derivation 0.0482 and 0.0483 ms; the larger medians are stored under `"x25519"` in `papers/perf_data/own_openssl.json`, and `decision.hybrid_x25519`
computes from them the cost of ML-KEM + X25519 (bytes +64, time + keygen + 2 derivations). No other number is assumed.
