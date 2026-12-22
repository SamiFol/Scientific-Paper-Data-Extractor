# Own measurements with liboqs

`bench_liboqs.c` measures key generation and the two operations of 17 parameter sets (ML-KEM, HQC, ML-DSA, FALCON, SLH-DSA-SHAKE s and f)
and takes the sizes from the library. Output on stdout is a CSV in the format of `papers/perf_data`; on stderr a detail table
(n, median, mean, 5th and 95th percentile in ms).

## Reproduce (Linux, macOS or WSL)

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
