"""Symmetric compiler and validator ablation, with separate native mapping truth."""

from base64 import b64decode, b64encode
from collections import Counter
from copy import deepcopy
from itertools import count
from pathlib import Path
from statistics import median
from time import perf_counter_ns
import json

from csr_spec_v2.week2_kargo.pass1 import checked_inputs
from csr_spec_v2.week3_sigstore.pass1 import normalized
from csr_spec_v2.gate import CommitGate

from . import cases, e1, e4, finite, native, planning as p
from .common import canonical, emit, require
from .independent_spec_v3 import eval_wire_cmp, invariants, unpack_wire

ARMS = {"A": (False, False), "B": (True, False), "C": (False, True), "D": (True, True)}
C2 = e4.fixtures()[1]
MANUAL_REFERENCE = Path(__file__).with_name("e2_reference.json")
L2 = ("drop_winning_leaf", "drop_export_dep", "drop_revoked", "drop_spent", "drop_ledger_guard",
      "wrong_key_alias", "stale_modrev")
L3 = ("wrong_export_value_written", "wrong_ledger_target_key", "missing_spent_write",
      "extra_unauthorized_write", "idempotent_replay_as_fresh")
L4 = ("compare_clause_reordering", "equivalent_json_encoding", "alternative_sufficient_witness",
      "redundant_conservative_compare")


def controls_manual(snapshot, rev, request):
    """Independent handcrafted gate for the consumed-grant fixture."""
    grant = "g1"
    ledger = f"/release_ledger/{request['request_id']}"
    required = {ledger, "/revoked/g1", "/single_use/g1", "/approval/g1", "/clock", "/policy/ver", "/config/demo"}
    body_digest = p.oracle.digest({field: request[field] for field in
                                  ("release_id", "principal", "target_env", "artifact_id", "config_id", "window")})
    if ledger in snapshot:
        present = snapshot[ledger]["value"]
        return ("already_committed" if present.get("req_digest") == body_digest else "conflict"), None
    if any(key in snapshot for key in ("/revoked/g1", "/single_use/g1")):
        return "rejected", None
    approval = snapshot["/approval/g1"]["value"]
    config = snapshot["/config/demo"]["value"]
    if not (approval["id"] == grant and approval["versions"]["policy"] == snapshot["/policy/ver"]["rev"] and
            approval["valid_from"] <= snapshot["/clock"]["value"] < approval["expires_at"]):
        return "rejected", None
    if config["replicas"] <= snapshot["/admission/base_limit"]["value"]["max_replicas"]:
        required.add("/admission/base_limit")
    elif (snapshot["/admission/exception"]["value"]["enabled"] is True and
          config["replicas"] <= approval["limits"]["max_replicas"] and
          config["namespace"] in approval["limits"]["allowed_namespaces"]):
        required.add("/admission/exception")
    else:
        return "rejected", None
    capture = p.Capture()
    capture.begin(snapshot, rev)
    capture.txn({key: snapshot.get(key, {}).get("rev", 0) for key in required},
                {ledger: {"action": request["action"], "grant": grant, "req_digest": body_digest},
                 "/single_use/g1": {"request_id": request["request_id"], "grant": grant}}, purpose="release")
    return "committed", capture.body


def legacy_control_plan(snapshot, rev, request):
    capture = p.Capture()
    capture.begin(snapshot, rev)
    gate = CommitGate(p.compiled(canonical(C2["contract"])))
    result = gate.execute(lambda: capture, request, "g1", guarantees=C2["inputs"]["guarantees"])
    return result["outcome"], capture.body


def validator(judge, contract, status, wire, S, T):
    failures = set()
    first = judge(S)
    if status != first["status"]:
        failures.add("S0_status")
    if wire is not None:
        clauses, writes, valid = unpack_wire(wire, p.MODELED)
        if first["allows_commit"] and not eval_wire_cmp(clauses, p.pack_state(S)):
            failures.add("S0_version_alignment")
        for state in (S, T):
            physical = p.pack_state(state)
            failures.update(invariants(contract, judge(state), physical, eval_wire_cmp(clauses, physical),
                                       writes["success"], writes["failure"], valid))
    elif first["allows_commit"]:
        failures.add("S0_missing_plan")
    if first["status"] == "already_committed" and status == "committed":
        failures.add("history_duplicate_notification")
    return sorted(failures)


def mapping(stream, sig_native):
    raw = {entry["case_id"]: entry for entry in checked_inputs()}
    scope = deepcopy(raw["K006"])
    scope["case_id"] = "V3K_scope_cross_namespace_native"
    scope["source"] = "supplement"
    scope["freight"]["metadata"]["namespace"] = "different-project"
    raw[scope["case_id"]] = scope
    checked = native.go_probe("Kargo", [raw[ident] | {"id": ident} for ident in ("K010", "K008", scope["case_id"])])
    scenarios = []
    for root, ident in (("historical_longestSoak_path", "K010"), ("missing_default_true", "K008"),
                        ("time_window_unit", "K010"), ("scope_key", scope["case_id"])):
        case = cases.kargo_case(raw[ident], checked[ident])
        state = case.values
        if root == "historical_longestSoak_path":
            state["/kargo/upstream/u0"]["longest_completed_ns"] = 0
        elif root == "missing_default_true":
            state["/kargo/upstream/u0"]["longest_completed_ns"] = 3600_000_000_000
        elif root == "time_window_unit":
            state["/kargo/upstream/u0"]["longest_completed_ns"] //= 1000
        else:
            state[cases.FREIGHT]["namespace"] = state[cases.STAGE]["namespace"]
        scenarios.append((root, case, checked[ident]["allowed"]))
    for root, truth_id, groups in (
        ("warn_enforce_mode_reversal", "L1_mode_native", [native.g("guard", "warn", native.a("required", False))]),
        ("policy_layout_group_loss", "L1_layout_native", [native.g("good", "enforce", native.a("pass", True))]),
    ):
        entry = cases.supplemental_entry({"id": truth_id, "noMatch": "deny", "groups": groups})
        scenarios.append((root, cases.sig_case(entry, sig_native[truth_id]), sig_native[truth_id]["allowed"]))
    rows = []
    for root, case, upstream in scenarios:
        cells = e1.initial(case.values)
        judge = lambda snapshot: p.expected(case, p.O0, cells, snapshot, 1)
        arm_results = {}
        for arm, (compiler, verify) in ARMS.items():
            result, wire, _ = p.Engine(case, p.O0, p.CSR if compiler else p.HAND).plan(cells, 1)
            flags = validator(judge, case.contract, result["outcome"], wire, cells, cells)
            arm_results[arm] = {"detected": bool(flags) if verify else False, "flags": flags if verify else [],
                                "mapped_allows": result["outcome"] == "committed"}
        require(len({state["mapped_allows"] for state in arm_results.values()}) == 1,
                "L1 translator arms do not share the same faulty mapping")
        row = {"layer": "L1", "root": root, "family": case.platform, "origin": case.origin,
               "arms": arm_results, "native_allows": upstream,
               "native_detected": upstream != arm_results["D"]["mapped_allows"],
               "compiler_prevented_in_normal_generation": False}
        emit(stream, "e2_root", **row, declaration=case.description())
        rows.append(row)
    return rows


def edit_wire(wire, root, available):
    body = deepcopy(wire)
    compare, writes = body["compare"], body["success"]

    def key(path):
        return b64encode((p.MODELED[:-1] + path).encode()).decode()

    def retain(path):
        compare[:] = [clause for clause in compare if clause["key"] != key(path)]

    path = {
        "drop_winning_leaf": "/kargo/upstream/u1", "drop_export_dep": cases.PROVENANCE,
        "drop_revoked": "/revoked/admission", "drop_spent": "/single_use/g1",
        "drop_ledger_guard": "/release_ledger/r1",
    }.get(root)
    if path:
        require(any(clause["key"] == key(path) for clause in compare), f"Missing operator target {path}")
        retain(path)
    elif root == "wrong_key_alias":
        clause = next(clause for clause in compare if clause["key"] == key("/kargo/upstream/u1"))
        clause["key"] = key("/unrelated")
    elif root == "stale_modrev":
        clause = next(clause for clause in compare if clause["key"] == key("/kargo/upstream/u1"))
        clause["mod_revision"] = str(int(clause["mod_revision"]) - 1)
    elif root == "wrong_export_value_written":
        for op in writes:
            put = op["request_put"]
            if put["key"] == key("/release_ledger/r1"):
                value = json.loads(b64decode(put["value"]))
                put["value"] = p.oracle.canonical_key_bytes(value | {"provenance_ref": "wrong-source"})
    elif root == "wrong_ledger_target_key":
        next(op["request_put"] for op in writes if op["request_put"]["key"] == key("/release_ledger/r1"))["key"] = key("/release_ledger/wrong")
    elif root == "missing_spent_write":
        writes[:] = [op for op in writes if op["request_put"]["key"] != key("/single_use/g1")]
    elif root == "extra_unauthorized_write":
        writes.append({"request_put": {"key": key("/undeclared"), "value": p.oracle.canonical_key_bytes({"extra": True})}})
    elif root == "compare_clause_reordering":
        compare.reverse()
    elif root == "equivalent_json_encoding":
        for operation in writes:
            put = operation["request_put"]
            put["value"] = b64encode(json.dumps(json.loads(b64decode(put["value"])), indent=2).encode()).decode()
    elif root == "alternative_sufficient_witness":
        left = key("/kargo/upstream/u0")
        right = key("/kargo/upstream/u1")
        clause = next(clause for clause in compare if clause["key"] in (left, right))
        clause["key"] = right if clause["key"] == left else left
    elif root == "redundant_conservative_compare":
        compare.append({"key": key("/unrelated"), "target": "MOD", "result": "EQUAL",
                        "mod_revision": str(available["/unrelated"]["rev"])})
    else:
        raise ValueError(root)
    return body


def run(stream, run_id, platform_cases, sig_native):
    logs = mapping(stream, sig_native)
    manual = json.loads(MANUAL_REFERENCE.read_bytes())
    timings = []
    suffix = count(1)
    baseline = next(case for case in platform_cases if case.id == "K014")
    alternate = deepcopy(baseline)
    alternate.values["/kargo/upstream/u0"]["verified_stages"] = ["upstream-a"]
    for layer, roots in (("L2", L2), ("L3", L3), ("L4", L4)):
        for root in roots:
            control = root in ("drop_spent", "missing_spent_write", "idempotent_replay_as_fresh")
            mode = p.O0 if root in ("drop_winning_leaf", "wrong_key_alias", "stale_modrev", "alternative_sufficient_witness") else p.O2
            case = alternate if root == "alternative_sufficient_witness" else baseline
            arm_results = {}
            for arm, (compiler, verify) in ARMS.items():
                paths = ["normal"] if layer != "L2" or not compiler else ["normal", "compiler_backend_fault"]
                for path in paths:
                    store = p.Live(e1.namespace(run_id, "e2", next(suffix)))
                    if control:
                        e4.seed(store, C2)
                        req = C2["request"]
                        contract = C2["contract"] if compiler else manual["C2"]["contract"]
                        judge = lambda state: finite.legacy_expected(contract, p.pack_state(state), req, C2["inputs"])
                        generate = legacy_control_plan if compiler else controls_manual
                    else:
                        store.seed(case.values | {"/unrelated": {"stable": True}})
                        req = e4.with_id(case.request, "r1")
                        contract = case.contract if compiler else manual["K014"]["contract"]
                        outputs = case.exports if compiler else manual["K014"]["exports"]
                        engine = p.Engine(case, mode, p.CSR if compiler else p.HAND)
                        judge = lambda state: p.oracle.reference(contract, outputs, mode, p.pack_state(state),
                                                                  req, p.input_args(case))
                        def generate(snapshot, rev, request):
                            result, body, _ = engine.plan(snapshot, rev, request)
                            return result["outcome"], body

                    S_rev, S = store.snapshot()
                    mutations = {}
                    if root == "idempotent_replay_as_fresh":
                        _, first = generate(S, S_rev, req)
                        _, committed, _ = p.submit(first, store)
                        require(committed, "Replay warmup CAS failed")
                        S_rev, S = store.snapshot()
                    if root in ("drop_winning_leaf", "wrong_key_alias"):
                        target = "/kargo/upstream/u1"
                        mutations[target] = case.values[target] | {"verified_stages": []}
                    elif root == "drop_export_dep":
                        mutations[cases.PROVENANCE] = {"ref": "ticket-B"}
                    elif root == "drop_revoked":
                        mutations["/revoked/admission"] = {"revoked": True}
                    elif root == "drop_spent":
                        mutations["/single_use/g1"] = {"request_id": "other", "grant": "g1"}
                    elif root == "drop_ledger_guard":
                        mutations["/release_ledger/r1"] = {"prior": True}
                    elif root == "redundant_conservative_compare":
                        mutations["/unrelated"] = {"stable": False}
                    status, wire = generate(S, S_rev, req)
                    apply = layer != "L2" or not compiler or path == "compiler_backend_fault"
                    if apply and root == "idempotent_replay_as_fresh":
                        status = "committed"
                    elif apply:
                        require(wire is not None, f"No applicable plan for {root}")
                        wire = edit_wire(wire, root, S)
                    store.change(mutations)
                    T_rev, T = store.snapshot()
                    if verify:
                        start = perf_counter_ns()
                        flags = validator(judge, contract, status, wire, S, T)
                        timings.append({"arm": arm, "contract": contract["contract_id"], "ms": (perf_counter_ns() - start) / 1e6})
                    else:
                        flags = []
                    observed = {}
                    actual = None
                    wire_live = None
                    if wire is not None and not flags:
                        wire_live, actual, rev = p.submit(wire, store)
                        _, final = store.snapshot(rev)
                        observed = {key: cell["value"] for key, cell in final.items() if cell != T.get(key)}
                    result = {"detected": bool(flags), "flags": flags, "CAS": actual, "fault_applied": apply,
                              "spurious_abort": bool(actual is False and judge(T)["allows_commit"] and
                                                     judge(S)["ledger_value"] == judge(T)["ledger_value"]),
                              "notification_emitted": not flags and status == "committed" and (actual is True or wire is None)}
                    arm_results[arm if path == "normal" else arm + "_backend"] = result
                    emit(stream, "e2_episode", layer=layer, root=root, arm=arm, path=path,
                         origin=case.origin if not control else "native_supplement",
                         constructed_fixture=bool(control or root == "alternative_sufficient_witness"),
                         S=S, T=T, t_revision=T_rev, wire=wire, wire_live=wire_live, planned_status=status,
                         expected_T=judge(T), observed_writes=observed, **result)

            row = {"layer": layer, "root": root, "family": "Scoped_SingleUse" if control else "Kargo_OneOf",
                   "arms": arm_results, "native_detected": False, "compiler_prevented_in_normal_generation": layer == "L2"}
            emit(stream, "e2_root", **row)
            logs.append(row)

    stats = {"roots": logs, "timings": timings, "manual_reference_LOC": len(MANUAL_REFERENCE.read_text().splitlines()),
             "manual_sync_points": sorted(["K014 authorization", "K014 ledger export", "C2 authorization",
                                            "C2 single-use consumption", "C2 request digest"])}
    emit(stream, "e2_summary", **stats)
    return stats
