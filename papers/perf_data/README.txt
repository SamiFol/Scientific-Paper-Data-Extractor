Second (and third) performance tables for --type decision
=========================================================
The paper's evaluation is only as broad as its data. By default it uses ONE table found in the PDFs. To show whether the
choices hold with other measurements, add one CSV per further source here, e.g. papers/perf_data/liboqs_2026.csv.

Header (exactly):
cite_key,page,name,level,keygen_ms,op1_ms,op2_ms,pk_bytes,size_bytes

- cite_key: the source's cite key as in out/refs.bib / the sheets, e.g. "[Surname et al., 2026]" (quote it: it has a comma).
  The source PDF must be in papers/ and extracted (it needs a sheet), so every figure can be cited.
- page: page of the table in that source.
- name: ML-KEM-512, ML-KEM-768, ML-KEM-1024, HQC-128, HQC-192, HQC-256, ML-DSA-44, ML-DSA-65, ML-DSA-87,
  FALCON-512, FALCON-1024, SLH-DSA-128s, SLH-DSA-192s, SLH-DSA-256s (same names as the main table).
- level: NIST level 1, 3 or 5.
- keygen_ms; op1_ms, op2_ms = encapsulation, decapsulation (KEM) or sign, verify (signature), in milliseconds.
  Convert operations per second to ms (1000 / ops_per_s) yourself and say so in the paper's limitations.
- pk_bytes; size_bytes = ciphertext (KEM) or signature (signature scheme) bytes.
Copy ONLY figures that the source reports. Never estimate a value. Leave out an algorithm the source does not report.

Candidate sources found by a web search (check each one before using it; none is in papers/ yet):
- liboqs characterisation of ML-KEM, ML-DSA, FN-DSA, SLH-DSA and HQC (SSCAD): https://sol.sbc.org.br/index.php/sscad/article/download/46647/46405/
- Cross-platform evaluation of NIST PQC (MDPI Cryptography 9(2):32): https://www.mdpi.com/2410-387x/9/2/32
- PQC for consumer electronics (arXiv 2505.02239): https://arxiv.org/abs/2505.02239
