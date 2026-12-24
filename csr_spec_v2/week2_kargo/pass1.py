"""Capture first-pass gate decisions before exposing the sealed truth labels."""

from collections import Counter
from copy import deepcopy
from pathlib import Path
from time import perf_counter
from uuid import uuid4
import json

from csr_spec_exp.archive_paths import verify_archived_inputs
from csr_spec_v2.audit_adapter_loc import adapter, core_lines, diff_loc, line_count
from csr_spec_v2.compiler import compile_contract, read_definition
from csr_spec_v2.gate import CommitGate
from csr_spec_v2.week1_common import ROOT, backend, emit, read, require, seed, sha, write

from .mapping import declaration, limits, normalized, race_model, upstream_key
from .native_capture import CASES, STORE, TRUTH, TRUTH_LOCK, frozen, now, save


RAW = ROOT / "reports/csr_spec_v2_w2_kargo_pass1_raw.jsonl"
CAPTURE_LOCK = STORE / "pass1_capture.lock.json"
PLAN = STORE / "pass1_mapping.lock.json"
CONTRACTS = ROOT / "csr_spec_v2/contracts"
SOURCE = Path(__file__).parent
ADAPTER = ROOT / "csr_spec_v2/adapters/kargo.py"
RACES = (
    ("Kargo_OneOf_SiblingChurn", 0, False),
    ("Kargo_OneOf_WinnerRace", 1, False),
    ("Kargo_OneOf_SiblingChurn_FullReadControl", 0, True),
)


def audit_kargo(previous, paths):
    result = adapter(ADAPTER)
    return result | {"contract_decl_lines": sum(map(line_count, paths)),
                     "core_engine_diff_loc": diff_loc(core_lines(), previous)}


def checked_inputs():
    if TRUTH_LOCK.is_file():
        pin = read(TRUTH_LOCK)
        require(pin["native_truth_sha256"] == sha(TRUTH) and pin["case_inputs_sha256"] == sha(CASES),
                "Native archive drifted")
        expected = sum(pin["counts"].values())
    else:
        verify_archived_inputs(TRUTH, CASES)
        expected = 26
    entries = [json.loads(line) for line in CASES.read_bytes().splitlines()]
    require(len({entry["case_id"] for entry in entries}) == len(entries) == expected, "Invalid label-free case IDs")
    require(all(set(item) == {"case_id", "source", "stage", "freight", "clock"} for item in entries),
            "Role B input must not contain truth labels or test names")
    return entries


def install(scan):
    paths = {}
    for model in scan:
        declared = declaration(model)
        name = declared["contract_id"]
        if name not in paths:
            path = CONTRACTS / (name + ".json")
            save(path, declared)
            compile_contract(read_definition(path))
            paths[name] = path
        else:
            require(read(paths[name]) == declared, "A policy fingerprint collided")
    return paths


class AllReadControl:
    """Conservative control which appends every snapshot compare."""

    def __init__(self, underlying):
        self.underlying = underlying
        self.events = underlying.events
        self.namespace = underlying.namespace
        self.snapshot_revisions = {}

    def read(self, keys, **metadata):
        cells = self.underlying.read(keys, **metadata)
        self.snapshot_revisions = {key: cell["rev"] for key, cell in cells.items()}
        return cells

    def txn(self, compares, writes, **metadata):
        require(all(self.snapshot_revisions.get(key) == rev for key, rev in compares.items()), "Wrong base control snapshot")
        return self.underlying.txn(self.snapshot_revisions, writes, **metadata)


def run_case(run_id, model, paths, mutation=None, full_read=False):
    ident = model["request"]["request_id"]
    server = backend(run_id, f"kargo/{ident}")
    seed(server, model["snapshot"])
    control = AllReadControl(server) if full_read else server
    trial = CommitGate(compile_contract(read_definition(paths[declaration(model)["contract_id"]])))

    def after_evaluation():
        if mutation is not None:
            key = upstream_key(mutation)
            before = server.read({key}, purpose="controlled_upstream_update_snapshot", request=ident)
            original = before[key]
            value = original["value"]
            desired = {**value, "verified_stages": [], "verified_at": "2026-12-01T01:00:00Z"}
            write(server, {key: desired}, "external:normal_verification_state_update", {key: original["rev"]})

    result = trial.execute(lambda: control, model["request"], "kargo-admission", guarantees=(), before_txn=after_evaluation)
    journal = server.revision_log()
    at = {server.initial_revision, server.revision, result["gate_snapshot"]["revision"]}
    for entry in journal:
        if entry["kind"] == "txn":
            at.update((entry["revision"], entry["before_etcd_revision"]))
    snapshots = {str(rev): server.snapshot(rev)[1] for rev in sorted(at)}
    final = snapshots[str(max(at))]
    published = final.get("/release_ledger/" + ident)
    tx = next((entry for entry in journal if entry["seq"] == result["txn_seq"]), None)
    return {"namespace": server.namespace, "etcd_version": server.server_version,
            "facts": model["facts"], "result": result, "evidence": {"etcd_revision_log": journal,
            "historical_snapshots": snapshots, "wire_compares": tx["wire_compares"] if tx else None,
            "ledger_entry": published}, "full_read_control": full_read}


def guarantee_probe(path, representative):
    calls = []

    def forbidden():
        calls.append("connect")
        raise ValueError("An unspecified guarantee touched the backend")

    result = CommitGate(compile_contract(read_definition(path))).execute(
        forbidden, representative["request"], "kargo-admission", guarantees={"consumption", "idempotency"},
    )
    require(not calls and result["outcome"] == "ABSTAIN_UNSPECIFIED" and result["etcd_operations"] == 0,
            "Unspecified guarantees must abstain without I/O")
    return {"record": "w2_guarantee_abstention", **result}


def run():
    require(not RAW.exists() and not PLAN.exists() and not CAPTURE_LOCK.exists(), "Pass 1 has existing artifacts")
    previous = frozen()
    inputs = checked_inputs()
    ordinary = [(entry, normalized(entry)) for entry in inputs]
    races = [(race_model(name), mutation, full_read) for name, mutation, full_read in RACES]
    paths = install([model for _, model in ordinary] + [model for model, _, _ in races])
    scores = audit_kargo(previous["core_line_sha256"], paths.values())
    require(scores["adapter_decision_branches"] == scores["core_engine_diff_loc"] == 0, "Pass 1 invalid")
    artifacts = [ADAPTER, *paths.values(), *SOURCE.glob("*.py")]
    save(PLAN, {"frozen_at_utc": now(), "native_truth_lock_sha256": sha(TRUTH_LOCK),
                "source_sha256": {str(path.relative_to(ROOT)): sha(path) for path in sorted(artifacts)},
                "metrics": scores, "timings": {"mapping_start": read(STORE / "mapping_started.json")["started_at_utc"]},
                "planned_counts": dict(Counter(entry["source"] for entry, _ in ordinary)),
                "race_controls": RACES, "evaluator_uses_labels": False,
                "stateful_guarantees": "unspecified; ordinary and race runs request observation-only admission",
                "lowering": "Stage syntax generates declarative branches; request-status values are evaluated only by the v2 engine."})
    run_id = uuid4().hex
    start = perf_counter()
    with RAW.open("x", encoding="utf-8") as stream:
        emit(stream, {"record": "w2_pass1_design", "run_id": run_id, "mapping_lock_sha256": sha(PLAN), "at_utc": now()})
        for entry, model in ordinary:
            unsupported = limits(model, entry["source"] == "upstream_listing")
            base = {"record": "w2_pass1_trial", "case_id": entry["case_id"], "source": entry["source"],
                    "contract_id": declaration(model)["contract_id"]}
            if unsupported:
                emit(stream, base | {"result": {"outcome": "UNEXPRESSIBLE", "reason": unsupported, "etcd_operations": 0}})
                continue
            try:
                emit(stream, base | run_case(run_id, model, paths))
            except (OSError, RuntimeError, ValueError, KeyError, TypeError) as error:
                emit(stream, base | {"result": {"outcome": "EXECUTION_ERROR", "reason": f"{type(error).__name__}: {error}"}})
        for model, mutation, full_read in races:
            base = {"record": "w2_pass1_race", "case_id": model["request"]["request_id"], "mutated_key": upstream_key(mutation)}
            try:
                emit(stream, base | run_case(run_id, model, paths, mutation, full_read))
            except (OSError, RuntimeError, ValueError, KeyError, TypeError) as error:
                emit(stream, base | {"result": {"outcome": "EXECUTION_ERROR", "reason": f"{type(error).__name__}: {error}"}})
        model, _, _ = races[0]
        emit(stream, guarantee_probe(paths[declaration(model)["contract_id"]], model))
    payload = {"locked_at_utc": now(), "prefix_bytes": RAW.stat().st_size, "prefix_sha256": sha(RAW),
               "elapsed_s": perf_counter() - start, "mapping_lock_sha256": sha(PLAN)}
    save(CAPTURE_LOCK, payload)
    print("Pass 1 capture sealed", payload["prefix_sha256"], flush=True)


if __name__ == "__main__":
    run()
