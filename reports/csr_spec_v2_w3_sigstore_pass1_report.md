# CSR-Spec v2 Week 3 — Sigstore Policy Controller

Official commit `36603894f3b34cb6efe7d481a16931e4d346f745`. Go `go version go1.27.3 linux/amd64`. Real etcd v3.5.5.
Native truth SHA-256 `f5212321e932ca9ece5f8278b2f51bccc3d090f2cb71c1846370759492ff358e`, locked before the adapter and declaration. First decision capture SHA-256 `766380eec1450980719d7ba8334ebdede8cd540ce76eec0aaed3447baefb90b6`, locked before unblinding.

| Source | Correct Allow | Correct Reject | False Allow | False Reject | Unexpressible / Abstain | Native Undetermined |
|---|---:|---:|---:|---:|---:|---:|
| supplement | 3 | 1 | 0 | 0 | 0 | 0 |
| upstream | 45 | 26 | 0 | 0 | 4 | 0 |
| integration | 1 | 0 | 0 | 0 | 0 | 0 |

Adapter decision branches **0**. Frozen core diff LOC **0**. Generated contract declaration LOC **12**.

| Race | Txn.If | Changed locked keys | Expected |
|---|---|---|---|
| Sigstore_AND_of_OR_SiblingChurn | True | None | PASS |
| Sigstore_AND_of_OR_Policy2Revoke | False | /sigstore/a_i0_p1_a0 | PASS |
| Sigstore_AND_of_OR_SiblingChurn_FullReadControl | False | /sigstore/a_i0_p0_a0 | PASS |

Consumption and idempotency returned `ABSTAIN_UNSPECIFIED` with zero etcd operations.
The official webhook admission tests passed using their original test verifier stubs. Four supplementary native calls test nested combinations independently of those counts. Conforma and Policy Controller share the Sigstore ecosystem and use independent policy evaluators. etcd locks the observed mirrors.

Ancillary package audit failures are retained separately from admission decisions. See the native lock and complete Go JSON logs for registry, policy and configuration tests.

| Case | Native test | Bucket | Gate reason |
|---|---|---|---|
| S017 | TestCSR_ValidatePodSpec/simple,_authority_keyless_checks_out,_good_fulcio,_bad_cip_policy | Unexpressible / Abstain | ['custom policy over aggregated verification results'] |
| S018 | TestCSR_ValidatePodSpec/simple,_authority_keyless_checks_out,_good_fulcio,_bad_cip_policy | Unexpressible / Abstain | ['custom policy over aggregated verification results'] |
| S055 | TestCSR_ValidatePodSpecNonDefaultNamespace/simple,_authority_keyless_checks_out,_good_fulcio,_bad_cip_policy | Unexpressible / Abstain | ['custom policy over aggregated verification results'] |
| S056 | TestCSR_ValidatePodSpecNonDefaultNamespace/simple,_authority_keyless_checks_out,_good_fulcio,_bad_cip_policy | Unexpressible / Abstain | ['custom policy over aggregated verification results'] |
