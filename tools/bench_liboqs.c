/* Measures key generation and the two operations of every algorithm of the paper with liboqs and prints a CSV in the
 * format of papers/perf_data (cite_key,page,name,level,keygen_ms,op1_ms,op2_ms,pk_bytes,size_bytes) on stdout and a
 * detail table (n, mean, p5, p95 in ms) on stderr. Sizes come from the library, not from a table.
 *
 * Build liboqs once (static, only these algorithms) and this program, see tools/README_bench.md.
 * Single thread, CLOCK_MONOTONIC, message of 1024 bytes for signatures, median of the individual runs.
 * Usage: bench_liboqs [min_seconds_per_operation] [cite_key] [KEM|SIG]
 * The optional third argument runs only the key-encapsulation or only the signature part (the CSV header is printed with KEM or when it is absent),
 * so a full run can be split into two shorter commands.                    */
#include <oqs/oqs.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

static double now_ms(void) {
	struct timespec t;
	clock_gettime(CLOCK_MONOTONIC, &t);
	return t.tv_sec * 1e3 + t.tv_nsec / 1e6;
}
static int cmpd(const void *a, const void *b) {
	double x = *(const double *)a, y = *(const double *)b;
	return (x > y) - (x < y);
}
typedef struct { double med, mean, p5, p95; int n; } stat_t;
static stat_t summarize(double *v, int n) {
	qsort(v, n, sizeof(double), cmpd);
	double s = 0;
	for (int i = 0; i < n; i++) s += v[i];
	stat_t r = { v[n / 2], s / n, v[(int)(0.05 * (n - 1))], v[(int)(0.95 * (n - 1))], n };
	return r;
}
#define MAXN 200000
#define RUN(STAT, BODY) do { \
	static double v[MAXN]; int n = 0; double t0 = now_ms(); \
	for (int w = 0; w < 5; w++) { BODY; } \
	while ((n < 10 || now_ms() - t0 < min_s * 1e3) && n < MAXN) { double a = now_ms(); BODY; v[n++] = now_ms() - a; } \
	STAT = summarize(v, n); } while (0)

static const char *KEMS[][2] = { {"ML-KEM-512","ML-KEM-512"},{"ML-KEM-768","ML-KEM-768"},{"ML-KEM-1024","ML-KEM-1024"},
                                 {"HQC-1","HQC-128"},{"HQC-3","HQC-192"},{"HQC-5","HQC-256"} };
static const char *SIGS[][2] = { {"ML-DSA-44","ML-DSA-44"},{"ML-DSA-65","ML-DSA-65"},{"ML-DSA-87","ML-DSA-87"},
                                 {"Falcon-512","FALCON-512"},{"Falcon-1024","FALCON-1024"},
                                 {"SLH_DSA_PURE_SHAKE_128S","SLH-DSA-128s"},{"SLH_DSA_PURE_SHAKE_192S","SLH-DSA-192s"},{"SLH_DSA_PURE_SHAKE_256S","SLH-DSA-256s"},
                                 {"SLH_DSA_PURE_SHAKE_128F","SLH-DSA-128f"},{"SLH_DSA_PURE_SHAKE_192F","SLH-DSA-192f"},{"SLH_DSA_PURE_SHAKE_256F","SLH-DSA-256f"} };

int main(int argc, char **argv) {
	double min_s = argc > 1 ? atof(argv[1]) : 0.5;
	const char *key = argc > 2 ? argv[2] : "own:liboqs";
	const char *only = argc > 3 ? argv[3] : "";
	int do_kem = !*only || !strcmp(only, "KEM"), do_sig = !*only || !strcmp(only, "SIG");
	if (do_kem) {
		printf("cite_key,page,name,level,keygen_ms,op1_ms,op2_ms,pk_bytes,size_bytes\n");
		fprintf(stderr, "name,op,n,median_ms,mean_ms,p5_ms,p95_ms\n");
	}
	OQS_init();
	for (size_t i = 0; do_kem && i < sizeof KEMS / sizeof *KEMS; i++) {
		OQS_KEM *k = OQS_KEM_new(KEMS[i][0]);
		if (!k) { fprintf(stderr, "# %s not available\n", KEMS[i][0]); continue; }
		uint8_t *pk = malloc(k->length_public_key), *sk = malloc(k->length_secret_key), *ct = malloc(k->length_ciphertext),
		        *ss = malloc(k->length_shared_secret), *ss2 = malloc(k->length_shared_secret);
		stat_t g, e, d;
		RUN(g, OQS_KEM_keypair(k, pk, sk));
		RUN(e, OQS_KEM_encaps(k, ct, ss, pk));
		RUN(d, OQS_KEM_decaps(k, ss2, ct, sk));
		if (memcmp(ss, ss2, k->length_shared_secret)) { fprintf(stderr, "# %s: shared secrets differ\n", KEMS[i][0]); return 1; }
		printf("%s,measured,%s,%d,%.4f,%.4f,%.4f,%zu,%zu\n", key, KEMS[i][1], k->claimed_nist_level, g.med, e.med, d.med, k->length_public_key, k->length_ciphertext);
		fprintf(stderr, "%s,keygen,%d,%.4f,%.4f,%.4f,%.4f\n%s,encaps,%d,%.4f,%.4f,%.4f,%.4f\n%s,decaps,%d,%.4f,%.4f,%.4f,%.4f\n",
		        KEMS[i][1], g.n, g.med, g.mean, g.p5, g.p95, KEMS[i][1], e.n, e.med, e.mean, e.p5, e.p95, KEMS[i][1], d.n, d.med, d.mean, d.p5, d.p95);
		OQS_KEM_free(k); free(pk); free(sk); free(ct); free(ss); free(ss2);
	}
	for (size_t i = 0; do_sig && i < sizeof SIGS / sizeof *SIGS; i++) {
		OQS_SIG *s = OQS_SIG_new(SIGS[i][0]);
		if (!s) { fprintf(stderr, "# %s not available\n", SIGS[i][0]); continue; }
		uint8_t msg[1024];
		for (int j = 0; j < 1024; j++) msg[j] = (uint8_t)(j * 31 + 7);
		uint8_t *pk = malloc(s->length_public_key), *sk = malloc(s->length_secret_key), *sg = malloc(s->length_signature);
		size_t sl = 0, maxsl = 0;
		stat_t g, sgn, ver;
		RUN(g, OQS_SIG_keypair(s, pk, sk));
		RUN(sgn, { OQS_SIG_sign(s, sg, &sl, msg, sizeof msg, sk); if (sl > maxsl) maxsl = sl; });
		RUN(ver, if (OQS_SIG_verify(s, msg, sizeof msg, sg, sl, pk) != OQS_SUCCESS) { fprintf(stderr, "# %s: verify failed\n", SIGS[i][0]); exit(1); });
		printf("%s,measured,%s,%d,%.4f,%.4f,%.4f,%zu,%zu\n", key, SIGS[i][1], s->claimed_nist_level, g.med, sgn.med, ver.med, s->length_public_key, s->length_signature);
		fprintf(stderr, "%s,keygen,%d,%.4f,%.4f,%.4f,%.4f\n%s,sign,%d,%.4f,%.4f,%.4f,%.4f\n%s,verify,%d,%.4f,%.4f,%.4f,%.4f\n",
		        SIGS[i][1], g.n, g.med, g.mean, g.p5, g.p95, SIGS[i][1], sgn.n, sgn.med, sgn.mean, sgn.p5, sgn.p95, SIGS[i][1], ver.n, ver.med, ver.mean, ver.p5, ver.p95);
		OQS_SIG_free(s); free(pk); free(sk); free(sg);
	}
	OQS_destroy();
	return 0;
}
