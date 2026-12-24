"""Cross-request histories against one persistent frozen gate and real etcd."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from threading import Barrier, Lock

from csr_spec_v2.gate import CommitGate

from . import planning as p
from .common import ROOT, canonical, emit, require
from .e1 import namespace
from .independent_spec_v3 import ABSENT, spec_decision


def fixtures():
    return json.loads((ROOT / "csr_spec_v2_2/fixtures.json").read_bytes())["cases"]


def with_id(request, ident):
    return request | {"request_id": ident, "action": request["action"] | {"request_id": ident}}


def fresh_values(fixture):
    return {key: domain[0]["value"] for key, domain in fixture["domain"].items() if domain[0]["modrev"]}


def seed(store, fixture):
    values = fresh_values(fixture)
    store.seed(values)
    if "/approval/g1" in values and "versions" in values["/approval/g1"]:
        rev, cells = store.snapshot()
        grant = deepcopy(values["/approval/g1"])
        grant["versions"]["policy"] = cells["/policy/ver"]["rev"]
        store.change({"/approval/g1": grant})


class Journal(p.Live):
    """Associate transactions with requests by saving the actual response in the calling thread."""

    def __init__(self, prefix):
        super().__init__(prefix)
        self.releases = {}
        self._mutex = Lock()

    def txn(self, compares, writes, *, purpose, request=None, lose_response=False):
        if purpose != "release":
            return super().txn(compares, writes, purpose=purpose, request=request, lose_response=lose_response)
        capture = p.Capture()
        capture.begin({}, 0)
        capture.txn(compares, writes, purpose=purpose)
        wire, cas, revision = p.submit(capture.body, self)
        with self._mutex:
            self.releases[request] = {"CAS": cas, "revision": revision, "wire": wire, "compares": compares}
            self.record("txn", revision=revision, request=request)
        return None if cas and lose_response else cas


def run(stream, run_id):
    _, C2, _, C4, _, _ = fixtures()
    results = {}

    def schedule(label, fixture):
        store = Journal(namespace(run_id, "e4", label))
        seed(store, fixture)
        declaration = fixture["contract"]
        compiled = p.compiled(canonical(declaration))
        engine = CommitGate(compiled)
        grant = fixture["inputs"]["grant_id"]
        steps = []

        def step(tag, req, lose=False, sync=lambda: None):
            revision, cells = store.snapshot()
            cold = p.Capture()
            cold.begin(cells, revision)
            reference = spec_decision(declaration, p.pack_state(cells), req, fixture["inputs"])
            cold_result = CommitGate(compiled).execute(lambda: cold, req, grant,
                                                      guarantees=fixture["inputs"]["guarantees"])
            actual = engine.execute(lambda: store, req, grant, before_txn=sync, lose_response=lose,
                                    guarantees=fixture["inputs"]["guarantees"], audit_label=tag)
            wire = store.releases.get(tag)
            expected_T = reference
            if wire:
                _, T = store.snapshot(wire["revision"] - int(wire["CAS"]))
                expected_T = spec_decision(declaration, p.pack_state(T), req, fixture["inputs"])
                _, after = store.snapshot(wire["revision"])
                wrote = {key: item["value"] for key, item in after.items() if item != T.get(key)}
            else:
                _, after = store.snapshot()
                # Other requests may progress around a CAS-free rejection. Report only this request's writes.
                wrote = {}
            ledger_key = f"/release_ledger/{req['request_id']}"
            if wire and wire["CAS"]:
                require(expected_T["allows_commit"] and wrote.get(ledger_key) == expected_T["ledger_value"],
                        "Committed history disagrees with independent reference")
            if not wire:
                require(actual["outcome"] == reference["status"], f"Reference history disagrees in {label}/{tag}")
            require(cold_result["outcome"] == reference["status"], f"Cold parity disagrees in {label}/{tag}")
            legacy_status = "committed" if actual["outcome"] == "response_lost" else actual["outcome"]
            if not (wire and not wire["CAS"]):
                require(legacy_status == cold_result["outcome"], f"Warm parity disagrees in {label}/{tag}")
            row = {"history": label, "step": tag, "request": req, "outcome": actual["outcome"], "reason": actual["reason"],
                   "warm_predicates": actual["predicates"], "cold_predicates": cold_result["predicates"],
                   "snapshot_rev": actual["gate_snapshot"]["revision"], "cold": cold_result["outcome"],
                   "same_predicates": {x["clause_id"]: x["accepted"] for x in actual["predicates"]} ==
                                      {x["clause_id"]: x["accepted"] for x in cold_result["predicates"]},
                   "reference_snapshot": reference, "reference_T": expected_T, "owned_writes": wrote,
                   "ledger_at_readback": after.get(ledger_key), "spent_at_readback": after.get("/single_use/g1"),
                   "wire": wire}
            steps.append(row)
            return row

        return store, step, steps

    label = "H1_warm_cache_hit_parity"
    store, step, steps = schedule(label, C4)
    req = C4["request"]
    step("warm", req)
    stable = step("stable", with_id(req, "r2"))
    store.change({"/fixture/a": False})
    store.change({"/fixture/a": True})
    restored = step("restored_new_revision", with_id(req, "r3"))
    require(all(row["same_predicates"] and row["outcome"] == "committed" for row in steps) and
            any(pred["cache"] == "hit" for pred in stable["warm_predicates"]) and
            any(pred["cache"] == "recomputed" and "/fixture/a" in pred["dependencies"]
                for pred in restored["warm_predicates"]), "Warm cache parity or revision invalidation failed")
    results[label] = steps

    label = "H2_policy_key_rotation"
    policy = deepcopy(C2)
    policy["contract"]["consumption"] = {"mode": "multi_use"}
    store, step, steps = schedule(label, policy)
    step("warm", policy["request"])
    store.change({"/policy/ver": {"trust": "T1"}})
    rotated = step("rotated", with_id(policy["request"], "r2"))
    require(steps[0]["outcome"] == "committed" and rotated["outcome"] == "rejected" and rotated["same_predicates"], "Rotated policy reused stale admission")
    results[label] = steps

    label = "H3_lost_response_idempotent_retry"
    store, step, steps = schedule(label, C2)
    req = C2["request"]
    lost = step("response_lost", req, lose=True)
    retry = step("retry", req)
    require(lost["outcome"] == "response_lost" and retry["outcome"] == "already_committed"
            and not retry["owned_writes"] and retry["wire"] is None, "Lost-response retry duplicated a write")
    results[label] = steps

    label = "H4_same_id_payload_scope"
    store, step, steps = schedule(label, C2)
    step("original", req)
    critical = step("changed_target_env", req | {"target_env": "prod", "action": req["action"] | {"target_env": "prod"}})
    trace = step("changed_trace_note", req | {"trace_note": "new observation"})
    require(critical["outcome"] == "conflict" and trace["outcome"] == "already_committed", "Unexpected idempotency scope")
    results[label] = steps

    label = "H5_single_use_cross_request"
    store, step, steps = schedule(label + "_serial", C2)
    step("serial_first", req)
    step("serial_second", with_id(req, "r2"))
    require([row["outcome"] for row in steps] == ["committed", "rejected"], "Serial consumption failed")
    prior = steps
    store, step, steps = schedule(label + "_parallel", C2)
    barrier = Barrier(2, timeout=10)
    with ThreadPoolExecutor(max_workers=2) as pool:
        submitted = [pool.submit(step, f"parallel_{i}", with_id(req, f"r{i}"), False, barrier.wait) for i in (1, 2)]
        for result in submitted:
            result.result()
    require(sum(bool(row["wire"]["CAS"]) for row in steps) == 1, "Single-use CAS allowed more than one commit")
    results[label] = prior + steps

    label = "H6_control_key_delete_recreate_boundary"
    store, step, steps = schedule(label, C2)
    key = "/single_use/g1"

    def probe(mark):
        outcomes = {}
        for target, field in (("MOD", "mod_revision"), ("CREATE", "create_revision")):
            wire = {"compare": [{"key": store._key(key), "target": target, "result": "EQUAL", field: "0"}],
                    "success": [], "failure": []}
            answer = store._request("/v3/kv/txn", wire)
            outcomes[target] = bool(answer.get("succeeded"))
        return {"phase": mark, "compares_equal_to_zero": outcomes}

    evidence = [probe("never_consumed")]
    step("first_use", req)
    evidence.append(probe("present"))
    deletion = store.delete_control(key)
    require(int(deletion.get("deleted", 0)) == 1, "Expected one explicitly deleted experiment key")
    evidence.append(probe("deleted"))
    reused = step("second_use_after_delete", with_id(req, "r2"))
    evidence.append(probe("recreated"))
    require([row["compares_equal_to_zero"]["MOD"] for row in evidence] == [True, False, True, False] and
            all(row["compares_equal_to_zero"]["MOD"] == row["compares_equal_to_zero"]["CREATE"] for row in evidence)
            and reused["outcome"] == "committed", "Observed control key boundary differs")
    emit(stream, "e4_delete_recreate", history=label, probe=evidence, delete_response=deletion,
         historical_reference_under_append_only=False, second_commit_confirmed=True)
    results[label] = steps

    for label, steps in results.items():
        for row in steps:
            emit(stream, "e4_history_step", group=label, **row)
    return {label: [{"step": row["step"], "outcome": row["outcome"], "cold": row["cold"],
                     "writes": len(row["owned_writes"]),
                     "cache_hits": sum(p["cache"] == "hit" for p in row["warm_predicates"])}
                    for row in steps] for label, steps in results.items()}
