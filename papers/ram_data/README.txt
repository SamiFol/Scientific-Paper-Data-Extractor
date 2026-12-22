RAM figures for the memory-aware selection (--type decision)
=============================================================
Header (exactly): cite_key,page,name,peak_operation,peak_stack_kib,total_ram_kib,code_kib
- cite_key: a cite key from the sheets or file:<part of the PDF's file name> (as in ../perf_data).
- name: as in the main table (ML-KEM-512, ML-DSA-44, ...). Algorithms without a row are NOT selectable when a RAM budget is set.
- total_ram_kib: the figure the source reports for the worst operation including the buffers of keys, ciphertext/signature; KiB = 1024 bytes.
Copy ONLY figures the source reports.

chhetri2026_ram.csv <- papers/chhetri2026_pqc_cortex_m0_rp2040.pdf (arXiv 2603.19340v6), Table IX, PDF page 14: PQClean reference C
on an RP2040 (Cortex-M0+), peak stack by stack painting, total RAM = peak stack + caller-allocated key material. Reference C: the figures
are upper bounds for optimised implementations.
