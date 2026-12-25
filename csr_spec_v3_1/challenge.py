"""Independent post-seal construction of counterexample states."""

from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
import json

from csr_spec_v3 import planning, e4, finite
from csr_spec_v3_1 import independent_wire_decode as wire
from csr_spec_v3_1.common import case_from, pack, select_archive
from csr_spec_v3_1.transport import Store, namespace


def mutation(label, S):
    if label in ("drop_winning_leaf", "wrong_key_alias"):
        key = "/kargo/upstream/u1"
        return {key: S[key]["value"] | {"verified_stages": []}}
    changes = {
        "drop_export_dep": {"/release/provenance_ref": {"ref": "ticket-B"}},
        "drop_revoked": {"/revoked/admission": {"revoked": True}},
        "drop_spent": {"/single_use/g1": {"request_id": "other", "grant": "g1"}},
        "drop_ledger_guard": {"/release_ledger/r1": {"prior": True}},
        "redundant_conservative_compare": {"/unrelated": {"stable": False}},
        "clean_K014": {"/release/provenance_ref": {"ref": "ticket-B"}},
        "clean_C2": {"/single_use/g1": {"request_id": "other", "grant": "g1"}},
    }
    return changes.get(label, {})


def in_domain(S, T, axes):
    if not S.keys() <= T.keys():
        return False
    for name, future in T.items():
        if future != S.get(name):
            if future["rev"] <= S.get(name, {}).get("rev", 0) or future["value"] not in axes.get(name, []):
                return False
    return True


def assess(item, T, kargo, fixture):
    plan = wire.transaction(pack(item["wire"]), planning.MODELED)
    S = item["S"]
    revision = item["revision"]
    if item["fixture"] == "C2":
        s0 = finite.legacy_expected(fixture["contract"], planning.pack_state(S), fixture["request"], fixture["inputs"])
        judge = finite.legacy_expected(fixture["contract"], planning.pack_state(T), fixture["request"], fixture["inputs"])
    else:
        request = e4.with_id(kargo.request, "r1")
        s0 = planning.expected(kargo, item["mode"], S, S, revision, request)
        judge = planning.expected(kargo, item["mode"], S, T, revision, request)
    flags = []
    if s0["allows_commit"] and not wire.holds(plan, S):
        flags.append("S0_version_alignment")
    passes = wire.holds(plan, T)
    if passes:
        if not judge["allows_commit"]:
            flags.append("I1")
        if plan.then != judge["writes"]:
            flags.append("I4")
    elif plan.otherwise:
        flags.append("I4_fail_branch_write")
    return passes, flags


def run(seal_file, expected, source, run_id):
    raw = seal_file.read_bytes()
    if sha256(raw).hexdigest() != expected:
        raise RuntimeError("Phase seal digest disagrees")
    sealed = json.loads(raw)
    kargo = next(case_from(row) for row in select_archive(source, "e1_case") if row["case"] == "K014")
    fixture = e4.fixtures()[1]
    rows = []
    for item in sealed:
        S = item["S"]
        writes = mutation(item["label"], S)
        T = S | {key: {"rev": item["revision"] + 1, "value": value} for key, value in writes.items()}
        domain = in_domain(S, T, item["axes"])
        passed, failures = assess(item, T, kargo, fixture)
        rows.append({"label": item["label"], "changed": writes, "in_domain": domain,
                     "compares_pass": passed, "violations": failures,
                     "matches_frozen_verdict": domain and (bool(failures) == item["reject"])})

    store = Store(namespace(run_id, "a1-domain-boundary", "c2"))
    store.change(e4.fresh_values(fixture))
    key = "/single_use/g1"
    store.change({key: {"grant": "g1", "request_id": "earlier"}})
    _, consumed, before_raw = store.snapshot()
    answer = store.delete_spent(key)
    _, deleted, after_raw = store.snapshot()
    outside = {"operation": "DELETE", "deleted_key": key, "deleted_count": int(answer["deleted"]),
               "inside_domain": in_domain(consumed, deleted, {}), "verdict": "out_of_domain_no_claim",
               "readback_before": before_raw.decode(), "readback_after": after_raw.decode()}
    return {"seal_sha256": expected, "cases": rows, "outside": outside}


def main():
    args = ArgumentParser(description=__doc__)
    args.add_argument("--seal", type=Path, required=True)
    args.add_argument("--sha", required=True)
    args.add_argument("--archive", type=Path, required=True)
    args.add_argument("--run", required=True)
    p = args.parse_args()
    print(pack(run(p.seal, p.sha, p.archive, p.run)).decode())


if __name__ == "__main__":
    main()
