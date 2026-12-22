Further performance tables for --type decision
===============================================
By default the evaluation uses ONE table found in the PDFs. Every CSV here adds an independent table; the Evaluation then
gets a section "Robustness across performance tables" (share of grid cells with the same choice as the main table).

Header (exactly): cite_key,page,name,level,keygen_ms,op1_ms,op2_ms,pk_bytes,size_bytes
- cite_key: a cite key from the sheets, OR  file:<part of the PDF's file name>  (resolved after extraction, so the
  sheet's real cite key is used and every figure stays citable).
- name: ML-KEM-512/768/1024, HQC-128/192/256, ML-DSA-44/65/87, FALCON-512/1024 (= FN-DSA), SLH-DSA-128s/128f/192s/192f/256s/256f.
- op1_ms, op2_ms: encapsulation, decapsulation (KEM) or sign, verify (signature). Copy ONLY figures the source reports.

Files now here
- freitas_liboqs.csv  <- papers/freitas_pqc_liboqs_characterization.pdf (Freitas, Freitas, Souza; SSCAD; liboqs 0.10.1, x86-64 Ryzen 5 5500U,
  2.1 GHz). Tables 2-5 (pp. 5-7); microseconds converted to ms (divided by 1000). Times are from the harness built with -O0 (the paper shows
  the library kernels are unaffected). The message size of the signature timings is not stated. FN-DSA signature sizes are averages.
- commey_macos.csv    <- papers/commey2025_pqc_consumer_electronics.pdf (Commey et al., arXiv 2505.02239v2; liboqs 0.8.0, Mac mini M4).
  Tables X and XI (pp. 15-16), macOS reference platform; signatures at the 1 kB message; only the SHAKE SPHINCS+ rows are used
  (named SLH-DSA-*). Times are printed with two decimals, so ML-KEM shows 0.01 ms for every operation: very coarse.
- NOT used: Abbasi et al., Cryptography 9(2):32 (MDPI). Its Dilithium sizes (public key 1184 B, signature 2044 B at level 1) disagree with the sizes
  both sources above and FIPS 204 give (1312 B and 2420 B for ML-DSA-44), and it names Kyber/NTRU/BIKE, not ML-KEM/HQC. It may still be cited in
  the related work, but its tables are not a safe data source.

The model's FIPS flag follows the algorithm family (ML-KEM, ML-DSA, SLH-DSA covered when FIPS 203/204/205 are among the sources), not the table.

own_liboqs.csv + own_liboqs.json
  Measurements made for the paper with tools/bench_liboqs.c (liboqs 0.17.0, see tools/README_bench.md). cite_key "own:..." marks
  them as the authors' own: no source sheet is needed, but the .json next to the CSV must give library, version, commit, cpu, os,
  compiler, flags, date, min_seconds, min_runs, message_bytes. Replace both with a run on your own machine if you can.

- chhetri_cortexm0.csv <- papers/chhetri2026_pqc_cortex_m0_rp2040.pdf (R. Chhetri, arXiv 2603.19340v6; ARM Cortex-M0+ on an RP2040 at 125 MHz,
  PQClean reference C, arm-none-eabi-gcc 12.2.1 -O3). Table IV (ML-KEM, mean of 30 runs) and Table V (ML-DSA, signing mean of 100 runs: the "Sign"
  row of campaign A, not the "Sign (campaign B)" row, so that all rows come from the same build). Only ML-KEM and ML-DSA are measured there.
  The source does not tabulate sizes per variant (only the ranges 800-1,568 and 768-1,568 bytes for ML-KEM); the sizes are those of FIPS 203/204,
  identical to what liboqs reports (own_liboqs.csv). ML-DSA-44 is level 2 as in FIPS 204.
- NOT used: Berger, Lemoudden, Buchanan, "Post Quantum Migration of Tor" (arXiv 2503.10238), Table 8: Raspberry Pi 4b/5, but only ML-KEM-512/768,
  Falcon-512 and ML-DSA-44, as operations per second, and its size tables are images.
