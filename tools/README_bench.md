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
./bench 1.0 own:liboqs-0.17.0 > own_liboqs.csv 2> detail.csv
```

Then copy `own_liboqs.csv` to `papers/perf_data/` and write `own_liboqs.json` next to it (library, version, commit, cpu, os, compiler,
flags, date, min_seconds, min_runs, message_bytes; optional repeat_max_rel_diff_pct). The paper then states the conditions from that file.
Run it on your own machine to replace the numbers delivered here (they come from a shared virtual machine). Keep the cite key `own:...`.

## What was delivered

`bench_results/run1_*` is the table used by the paper, `run2_*` a second run of the same program on the same machine (largest difference of a median
between the runs: 13.6 %, SLH-DSA-128s signing, which has only about 10 runs of about 0.8 s each).
Falcon: the library reports the maximum signature size (752 and 1,462 bytes); real signatures are shorter. HQC: sizes follow the library's version of the specification.
