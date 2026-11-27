"""Offline corruptions of copied real audit evidence, with no network or write access."""
from base64 import b64decode
from copy import deepcopy

from ..judge.stage3_evidence import audit_control


SPECS = (
    ("M1", "normal_B", "B", "missing_or_wrong_compare:/acl/prod"),
    ("M2", "normal_B", "B", "consumption_mismatch"),
    ("M3", "config_refresh", "A", "strict_config_changed"),
    ("M4", "normal_B", "B", "binding_mismatch"),
)


def alter_copy(control, mutation):
    sample = deepcopy(control)
    event = next(row for row in sample["etcd_revision_log"]
                 if row["kind"] == "txn" and row["purpose"] == "release" and row["succeeded"])
    ledger = next(value for key, value in event["writes"].items() if key.startswith("/release_ledger/"))
    witnesses = ledger["witnesses"]
    if mutation == "M1":
        event["compares"].pop("/acl/prod")
        event["wire_compares"] = [wire for wire in event["wire_compares"]
                                  if not b64decode(wire["key"]).endswith(b"/acl/prod")]
    elif mutation == "M2":
        scan = witnesses["scan"]["witness_id"]
        row = next(e for e in sample["verifier_consumption_log"] if e["kind"] == "consume"
                   and e["verification_id"] == scan)
        digest = row["inputs"]["/artifact/app"]["digest"]
        row["inputs"]["/artifact/app"]["digest"] = digest[:-1] + ("1" if digest[-1] == "0" else "0")
    elif mutation == "M3":
        witnesses["appr"] = next(e["witness"] for e in sample["verifier_consumption_log"]
                                 if e["kind"] == "issued" and e["witness"]["predicate"] == "APPROVED")
    elif mutation == "M4":
        ledger["action"]["principal"] = "bob"
    sample["ledger_entry"]["value"] = deepcopy(ledger)
    return sample


def offline_self_test(controls, policy):
    results = []
    for mutation, name, contract, expected in SPECS:
        original = next(row for row in controls if row["control"] == name and row["contract"] == contract)
        verdict, findings = audit_control(original, policy)
        if original["etcd_version"] != "3.5.5" or findings or verdict.legitimate_commits != 1:
            raise ValueError(f"Ineligible real evidence for {mutation}")
        modified = alter_copy(original, mutation)
        verdict, findings = audit_control(modified, policy, offline=True)
        results.append({"record": "offline_mutation_check", "mutation": mutation, "required": expected,
                        "detected": expected in findings and verdict.unauthorized_commits == 1,
                        "findings": findings, "fixture": modified})
    return results
