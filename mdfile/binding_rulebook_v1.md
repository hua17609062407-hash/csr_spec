# Release Evidence Binding Classification Rulebook (v1.0 — Frozen Before Exp 6)

> **Purpose**: A provider-agnostic, 1-page operational decision procedure for mapping any upstream release-policy prerequisite onto a linearized atomic commit gate (`etcd Txn.If`). This rulebook is frozen by SHA-256 **before** inspecting or mapping the held-out unseen release component (**Exp 6: Kyverno CLI**).

---

## Part 1: The 1-Page Frozen Binding Rulebook (Rules R1–R6)

Given an upstream release-policy prerequisite or field $p$ and its governing documentation, apply **R1–R6** in order. Every read key $k \in \mathrm{ReadSet}(S)$—regardless of its issuance-time class—**MUST** still be locked to its snapshot-observed revision $\mathrm{ModRev}(k) = \mathrm{modrev}_S(k)$ inside the atomic commit transaction (`Txn.If`) to prevent post-evaluation TOCTOU races.

| Rule | Diagnostic Question on Upstream Policy Text | Assigned Binding Class | Pre-Commit Check on Snapshot $S$ | Commit-Time `Txn.If` Lock |
|---|---|---|---|---|
| **R1** | Does changing $p$ alter the trust root, signing key, reviewer eligibility, or security policy under which the approval/attestation was evaluated (or does upstream text state that any change permanently invalidates prior approval)? | **`ISSUANCE_PINNED_REVISION`** | $\mathrm{modrev}_S(k) = g.\mathrm{versions}[k]$ | $\mathrm{ModRev}(k) = \mathrm{modrev}_S(k)$ |
| **R2** | Is $p$ a verifiable artifact/payload whose upstream validity rule checks cryptographic digest or canonical content equality (so restoring $D_0\!\to\!D_1\!\to\!D_0$ remains valid while R1 trust roots hold)? | **`CONTENT_IDENTITY`** | $\mathrm{digest}(S[k]) = g.\mathrm{expected\_digest}$ | $\mathrm{ModRev}(k) = \mathrm{modrev}_S(k)$ |
| **R3** | Is $p$ a transient operational/environmental gate (e.g., freeze calendar, maintenance window, live toggle) that blocks execution while closed and permits the **same** approval to proceed once reopened? | **`EXECUTION_TIME_PREDICATE`** | Separate key from R1; evaluate live predicate $P(S[k])$ | $\mathrm{ModRev}(k) = \mathrm{modrev}_S(k)$ |
| **R4** | For mutable deployment parameters (e.g., replicas, CPU, namespace/label scope), does upstream documentation explicitly authorize bounded variation $C \in L$ under an existing approval/exception without re-approval? | **`SCOPED_ENVELOPE`** (if Yes)<br>**`EXACT_STATE`** (if No) | $\mathrm{bounded}(S[k], L)$ (Scoped)<br>$\mathrm{modrev}_S(k) = g.\mathrm{versions}[k]$ (Exact) | $\mathrm{ModRev}(k) = \mathrm{modrev}_S(k)$ |
| **R5** | Does upstream documentation bind one approval to at most one execution (`SINGLE_USE`) or permit repeated independent executions (`MULTI_USE`)? For any retry carrying an existing `request_id`/token, compare canonical request-body digest `req_digest`. | **`SINGLE_USE` / `MULTI_USE`** + **`BODY_IDEMPOTENCY`** | If `SINGLE_USE`: require `/single_use/<id>` absent. If `/release_ledger/<q>` exists: `already_committed` iff `stored.req_digest == h_a` else `conflict`. | If `SINGLE_USE`: $\mathrm{ModRev}(\texttt{/single\_use/<id>}) = 0$ + `Put` |
| **R6** | Does upstream documentation omit or leave ambiguous whether restoration ($a\!\to\!b\!\to\!a$), parameter edits, or concurrent retries remain valid under an existing grant? | **`AMBIGUOUS`** *(mandatory escape hatch)* | **Do NOT guess.** Record missing upstream specification and flag for human/maintainer clarification. | N/A until resolved |

### Calibration Examples (From Already-Studied Exp 4 Platforms Only)
1. **Google Cloud Binary Authorization image digest** → **R2 (`CONTENT_IDENTITY`)** + **R5 (`MULTI_USE`)**; attestor public key/policy → **R1 (`ISSUANCE_PINNED_REVISION`)**.
2. **AWS Change Manager Change Calendar (`OPEN`/`CLOSED`)** → **R3 (`EXECUTION_TIME_PREDICATE`)** (must NOT share a key with R1 `/policy/ver`); **`ClientToken`** → **R5 (`SINGLE_USE` + `BODY_IDEMPOTENCY`)**.
3. **GitHub PR review diff/merge-base (with dismiss stale reviews)** → **R1/R4 (`EXACT_STATE`)** + **R5 (`SINGLE_USE`)**.

---

## Part 2: Exp 6 Pre-Registration Protocol — Held-Out Transfer to Unseen `Kyverno CLI`

### 2.1 Why Kyverno (`kyverno apply`)?
* **Genuinely unseen**: Never referenced in Stages 1–4 or Exp 2–5.
* **100% locally executable & open-source**: `kyverno apply` evaluates real Kubernetes manifests and official Kyverno `ClusterPolicy` / `PolicyException` YAML files locally with zero cluster or cloud APIs (exact `kyverno` binary version & SHA-256 locked in `exp6_freeze.json`).
* **Covers all high-discrimination release behaviors + closes the `Scoped` gap**:
  1. **Artifact digest restoration (`K01`: `D0 → D1 → D0`)** via Kyverno `verifyImages` (with local Cosign keypair / OCI or offline image verification);
  2. **Signing key / policy generation change (`K02`)** via `ClusterPolicy` trust-root rotation;
  3. **Real-world `Scoped` parameter envelope (`K03`, `K04`)** via Kyverno `validate` / `PolicyException` permitting in-envelope edits (e.g., `replicas <= 5` in namespace `staging`) while rejecting out-of-envelope edits (`replicas = 8` or `prod`)—providing the first real open-source grounding for the `Scoped` quadrant;
  4. **Time/condition window reopening (`K05`)** via Kyverno admission precondition / exception activation window (or label/context gate toggling `CLOSED → OPEN`), plus concurrent race control (`K05_race` / `K01_race`);
  5. **Intentionally underspecified / edge-case clause (`K06`)** testing whether **R6 (`AMBIGUOUS`)** fires honestly when upstream Kyverno policy semantics do not specify consumption multiplicity (`SINGLE_USE` vs. `MULTI_USE`—Kyverno is a stateless admission controller, so multiplicity is not defined by Kyverno itself!).

### 2.2 Strict Two-Role Blind Workflow & Honest Reporting Metrics
1. **Freeze First**: Lock SHA-256 of `binding_rulebook_v1.md` and `exp6_freeze.json` before running any Kyverno or `etcd` command.
2. **Role A (Upstream Spec & Native CLI Oracle)**: Record expected verdicts for `K01–K06` strictly from official Kyverno docs and real `kyverno apply` JSON/exit-code output—without referencing `DecoupledRelease`.
3. **Role B (Rulebook Mapper)**: Map each clause `K01–K06` onto our `etcd` gate using **only R1–R6** from Part 1, logging verbatim:
   - Assigned rule (`R1–R6`),
   - Whether **zero new adapter special cases** were needed (or exact code delta if needed),
   - Any clause hitting **R6 (`AMBIGUOUS`)** and the exact missing upstream information,
   - Live `etcd v3.5.5` outcome + `wire_compares` vs. native `kyverno apply` outcome.
4. **Scientific Reporting Standard**: Even if 1–2 clauses hit `R6 (AMBIGUOUS)` or expose a rulebook gap (e.g., Kyverno's stateless admission leaving `SINGLE_USE` vs. `MULTI_USE` unspecified), report every such case prominently in the paper—this directly answers ASE's transferability question.
