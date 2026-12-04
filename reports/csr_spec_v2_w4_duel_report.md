# CSR-Spec v2 Week 4 — paired engineering comparison

Real etcd v3.5.5. Plan SHA-256 `b209229890d69378acb62ed07a8af95d2ba595983ee9e611e522ccdec470b4b3`. Raw SHA-256 `630451f2ec4685667d34c3aef340870c69ef004de6d033ef452a2b36995bc7c5`.

## Paired correctness

**137 cases × 3 arms = 411 units.** The two evaluators implement the same observed-mirror semantics. Kargo uses the factual post-hoc field projection in all arms. Exp4+ includes digest rollback and two race controls.

| Suite | Cases | Arm | Verdict counts |
|---|---:|---|---|
| Exp4 | 22 | CSR-Spec v2 | match: 30 |
| Exp4 | 22 | Handwritten_FlatCache | match: 30 |
| Exp4 | 22 | FullReverify_Correct | match: 30 |
| Exp4+ | 3 | CSR-Spec v2 | match: 5 |
| Exp4+ | 3 | Handwritten_FlatCache | match: 5 |
| Exp4+ | 3 | FullReverify_Correct | match: 5 |
| Kargo | 29 | CSR-Spec v2 | Correct Allow: 10, Correct Reject: 14, Race control: 3, Unexpressible / Abstain: 2 |
| Kargo | 29 | Handwritten_FlatCache | Correct Allow: 10, Correct Reject: 14, Race control: 3, Unexpressible / Abstain: 2 |
| Kargo | 29 | FullReverify_Correct | Correct Allow: 10, Correct Reject: 14, Race control: 3, Unexpressible / Abstain: 2 |
| Sigstore | 83 | CSR-Spec v2 | Correct Allow: 49, Correct Reject: 27, Race control: 3, Unexpressible / Abstain: 4 |
| Sigstore | 83 | Handwritten_FlatCache | Correct Allow: 49, Correct Reject: 27, Race control: 3, Unexpressible / Abstain: 4 |
| Sigstore | 83 | FullReverify_Correct | Correct Allow: 49, Correct Reject: 27, Race control: 3, Unexpressible / Abstain: 4 |

Real-etcd race controls: **18/18** passed. This includes the supplementary full-read controls.
Pairwise differences in verdict, CAS result, ledger effect, read set, or lock set: **0**.

## Maintenance

| Change | DSL files / hunks / LOC | Handwritten files / hunks / LOC | Omitted dependency caught |
|---|---:|---:|---|
| Add one Kargo OneOf upstream | 1/3/12 | 1/1/2 | upstream3 |
| Add third authority to Sigstore policy 1 | 1/3/12 | 1/1/2 | authority3 |
| Replace exact configuration with bounded replica scope | 1/1/10 | 1/1/2 | scope |
| Require an independent AWS maintenance window | 1/2/18 | 1/1/2 | maintenance |
| Change approval from multi-use to single-use | 1/1/2 | 1/1/2 | spent |
| Switch artifact from issuance revision to content identity | 1/1/5 | 1/1/2 | — |
| Raise completed soak requirement | 1/1/2 | 1/1/2 | — |
| Add namespace to an existing numeric envelope | 1/1/5 | 1/1/2 | — |

LOC counts inserted and removed lines. Frozen engine LOC changed: **0**. The strong handwritten baseline co-locates its condition and support in each branch. These controlled edits therefore establish neither a two-location requirement nor a declaration LOC advantage. All omitted-lock cases were checked on read and compare plans offline. The before/after files and full diffs are retained.

## Repeated verification and wall-clock latency

| Project | Arm | n | ec calls | Bandit calls | Repeated tool calls | Predicate evaluations / repeats | p50 / p95 ms | Txn.If p50 / p95 ms |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Kargo | CSR-Spec v2 | 24 | 0 | 0 | 0 | 36 / 0 | 28.429 / 116.116 | 29.758 / 156.293 |
| Sigstore | CSR-Spec v2 | 24 | 0 | 0 | 0 | 28 / 0 | 20.431 / 110.739 | 20.273 / 105.192 |
| Conforma | CSR-Spec v2 | 24 | 8 | 8 | 0 | 120 / 0 | 218.385 / 864.208 | 50.602 / 119.975 |
| Kargo | Handwritten_FlatCache | 24 | 0 | 0 | 0 | 36 / 0 | 21.405 / 129.087 | 28.477 / 130.014 |
| Sigstore | Handwritten_FlatCache | 24 | 0 | 0 | 0 | 28 / 0 | 16.093 / 79.067 | 26.250 / 81.474 |
| Conforma | Handwritten_FlatCache | 24 | 8 | 8 | 0 | 120 / 0 | 206.734 / 862.441 | 38.033 / 145.803 |
| Kargo | FullReverify_Correct | 24 | 0 | 0 | 0 | 168 / 132 | 15.970 / 135.820 | 20.019 / 294.181 |
| Sigstore | FullReverify_Correct | 24 | 0 | 0 | 0 | 120 / 92 | 16.774 / 81.275 | 16.773 / 75.869 |
| Conforma | FullReverify_Correct | 24 | 24 | 24 | 32 | 120 / 0 | 698.063 / 1037.033 | 44.040 / 319.017 |

Conforma uses actual ec v0.10.69 and Bandit 1.9.2 from the local fixture. Kargo and Sigstore use sealed native evidence replay and time the policy predicates and etcd transactions. Both flat-cache arms use the same verifier-result cache in the timing harness, keyed on the Conforma inputs or the scanned source hash. Per-predicate reuse is counted separately inside each gate. The full revalidation arm evaluates the same policy and uses the same minimum-witness locking, with both caches disabled. Timing columns use the sample median and the nearest-rank 95th percentile per project. Timed outcome, read, lock, CAS or ledger parity differences: none.
