/* Measures key generation and the two operations of the algorithms of the paper that OpenSSL 3.5 provides (ML-KEM, ML-DSA, SLH-DSA-SHAKE)
 * through the EVP API and prints a CSV in the format of papers/perf_data (cite_key,page,name,level,keygen_ms,op1_ms,op2_ms,pk_bytes,size_bytes)
 * on stdout and a detail table (n, median, mean, p5, p95 in ms) on stderr. Sizes come from the library. HQC and FALCON are not in OpenSSL 3.5.
 *
 * Single thread, CLOCK_MONOTONIC, message of 1024 bytes for signatures, median of the individual runs. The timing of each operation includes the
 * creation of the EVP context (as an application using the EVP API pays it), which the liboqs program does not have; this is a difference of the
 * two programs and is stated in the paper.
 * Usage: bench_openssl [min_seconds_per_operation] [cite_key] [KEM|SIG]
 * Build, see tools/README_bench.md.                                                                                                            */
#include <openssl/evp.h>
#include <openssl/core_names.h>
#include <openssl/params.h>
#include <openssl/err.h>
#include <openssl/crypto.h>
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
#define CHECK(X) do { if (!(X)) { fprintf(stderr, "# failed at line %d: %s\n", __LINE__, #X); ERR_print_errors_fp(stderr); exit(1); } } while (0)

/* {OpenSSL name, name in the paper, NIST category}. The category is the one the standards (FIPS 203, 204, 205) assign; OpenSSL does not report it
 * for every algorithm, so it is written here and not measured. */
static const char *KEMS[][3] = { {"ML-KEM-512","ML-KEM-512","1"},{"ML-KEM-768","ML-KEM-768","3"},{"ML-KEM-1024","ML-KEM-1024","5"} };
static const char *SIGS[][3] = { {"ML-DSA-44","ML-DSA-44","2"},{"ML-DSA-65","ML-DSA-65","3"},{"ML-DSA-87","ML-DSA-87","5"},
                                 {"SLH-DSA-SHAKE-128s","SLH-DSA-128s","1"},{"SLH-DSA-SHAKE-192s","SLH-DSA-192s","3"},{"SLH-DSA-SHAKE-256s","SLH-DSA-256s","5"} };

static size_t pk_len(EVP_PKEY *k) {
	size_t n = 0;
	CHECK(EVP_PKEY_get_octet_string_param(k, OSSL_PKEY_PARAM_PUB_KEY, NULL, 0, &n));
	return n;
}
int main(int argc, char **argv) {
	double min_s = argc > 1 ? atof(argv[1]) : 0.5;
	const char *key = argc > 2 ? argv[2] : "own:openssl";
	const char *only = argc > 3 ? argv[3] : "";
	if (!strcmp(only, "X25519")) {          /* classical part of a hybrid key exchange: key generation and one derivation (EVP, context creation timed) */
		EVP_PKEY *ka = EVP_PKEY_Q_keygen(NULL, NULL, "X25519"), *kb = EVP_PKEY_Q_keygen(NULL, NULL, "X25519");
		CHECK(ka && kb);
		unsigned char s1[32], s2[32];
		size_t l1 = sizeof s1, l2 = sizeof s2, plen = pk_len(ka);
		stat_t g, d;
		RUN(g, { EVP_PKEY *t = EVP_PKEY_Q_keygen(NULL, NULL, "X25519"); CHECK(t); EVP_PKEY_free(t); });
		RUN(d, { EVP_PKEY_CTX *c = EVP_PKEY_CTX_new_from_pkey(NULL, ka, NULL); l1 = sizeof s1;
		         CHECK(EVP_PKEY_derive_init(c) > 0 && EVP_PKEY_derive_set_peer(c, kb) > 0 && EVP_PKEY_derive(c, s1, &l1) > 0); EVP_PKEY_CTX_free(c); });
		EVP_PKEY_CTX *c2 = EVP_PKEY_CTX_new_from_pkey(NULL, kb, NULL);
		CHECK(EVP_PKEY_derive_init(c2) > 0 && EVP_PKEY_derive_set_peer(c2, ka) > 0 && EVP_PKEY_derive(c2, s2, &l2) > 0);
		CHECK(l1 == l2 && !memcmp(s1, s2, l1));
		printf("{\"name\": \"X25519\", \"pk_bytes\": %zu, \"keygen_ms\": %.4f, \"derive_ms\": %.4f, \"runs_keygen\": %d, \"runs_derive\": %d}\n", plen, g.med, d.med, g.n, d.n);
		return 0;
	}
	int do_kem = !*only || !strcmp(only, "KEM"), do_sig = !*only || !strcmp(only, "SIG");
	if (do_kem) {
		printf("cite_key,page,name,level,keygen_ms,op1_ms,op2_ms,pk_bytes,size_bytes\n");
		fprintf(stderr, "name,op,n,median_ms,mean_ms,p5_ms,p95_ms\n");
	}
	for (size_t i = 0; do_kem && i < sizeof KEMS / sizeof *KEMS; i++) {
		EVP_PKEY *pk = EVP_PKEY_Q_keygen(NULL, NULL, KEMS[i][0]);
		if (!pk) { fprintf(stderr, "# %s not available\n", KEMS[i][0]); continue; }
		size_t ctl = 0, ssl = 0, ctl2 = 0, ssl2 = 0;
		EVP_PKEY_CTX *c0 = EVP_PKEY_CTX_new_from_pkey(NULL, pk, NULL);
		CHECK(EVP_PKEY_encapsulate_init(c0, NULL) > 0 && EVP_PKEY_encapsulate(c0, NULL, &ctl, NULL, &ssl) > 0);
		EVP_PKEY_CTX_free(c0);
		unsigned char *ct = malloc(ctl), *ss = malloc(ssl), *ss2 = malloc(ssl);
		stat_t g, e, d;
		RUN(g, { EVP_PKEY *t = EVP_PKEY_Q_keygen(NULL, NULL, KEMS[i][0]); CHECK(t); EVP_PKEY_free(t); });
		RUN(e, { EVP_PKEY_CTX *c = EVP_PKEY_CTX_new_from_pkey(NULL, pk, NULL); ctl2 = ctl; ssl2 = ssl;
		         CHECK(EVP_PKEY_encapsulate_init(c, NULL) > 0 && EVP_PKEY_encapsulate(c, ct, &ctl2, ss, &ssl2) > 0); EVP_PKEY_CTX_free(c); });
		RUN(d, { EVP_PKEY_CTX *c = EVP_PKEY_CTX_new_from_pkey(NULL, pk, NULL); ssl2 = ssl;
		         CHECK(EVP_PKEY_decapsulate_init(c, NULL) > 0 && EVP_PKEY_decapsulate(c, ss2, &ssl2, ct, ctl2) > 0); EVP_PKEY_CTX_free(c); });
		if (ssl2 != ssl || memcmp(ss, ss2, ssl)) { fprintf(stderr, "# %s: shared secrets differ\n", KEMS[i][0]); return 1; }
		printf("%s,measured,%s,%d,%.4f,%.4f,%.4f,%zu,%zu\n", key, KEMS[i][1], atoi(KEMS[i][2]), g.med, e.med, d.med, pk_len(pk), ctl);
		fprintf(stderr, "%s,keygen,%d,%.4f,%.4f,%.4f,%.4f\n%s,encaps,%d,%.4f,%.4f,%.4f,%.4f\n%s,decaps,%d,%.4f,%.4f,%.4f,%.4f\n",
		        KEMS[i][1], g.n, g.med, g.mean, g.p5, g.p95, KEMS[i][1], e.n, e.med, e.mean, e.p5, e.p95, KEMS[i][1], d.n, d.med, d.mean, d.p5, d.p95);
		free(ct); free(ss); free(ss2); EVP_PKEY_free(pk);
	}
	for (size_t i = 0; do_sig && i < sizeof SIGS / sizeof *SIGS; i++) {
		EVP_PKEY *pk = EVP_PKEY_Q_keygen(NULL, NULL, SIGS[i][0]);
		if (!pk) { fprintf(stderr, "# %s not available\n", SIGS[i][0]); continue; }
		unsigned char msg[1024];
		for (int j = 0; j < 1024; j++) msg[j] = (unsigned char)(j * 31 + 7);
		size_t sl = 0;
		EVP_MD_CTX *m0 = EVP_MD_CTX_new();
		CHECK(EVP_DigestSignInit_ex(m0, NULL, NULL, NULL, NULL, pk, NULL) > 0 && EVP_DigestSign(m0, NULL, &sl, msg, sizeof msg) > 0);
		EVP_MD_CTX_free(m0);
		unsigned char *sg = malloc(sl);
		size_t used = sl, maxsl = 0;
		stat_t g, sgn, ver;
		RUN(g, { EVP_PKEY *t = EVP_PKEY_Q_keygen(NULL, NULL, SIGS[i][0]); CHECK(t); EVP_PKEY_free(t); });
		RUN(sgn, { EVP_MD_CTX *c = EVP_MD_CTX_new(); used = sl;
		           CHECK(EVP_DigestSignInit_ex(c, NULL, NULL, NULL, NULL, pk, NULL) > 0 && EVP_DigestSign(c, sg, &used, msg, sizeof msg) > 0);
		           if (used > maxsl) maxsl = used; EVP_MD_CTX_free(c); });
		RUN(ver, { EVP_MD_CTX *c = EVP_MD_CTX_new();
		           CHECK(EVP_DigestVerifyInit_ex(c, NULL, NULL, NULL, NULL, pk, NULL) > 0 && EVP_DigestVerify(c, sg, used, msg, sizeof msg) > 0);
		           EVP_MD_CTX_free(c); });
		printf("%s,measured,%s,%d,%.4f,%.4f,%.4f,%zu,%zu\n", key, SIGS[i][1], atoi(SIGS[i][2]), g.med, sgn.med, ver.med, pk_len(pk), sl);
		fprintf(stderr, "%s,keygen,%d,%.4f,%.4f,%.4f,%.4f\n%s,sign,%d,%.4f,%.4f,%.4f,%.4f\n%s,verify,%d,%.4f,%.4f,%.4f,%.4f\n",
		        SIGS[i][1], g.n, g.med, g.mean, g.p5, g.p95, SIGS[i][1], sgn.n, sgn.med, sgn.mean, sgn.p5, sgn.p95, SIGS[i][1], ver.n, ver.med, ver.mean, ver.p5, ver.p95);
		free(sg); EVP_PKEY_free(pk);
	}
	return 0;
}
