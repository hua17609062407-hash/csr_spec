"""Reconstruct historical comparison sets using the sealed proof and wire evidence."""

from base64 import b64decode
from collections import Counter

from csr_spec_v2.week1_freeze import proof_supports

from .common import ROOT, emit, jsonl, require

CONTROL_PREFIXES = ("/approval/", "/revoked/", "/release_ledger/", "/single_use/", "/verification_receipts/")


def run(stream):
    outcomes = Counter()
    abort_keys = Counter()
    exact = 0
    seen = set()
    for batch in ("w1a", "w1b"):
        source = ROOT / "reports" / f"csr_spec_v2_{batch}_raw.jsonl"
        for trial in jsonl(source):
            if trial["record"] != f"{batch}_trial":
                continue
            unit = trial.get("unit") or f"{trial['suite']}/{trial['case']}/{trial['strategy']}"
            journal = {entry["seq"]: entry for entry in trial["etcd_revision_log"] if entry["kind"] == "txn"}
            for attempt in trial["attempts"]:
                seq = attempt["txn_seq"]
                if seq is None:
                    continue
                txn = journal[seq]
                identity = (batch, unit, attempt["attempt_id"])
                require(identity not in seen, f"Repeated historical transaction identity: {identity}")
                seen.add(identity)
                proof = attempt["explanation"]
                snapshot = trial["historical_snapshots"][str(proof["gate_snapshot"]["revision"])]
                controls = {key for key in proof["gate_snapshot"]["cells"] if key.startswith(CONTROL_PREFIXES)}
                candidates = [support | controls for support in proof_supports(proof["proof"])]
                minimum = min(map(len, candidates))
                wire = {}
                for clause in txn["wire_compares"]:
                    physical = b64decode(clause["key"], validate=True).decode()
                    require(physical.startswith(trial["namespace"]) and
                            clause["target"] == "MOD" and clause["result"] == "EQUAL", "Unexpected historical compare")
                    wire[physical[len(trial["namespace"]) - 1:]] = int(clause["mod_revision"])
                before = trial["historical_snapshots"][str(txn["before_etcd_revision"])]
                changed = sorted(key for key, rev in wire.items() if before.get(key, {}).get("rev", 0) != rev)
                matched = (len(wire) == minimum == len(txn["wire_compares"]) and set(wire) in candidates and
                           wire == txn["compares"] and all(snapshot.get(key, {}).get("rev", 0) == rev for key, rev in wire.items()))
                exact += matched
                outcomes[batch, txn["succeeded"]] += 1
                if batch == "w1a" and not txn["succeeded"]:
                    abort_keys[tuple(changed)] += 1
                emit(stream, "e0_txn_audit", batch=batch, unit_id=unit, attempt_id=identity[2], txn_seq=seq,
                     outcome=attempt["outcome"], succeeded=txn["succeeded"], wire_compare_count=len(wire),
                     expected_min_count=minimum, exact_match=matched, changed_keys=changed, wire_mod_revisions=wire,
                     minimum_key_sets=sorted(sorted(candidate) for candidate in candidates if len(candidate) == minimum))
    require(outcomes == {("w1a", True): 92, ("w1a", False): 22, ("w1b", True): 2, ("w1b", False): 2},
            "Historical transaction counts disagree with preregistration")
    spend = sum(count for keys, count in abort_keys.items() if any(key.startswith("/single_use/") for key in keys))
    summary = {"transactions": len(seen), "committed": 94, "aborted": 24, "exact": exact,
               "w1a_state_changes": 22 - spend, "w1a_spend_races": spend,
               "w1a_abort_keys": [{"keys": keys, "count": count} for keys, count in sorted(abort_keys.items())]}
    emit(stream, "e0_summary", **summary)
    return summary
