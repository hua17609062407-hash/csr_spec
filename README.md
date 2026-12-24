# CSR-Spec Reviewer Artifact

CSR-Spec compiles release-evidence contracts into atomic compare-and-write transactions. This snapshot contains the implementation, the v3 report, and evidence suitable for anonymous review.

## Repository layout

- `csr_spec_v2/` contains the eight frozen core modules, platform adapters, and Week 1–5 experiment code.
- `csr_spec_v2_1/` contains the bounded witness selector and follow-up experiments.
- `csr_spec_v2_2/` contains the original independent reference interpreter and validation fixtures.
- `csr_spec_v3/` contains the E0–E4 runners and the independent validator in `independent_spec_v3.py`.
- `reports/` contains retained raw logs, the v3 report, and `v3_freeze.json`.
- `archived_data/` contains retained datasets, captures, and earlier freeze manifests.

## Data availability

The repository includes the original v3, v2, v2.1, and v2.2 raw logs referenced in the paper.

- [`csr_spec_v3_raw.jsonl.gz`](reports/csr_spec_v3_raw.jsonl.gz)
- [`csr_spec_v2_w1b_raw.jsonl`](reports/csr_spec_v2_w1b_raw.jsonl)
- [`csr_spec_v2_w4_duel_raw.jsonl`](reports/csr_spec_v2_w4_duel_raw.jsonl)
- [`csr_spec_v2_w5_witness_raw.jsonl`](reports/csr_spec_v2_w5_witness_raw.jsonl)
- [`csr_spec_v2_1_polish_raw.jsonl`](reports/csr_spec_v2_1_polish_raw.jsonl)
- [`csr_spec_v2_2_verify_raw.jsonl`](reports/csr_spec_v2_2_verify_raw.jsonl)

The historical freeze manifests are included in the archive.

- [`csr_spec_v2_freeze.json`](archived_data/csr_spec_v2_week1/csr_spec_v2_freeze.json)
- [`v2_1_freeze.json`](archived_data/csr_spec_v2_1_polish/v2_1_freeze.json)
- [`v2_2_freeze.json`](archived_data/csr_spec_v2_2_verify/v2_2_freeze.json)

Verify the original v3 trace from the repository root.

```sh
gunzip -c reports/csr_spec_v3_raw.jsonl.gz | sha256sum
```

The expected SHA-256 is `184e1ab6d8eb9c08a3ac47740c33ebb805fb96dfc2da8b0f95750d05a767a7f2`, as recorded in `reports/v3_freeze.json`.

The path loaders use `archived_data/` by default. Set `CSR_SPEC_DATA_DIR` to use an external archive root. The eight frozen core modules, the specified historical interpreter and witness files, and all retained raw logs are byte-identical to their archived originals. The v3 freeze manifest remains the record of the original run. Its source hashes identify that run's versions of the path loaders.

The v3 runners require the original toolchain, the full historical baseline, and the preregistration file for a full rerun. An externally supplied preregistration can be selected with `CSR_SPEC_SPEC`.
