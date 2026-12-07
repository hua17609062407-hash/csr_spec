"""Verify captured transaction plans against independent finite-state semantics."""

from base64 import b64decode
from collections import Counter
from copy import deepcopy
from itertools import product
import json
from math import prod
from pathlib import Path
from unittest.mock import patch

from csr_spec_exp.backends.real_etcd_client import RealEtcd, encoded
from csr_spec_v2 import gate
from csr_spec_v2.compiler import compile_contract
from csr_spec_v2.week1_common import ENDPOINT, emit, read, require, write
from csr_spec_v2.week5_witness.run import first_satisfying
from csr_spec_v2_1.witness_bounded import bounded_minimal
from csr_spec_v2_1.witness_experiments import warn_first

from . import independent_spec as oracle

FIXTURES = Path(__file__).with_name("fixtures.json")
MIN, FIRST, WARN, BOUNDED = "Minimal_Witness", "First_Satisfying", "First_Satisfying_WarnFirst", "Bounded_Minimal_cap2"
MODELED = "/csr-spec-stage3/v22-model/"
MUTANTS = (
    ("M1_drop_leaf", "C1_Rollback_ContentID", "/calendar/window", "I1"),
    ("M2_drop_revoked", "C3_Disjunctive_OneOf", "/revoked/g1", "I1"),
    ("M3_drop_spent", "C2_Scoped_SingleUse", "/single_use/g1", "I3"),
    ("M4_drop_export", "C6_Receipt_Export", "/release/provenance", "I2"),
    ("M5_drop_receipt", "C6_Receipt_Export", "/verification_receipts/r1", "I1"),
    ("M6_drop_ledger_guard", "C1_Rollback_ContentID", "/release_ledger/r1", "I3"),
)
INVARIANTS = ("I1", "I2", "I3")


class RecordingTransport(RealEtcd):
    """Run the real serializers and save the HTTP body in memory."""

    def __init__(self, cells):
        self.namespace = MODELED
        self.events, self._sequence = [], 0
        self.cells = {self._key(k): v for k, v in cells.items()}
        self.body = None
        self.rev = max((c["modrev"] for c in cells.values()), default=0) + 1

    def _request(self, path, body=None):
        require(path == "/v3/kv/txn", "Unexpected transport endpoint in the finite runner")
        header = {"revision": str(self.rev)}
        if "compare" in body:
            require(self.body is None, "Unexpected second gate transaction")
            self.body = deepcopy(body)
            return {"header": header, "succeeded": True}
        responses = []
        for operation in body["success"]:
            key = operation["request_range"]["key"]
            value = self.cells.get(key, oracle.ABSENT)
            kvs = [{"key": key, "value": encoded(oracle.canonical(value["value"])),
                    "mod_revision": str(value["modrev"])}] if value["modrev"] else []
            responses.append({"response_range": {"kvs": kvs}})
        return {"header": header, "responses": responses}


def inputs(fixture):
    return fixture["inputs"] | ({"evidence_key": fixture["public_fixture_key_utf8"].encode()}
                                if "public_fixture_key_utf8" in fixture else {})


def alternative(name, flags):
    """Use only the experiment's chosen selector inside the frozen commit gate."""
    def select(tree, evaluate, mandatory):
        if name == BOUNDED:
            selected = bounded_minimal(tree, evaluate, mandatory, max_candidates=2)
            flags.append(selected.fallback_triggered)
            return (None if selected.compared_keys is None else selected.compared_keys - mandatory), {"children": []}
        path = warn_first(tree) if name == WARN else tree
        return first_satisfying(path, evaluate), {"children": []}
    return select


def gate_plan(compiled, fixture, transport, strategy):
    arg = inputs(fixture)
    trial = gate.CommitGate(compiled, evidence_key=arg.get("evidence_key"))
    flags = []
    if strategy == MIN:
        result = trial.execute(lambda: transport, fixture["request"], arg["grant_id"], guarantees=arg["guarantees"])
    else:
        with patch.object(gate, "winning", alternative(strategy, flags)):
            result = trial.execute(lambda: transport, fixture["request"], arg["grant_id"], guarantees=arg["guarantees"])
    # The checker consumes the public verdict and serialized request only.
    outcome = {key: result[key] for key in ("outcome", "reason", "ledger_value")}
    return {"result": outcome, "body": transport.body, "fallback_triggered": flags[0] if flags else False}


def logical_key(compare, namespace=MODELED):
    physical = b64decode(compare["key"], validate=True).decode()
    require(physical.startswith(namespace), "Foreign compare key")
    return physical[len(namespace)-1:]


def split_wire(body, namespace=MODELED):
    puts = {}
    for operation in body["success"]:
        put = operation["request_put"]
        puts[logical_key(put, namespace)] = json.loads(b64decode(put["value"], validate=True))
    require(not body["failure"], "Unexpected failure writes")
    return body["compare"], puts


def physical(cells, namespace=MODELED):
    return {namespace[:-1]+key: v for key, v in cells.items()}


def violations(contract, decision, state, controls, frozen_output):
    failures = []
    if not decision["allows_commit"]:
        failures.append("I1")
    if decision["ledger_value"] != frozen_output:
        failures.append("I2")
    spent = controls["spent"]
    ledger = controls["ledger"]
    if ((spent and state[spent]["modrev"] > 0) or
            (contract["idempotency"]["mode"] == "body_digest" and state[ledger]["modrev"] > 0)):
        failures.append("I3")
    return failures


def reachability(domains):
    """Each key has independent version ranks; its extant incarnation never changes."""
    ranks = []
    for domain in domains:
        require(all(c["create_revision"] <= c["modrev"] for c in domain) and len(domain) >= 2, "Bad finite domain")
        ranks.append([tuple(i for i, target in enumerate(domain)
                            if target == origin or (
                                target["modrev"] > origin["modrev"] and
                                (not origin["modrev"] or target["create_revision"] == origin["create_revision"])))
                      for origin in domain])
    return ranks


def describe(fixture, strategy, s0, s1, plan, failures, decision):
    return {"fixture": fixture["id"], "strategy": strategy, "S0": s0, "S1": s1,
            "wire_compares": plan["wire"], "proposed_ledger": plan["ledger"], "invariants": failures,
            "independent_S1": decision, "changed_keys": [k for k in s0 if s0[k] != s1[k]]}


def run_case(stream, fixture):
    c, q, arg = fixture["contract"], fixture["request"], inputs(fixture)
    controls = oracle.control_keys(c, q, arg["grant_id"])
    compiled = compile_contract(c)
    keys = tuple(fixture["domain"])
    domains = list(fixture["domain"].values())
    ranks = reachability(domains)
    grid = list(product(*(range(len(domain)) for domain in domains)))
    states = {ix: dict(zip(keys, (d[i] for d, i in zip(domains, ix, strict=True)), strict=True)) for ix in grid}
    physical_states = {ix: physical(state) for ix, state in states.items()}
    decisions = {ix: oracle.spec_decision(c, state, q, arg) for ix,state in states.items()}
    all_reachable = sum(prod(len(table[i]) for table,i in zip(ranks, origin, strict=True)) for origin in grid)
    mutants = {mut: {"mutant": mut, "fixture": ident, "mutated_key": key, "required_violation": expected,
                     "scanned_pairs": 0, "matching_pairs": 0, "violations": Counter(), "example": None, "rank": None}
               for mut, ident, key, expected in MUTANTS if ident == fixture["id"]}
    scores = {}
    samples = {}
    for strategy in fixture["strategies"]:
        stats = {"S0": len(grid), "reachable_pairs_all_S0": all_reachable, "plans": 0, "enumerated_pairs": 0,
                 "matching_pairs": 0, "violations": Counter(), "S0_mismatch": 0, "fallback_plans": 0,
                 "initial_statuses": Counter(), "first_violations": {}}
        for origin in grid:
            s0 = states[origin]
            expected = decisions[origin]
            planned = gate_plan(compiled, fixture, RecordingTransport(s0), strategy)
            actual = planned["result"]
            stats["initial_statuses"][actual["outcome"]] += 1
            correct = (expected["status"], expected["ledger_value"]) == (actual["outcome"], actual["ledger_value"])
            emit(stream, {"record": "v1_s0", "fixture": fixture["id"], "strategy": strategy,
                          "S0_id": list(origin), "expected": expected, "actual": actual, "matches": correct})
            if not correct:
                stats["S0_mismatch"] += 1
                emit(stream, {"record": "v1_s0_mismatch", "fixture":fixture["id"],"strategy": strategy,
                              "S0": s0, "expected": expected, "actual": actual})
            if planned["body"] is None:
                continue
            wire, puts = split_wire(planned["body"])
            ledger = puts.get(controls["ledger"])
            expected_keys = {controls["ledger"]}
            if controls["spent"]:
                expected_keys.add(controls["spent"])
            correct_writes = set(puts) == expected_keys and ledger == actual["ledger_value"]
            if controls["spent"] and correct_writes:
                correct_writes = puts[controls["spent"]] == {"request_id": q["request_id"], "grant": arg["grant_id"]}
            if not (correct_writes and expected["allows_commit"] and oracle.eval_wire_cmp(wire, physical_states[origin])):
                emit(stream, {"record": "v1_initial_plan_mismatch", "fixture": fixture["id"], "strategy": strategy,
                              "S0": s0, "wire_compares": wire, "puts": puts})
                if correct:
                    stats["S0_mismatch"] += 1
            plan = {"wire": wire, "ledger": ledger}
            stats["plans"] += 1
            stats["fallback_plans"] += int(planned["fallback_triggered"])
            emit(stream, {"record": "v1_plan", "fixture": fixture["id"], "strategy": strategy, "S0_id": list(origin),
                          "wire_compares": wire, "proposed_puts": puts, "fallback_triggered": planned["fallback_triggered"]})
            modified = {}
            if strategy == MIN:
                for mut, job in mutants.items():
                    removed = [item for item in wire if logical_key(item) == job["mutated_key"]]
                    if removed:
                        modified[mut] = ([item for item in wire if item not in removed], removed[0])

            for target in product(*(table[i] for i,table in zip(origin,ranks,strict=True))):
                allowed = oracle.eval_wire_cmp(wire, physical_states[target])
                s1, new_decision = states[target], decisions[target]
                stats["enumerated_pairs"] += 1
                if allowed:
                    stats["matching_pairs"] += 1
                    bad = violations(c, new_decision, s1, controls, ledger)
                    stats["violations"].update(bad)
                    if bad:
                        example = describe(fixture, strategy, s0, s1, plan, bad, new_decision)
                        for code in bad:
                            stats["first_violations"].setdefault(code, example)
                if strategy == MIN:
                    if allowed and target == origin and "normal" not in samples:
                        samples["normal"] = describe(fixture,strategy,s0,s1,plan,[],new_decision)
                    # Adopt ordinary single-key invalidations; prioritize the real D0 -> D1 -> D0 case.
                    if not allowed:
                        changed = [key for key in keys if s0[key] != s1[key]]
                        if len(changed) == 1:
                            key = changed[0]
                            rank = ((0 if key == "/artifact/app" and s0[key]["modrev"] == 1 and s1[key]["modrev"] == 3
                                     else 1) if fixture["id"].startswith("C1_") else
                                    (0 if not new_decision["allows_commit"] else 1), keys.index(key))
                            if "blocked_rank" not in samples or rank < samples["blocked_rank"]:
                                samples["blocked_rank"] = rank
                                samples["blocked"] = describe(fixture,strategy,s0,s1,plan,[],new_decision)
                for mut, (changed_wire, removed) in modified.items():
                    info = mutants[mut]
                    info["scanned_pairs"] += 1
                    if not oracle.eval_wire_cmp(changed_wire, physical_states[target]):
                        continue
                    info["matching_pairs"] += 1
                    bad = violations(c, new_decision, s1, controls, ledger)
                    info["violations"].update(bad)
                    if info["required_violation"] not in bad:
                        continue
                    rank = (sum(s0[key] != s1[key] for key in keys), len(bad), origin, target)
                    if info["rank"] is None or rank < info["rank"]:
                        info["rank"] = rank
                        info["example"] = describe(fixture, strategy, s0, s1, {"wire": changed_wire,"ledger":ledger},
                                                   bad, new_decision) | {"mutated_key": info["mutated_key"],
                                                                         "dropped_cmp": removed, "mutant": mut}
        stats["violations"] = {i: stats["violations"][i] for i in INVARIANTS}
        scores[strategy] = stats
    for info in mutants.values():
        info.pop("rank")
        info["detected"] = info["example"] is not None
        info["violations"] = {k: info["violations"][k] for k in INVARIANTS}
    return {"fixture": fixture["id"], "reference":fixture["source"], "arms": scores,
            "live_samples": {k: samples[k] for k in ("normal","blocked")}, "mutants": list(mutants.values())}


class LiveCompareTransport(RealEtcd):
    """Real snapshots; capture the proposed puts and leave publishing disabled."""
    body = None
    capture = False

    def _request(self, endpoint, body=None):
        if self.capture and endpoint == "/v3/kv/txn" and "compare" in body:
            require(self.body is None, "Live verifier captured two gate plans")
            self.body = deepcopy(body)
            return {"header": {"revision": str(self.revision)}, "succeeded": True}
        return super()._request(endpoint, body)


def live_snapshot(store):
    prefix = store.namespace.encode()
    result = store._request("/v3/kv/range", {"key": encoded(prefix), "range_end": encoded(prefix[:-1]+b"0")})
    cells = {}
    for item in result.get("kvs", []):
        key = b64decode(item["key"]).decode()
        cells[key[len(store.namespace)-1:]] = {"modrev": int(item["mod_revision"]),
                                               "create_revision": int(item["create_revision"]),
                                               "value": json.loads(b64decode(item["value"]))}
    return cells, int(result["header"]["revision"])


def safe_txn(store, wire):
    _, prior = live_snapshot(store)
    probe = {"request_range": {"key": store._key("/__read_only_cmp_probe")}}
    result = store._request("/v3/kv/txn", {"compare": wire, "success": [probe], "failure": [probe]})
    _, after = live_snapshot(store)
    require(int(result["header"]["revision"]) == prior == after, "Read-only Txn.If advanced the store")
    return result


def live_cross_check(run_id, fixture, label, example):
    store = LiveCompareTransport(ENDPOINT, f"/csr-spec-stage3/csr-v2-2-{run_id}/{fixture['id']}/{label}/")
    require(store.server_version == "3.5.5", "Expected etcd 3.5.5")
    expected_before = example["S0"]
    expected_after = example["S1"]
    controls = oracle.control_keys(fixture["contract"], fixture["request"], fixture["inputs"]["grant_id"])
    grant_key = controls["grant"]
    initial = {k: v["value"] for k,v in expected_before.items() if v["modrev"] and k != grant_key}
    write(store, initial, "initialize_comparison_fixture")
    live, _ = live_snapshot(store)

    def translate(key, value):
        if key == grant_key and isinstance(value,dict) and "policy" in value.get("versions",{}):
            return value | {"versions": value["versions"] | {"policy": live["/policy/ver"]["modrev"]}}
        return value

    if grant_key and expected_before[grant_key]["modrev"]:
        write(store, {grant_key: translate(grant_key, expected_before[grant_key]["value"])}, "initialize_grant_binding")
    s0, _ = live_snapshot(store)
    store.capture = True
    plan = gate_plan(compile_contract(fixture["contract"]), fixture, store, MIN)
    store.capture = False
    wire, puts = split_wire(plan["body"], store.namespace)
    require(oracle.spec_decision(fixture["contract"], s0, fixture["request"], inputs(fixture))["ledger_value"]
            == puts[controls["ledger"]], "Live initial oracle result differs")
    mutate = example.get("mutated_key")
    dropped = [item for item in wire if logical_key(item,store.namespace) == mutate]
    wire = [item for item in wire if item not in dropped]
    require(len(dropped) == bool(mutate) and
            [logical_key(item,store.namespace) for item in wire] ==
            [logical_key(item) for item in example["wire_compares"]], "Real serializer or witness differs from the model")
    writes = {}
    rollback = False
    for key in example["changed_keys"]:
        v = expected_after[key]
        require(v["modrev"], "The finite fixture excludes deletion")
        if (fixture["id"].startswith("C1_") and key == "/artifact/app" and
                expected_before[key]["value"] == v["value"] and v["modrev"] == 3):
            write(store, {key: fixture["domain"][key][1]["value"]}, "rollback_intermediate_D1")
            rollback = True
        writes[key] = translate(key, v["value"])
    if writes:
        write(store, writes, "apply_representative_S1")
    s1, _ = live_snapshot(store)
    predicted = oracle.eval_wire_cmp(wire, physical(s1,store.namespace))
    modeled = oracle.eval_wire_cmp(example["wire_compares"], physical(expected_after))
    response = safe_txn(store, wire)
    observed = bool(response.get("succeeded",False))
    require(predicted == modeled == observed, "Real etcd disagrees with the finite evaluator")
    observed_now, _ = live_snapshot(store)
    require(observed_now == s1, "A comparison-only replay modified fixture keys")
    decision = oracle.spec_decision(fixture["contract"], s1, fixture["request"], inputs(fixture))
    return {"record": "v1_live", "fixture": fixture["id"], "label": label, "etcd_version": store.server_version,
            "S0": s0, "S1": s1, "namespace": store.namespace, "wire_compares": wire, "dropped_real_cmp": dropped,
            "modeled": modeled, "eval_wire_cmp": predicted, "cas": observed, "read_only": True,
            "rollback_executed": rollback, "proposed_ledger": puts[controls["ledger"]], "receipt": response,
            "independent_S1": decision}


def create_checks(stream, run_id):
    store = RealEtcd(ENDPOINT, f"/csr-spec-stage3/csr-v2-2-{run_id}/create-check/")
    require(store.server_version == "3.5.5", "Expected etcd 3.5.5")
    key = "/version_control"
    wire = [{"key": store._key(key), "target": "CREATE", "result": "EQUAL", "create_revision": "0"}]
    for expect in (True,False):
        if not expect:
            write(store,{key: True},"create_existing_key")
        state, _ = live_snapshot(store)
        result = safe_txn(store,wire)
        ok = bool(result.get("succeeded",False))
        require(oracle.eval_wire_cmp(wire,physical(state,store.namespace)) == ok == expect, "CREATE check failed")
        emit(stream,{"record":"v1_live_create","fixture":"CREATE absent guard","expect":expect,"cas":ok,
                     "snapshot":state,"wire_compares":wire,"receipt":result,"read_only":True,"etcd_version":store.server_version})


def run(stream, run_id):
    fixtures = read(FIXTURES)["cases"]
    require(len(fixtures)==6, "Expected six finite contracts")
    results, offline_mutants, lives = [], [], []
    for fixture in fixtures:
        result = run_case(stream, fixture)
        results.append(result)
        offline_mutants.extend(result["mutants"])
        emit(stream, {"record": "v1_case_summary", **result})
        for label, sample in result["live_samples"].items():
            row = live_cross_check(run_id, fixture, label, sample)
            emit(stream,row)
            lives.append(row)
        for mutant in result["mutants"]:
            if mutant["detected"]:
                row = live_cross_check(run_id, fixture, mutant["mutant"], mutant["example"])
                emit(stream,row)
                lives.append(row)
        print(f"V1 {fixture['id']} enumerated", flush=True)
    create_checks(stream,run_id)
    return results, offline_mutants, lives
