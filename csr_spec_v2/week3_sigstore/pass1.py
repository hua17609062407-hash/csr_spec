"""Lock the declaration and first decision trace before joining native labels."""

from collections import Counter, defaultdict
from pathlib import Path
from uuid import uuid4
import json

from csr_spec_exp.archive_paths import verify_archived_inputs
from csr_spec_v2.adapters.sigstore import extract_facts
from csr_spec_v2.audit_adapter_loc import adapter, core_lines, diff_loc, line_count
from csr_spec_v2.compiler import compile_contract, digest
from csr_spec_v2.gate import CommitGate
from csr_spec_v2.week1_common import ROOT, backend, emit, read, require, seed, sha, write
from csr_spec_v2.week2_kargo.pass1 import AllReadControl
from csr_spec_v2.week2_kargo.native_capture import frozen
from csr_spec_v2.week2_kargo.posthoc import verify_pass1
from csr_spec_v2.week2_kargo.score import BUCKETS, trial_bucket, rows
from .native import INPUTS, INTAKE, LOCK, STORE, TRUTH, UPSTREAM_COMMIT, now, save


RAW = ROOT / "reports/csr_spec_v2_w3_sigstore_pass1_raw.jsonl"
REPORT = ROOT / "reports/csr_spec_v2_w3_sigstore_pass1_report.md"
PLAN = STORE / "pass1_mapping.lock.json"
CAPTURE = STORE / "pass1_capture.lock.json"
FINAL = STORE / "csr_spec_v2_w3_sigstore_pass1_freeze.json"
LAYOUT = "/sigstore/layout"
RACES = (
    ("Sigstore_AND_of_OR_SiblingChurn", "/sigstore/a_i0_p0_a0", False, True),
    ("Sigstore_AND_of_OR_Policy2Revoke", "/sigstore/a_i0_p1_a0", False, False),
    ("Sigstore_AND_of_OR_SiblingChurn_FullReadControl", "/sigstore/a_i0_p0_a0", True, False),
)


def checked_inputs():
    if LOCK.is_file():
        seal = read(LOCK)
        require(sha(TRUTH) == seal["truth_sha256"] and sha(INPUTS) == seal["inputs_sha256"],
                "Sigstore observation drift")
        expected = seal["total"]
    else:
        verify_archived_inputs(TRUTH, INPUTS)
        expected = 80
    cases = rows(INPUTS)
    require(len({case["case_id"] for case in cases}) == len(cases) == expected, "Incomplete Sigstore corpus")
    require(all(set(case) == {"case_id", "images", "source"} for case in cases), "Non-input material in sealed fixture")
    return cases


def normalized(entry):
    bundle = extract_facts(entry, {"request_id": entry["case_id"]})
    snapshots = {}
    layout = {"images": []}
    unsupported = set()
    for index, image in enumerate(bundle["state"]["images"]):
        alias = f"i{index}"
        groups = []
        snapshots[f"/sigstore/{alias}"] = {key: image[key] for key in
                                          ("reference_valid", "matching_error", "no_match_mode")}
        for idx, (_, group) in enumerate(sorted(image["groups"].items())):
            stem = f"{alias}_p{idx}"
            authorities = []
            if group["custom_policy"]:
                unsupported.add("custom policy over aggregated verification results")
            if len(group["authority_names"]) != len(group["authorities"]):
                unsupported.add("native authority verification evidence unavailable")
            for a, (_, observed) in enumerate(sorted(group["authorities"].items(), key=lambda kv: int(kv[0]))):
                key = f"a_{stem}_a{a}"
                snapshots[f"/sigstore/{key}"] = observed
                authorities.append(key)
            groups.append({"alias": stem, "mode": group["mode"], "authorities": authorities})
        layout["images"].append({"alias": alias, "groups": groups})
    snapshots[LAYOUT] = layout
    ident = bundle["request"]["request_id"]
    return {"layout": layout, "snapshot": snapshots, "facts": bundle["state"],
            "unsupported": sorted(unsupported), "request": {"request_id": ident,
            "action": {"request_id": ident}, "layout": layout}}


def nested_fixture(case_id):
    def authority(name, ok):
        return {"name": name, "verified": ok, "kind": "static", "reasons": []}

    return normalized({"case_id": case_id, "source": "race", "images": [
        {"reference_valid": True, "matching_error": False, "no_match_mode": "deny",
         "groups": {"policy-1": {"mode": "enforce", "custom_policy": False,
                                "authority_names": ["auth1", "auth2"],
                                "authorities": {"0": authority("auth1", False), "1": authority("auth2", True)}},
                    "policy-2": {"mode": "enforce", "custom_policy": False,
                                 "authority_names": ["auth3"], "authorities": {"0": authority("auth3", True)}}}}]})


def nested_declaration(model):
    layout = model["layout"]
    predicates = {}
    states = {}
    note = "Native verification and matching facts are mirrored in etcd. The atomic gate covers the observed mirror."
    for key in model["snapshot"]:
        states[key.rsplit("/", 1)[1]] = {"etcd_key": key, "observability": "external_mirrored",
                                        "max_sync_lag_note": note}

    def clause(name, state, expr):
        predicates[name] = {"kind": "runtime_predicate", "state_ref": state, "expr": expr}
        return {"ref": name}

    required = [clause("same_policy_layout", "layout", "value == request.layout")]
    for image in layout["images"]:
        alias = image["alias"]
        required.append(clause(alias + "_reference", alias, "value.reference_valid == true and value.matching_error == false"))
        if not image["groups"]:
            required.append(clause(alias + "_no_match", alias, "value.no_match_mode in ['allow', 'warn']"))
        for group in image["groups"]:
            leaves = [clause(a + "_pass", a, "value.verified == true") for a in group["authorities"]]
            if group["mode"] == "warn":
                leaves.append(clause(group["alias"] + "_warning_only", "layout", "true"))
            if not leaves:
                leaves.append(clause(group["alias"] + "_empty", "layout", "false"))
            required.append({"any_of": leaves})
    return {"contract_id": "sigstore_" + digest(layout)[:16], "schema_version": "csr-spec-v2",
            "grant_key_template": None, "state_keys": states, "predicates": predicates,
            "justification": {"all_of": required}, "consumption": {"mode": "unspecified"},
            "idempotency": {"mode": "unspecified"}}


def replay(run_id, project, model, declaration, mutate=None, full_read=False, make_gate=None):
    ident = model["request"]["request_id"]
    store = backend(run_id, f"{project}/{ident}")
    seed(store, model["snapshot"])
    control = AllReadControl(store) if full_read else store
    contract = compile_contract(declaration)
    gate = make_gate(contract, model) if make_gate else CommitGate(contract)
    grant = project.split("/")[0] + "-admission"

    def before_txn():
        if mutate is None:
            return
        key, patch = mutate
        cell = store.read({key}, purpose="controlled_pre_write_observation", request=ident)[key]
        write(store, {key: cell["value"] | patch}, "external:normal_verification_update", {key: cell["rev"]})

    result = gate.execute(lambda: control, model["request"], grant, guarantees=(), before_txn=before_txn)
    journal = store.revision_log()
    at = {store.initial_revision, store.revision, result["gate_snapshot"]["revision"]}
    for event in journal:
        if event["kind"] == "txn":
            at.update((event["revision"], event["before_etcd_revision"]))
    snapshots = {str(rev): store.snapshot(rev)[1] for rev in sorted(at)}
    tx = next((event for event in journal if event["seq"] == result["txn_seq"]), None)
    return {"case_id": ident, "namespace": store.namespace, "grant": grant, "etcd_version": store.server_version,
            "result": result, "full_read_control": full_read, "evidence": {"etcd_revision_log": journal,
            "historical_snapshots": snapshots, "wire_compares": tx["wire_compares"] if tx else None,
            "ledger_entry": snapshots[str(max(at))].get("/release_ledger/" + ident)}}


def audit(row):
    from base64 import b64decode
    if "evidence" not in row:
        require(row["result"]["outcome"] == "UNEXPRESSIBLE" and row["result"]["etcd_operations"] == 0,
                "Unmapped trial carried a verdict")
        return None
    proof = row["result"]
    evidence = row["evidence"]
    snapshots = evidence["historical_snapshots"]
    observed = proof["gate_snapshot"]
    historical = snapshots[str(observed["revision"])]
    require({key: historical.get(key, {"rev": 0, "value": None}) for key in observed["cells"]} == observed["cells"],
            "Expected historical gate read")
    txs = [e for e in evidence["etcd_revision_log"] if e["kind"] == "txn" and e["purpose"] == "release"]
    ledger_key = "/release_ledger/" + row["case_id"]
    ledger = evidence["ledger_entry"]
    if not txs:
        require(proof["outcome"] == "rejected" and proof["txn_seq"] is None and ledger is None, "Rejection receipt mismatch")
        return {"read": sorted(observed["cells"]), "wire": [], "cas": None, "changed": []}
    tx, = txs
    require(tx["seq"] == proof["txn_seq"] and evidence["wire_compares"] == tx["wire_compares"], "Wrong txn receipt")
    wire = {}
    for item in tx["wire_compares"]:
        key = b64decode(item["key"], validate=True).decode()
        require(key.startswith(row["namespace"]) and item["target"] == "MOD" and item["result"] == "EQUAL",
                "Bad wire encoding")
        wire[key[len(row["namespace"]) - 1:]] = int(item["mod_revision"])
    require(len(wire) == len(tx["wire_compares"]) and wire == tx["compares"], "Duplicated or differing wire compares")
    require(all(observed["cells"][key]["rev"] == rev for key, rev in wire.items()), "Wire plan mismatches snapshot")
    if row["full_read_control"]:
        require(set(wire) == set(observed["cells"]), "Full-read missing keys")
    else:
        require(wire == proof["compares"] and set(wire) == set(proof["witness_keys"]) | {ledger_key, "/revoked/" + row["grant"]},
                "Unexpected witness locks")
    before = snapshots[str(tx["before_etcd_revision"])]
    changed = sorted(key for key, rev in wire.items() if before.get(key, {"rev": 0})["rev"] != rev)
    require(tx["receipt"].get("succeeded", False) == tx["succeeded"] == (not changed), "Unexpected real CAS result")
    if tx["succeeded"]:
        require(proof["outcome"] == "committed" and set(tx["writes"]) == {ledger_key} and
                ledger["value"] == tx["writes"][ledger_key] and ledger["rev"] == tx["revision"], "Ledger mismatch")
    else:
        require(proof["outcome"] == "rejected" and not tx["writes"] and ledger is None, "Failed CAS modified ledger")
    return {"read": sorted(observed["cells"]), "wire": sorted(wire), "cas": tx["succeeded"], "changed": changed}


def seal_replay():
    verify_pass1()
    previous = frozen()
    cases = checked_inputs()
    models = [(case, normalized(case)) for case in cases]
    declared = STORE / "declarations"
    declared.mkdir(exist_ok=True)
    sources = [Path(__file__), ROOT / "csr_spec_v2/adapters/sigstore.py", Path(__file__).with_name("native.py")]
    for model in [model for _, model in models] + [nested_fixture(RACES[0][0])]:
        spec = nested_declaration(model)
        compile_contract(spec)
        file = declared / (spec["contract_id"] + ".json")
        if not file.exists():
            save(file, spec)
        require(read(file) == spec, "Sigstore declaration differs")
    paths = sorted(declared.glob("*.json"))
    metrics = adapter(sources[1]) | {"contract_decl_lines": sum(map(line_count, paths)),
                                   "core_engine_diff_loc": diff_loc(core_lines(), previous["core_line_sha256"])}
    require(metrics["adapter_decision_branches"] == metrics["core_engine_diff_loc"] == 0, "Pass 1 mapping violated freezer")
    save(PLAN, {"at_utc": now(), "native_lock_sha256": sha(LOCK), "metrics": metrics, "races": RACES,
                "inputs_and_sources": {str(p.relative_to(ROOT)): sha(p) for p in sources + paths}})
    run_id = uuid4().hex
    with RAW.open("x", encoding="utf-8") as stream:
        emit(stream, {"record": "w3_pass1_design", "run_id": run_id, "mapping_sha256": sha(PLAN)})
        for case, model in models:
            if model["unsupported"]:
                captured = {"case_id": case["case_id"], "result": {"outcome": "UNEXPRESSIBLE",
                            "reason": model["unsupported"], "etcd_operations": 0}}
            else:
                captured = replay(run_id, "sigstore", model, nested_declaration(model))
            emit(stream, captured | {"source": case["source"], "record": "w3_pass1_trial"})
    capture_controls(run_id)


def capture_controls(run_id):
    with RAW.open("a", encoding="utf-8") as stream:
        for ident, key, full_read, expected in RACES:
            model = nested_fixture(ident)
            result = replay(run_id, "sigstore", model, nested_declaration(model),
                            (key, {"verified": False, "reasons": ["trust observation changed"]}), full_read)
            emit(stream, result | {"record": "w3_pass1_race", "mutated_key": key, "expected_cas": expected})
        model = nested_fixture("unspecified")
        calls = []

        def connect():
            calls.append(True)
            raise RuntimeError("Unspecified guarantee accessed backend")

        verdict = CommitGate(compile_contract(nested_declaration(model))).execute(
            connect, model["request"], "sigstore-admission", guarantees={"idempotency", "consumption"})
        require(not calls and verdict["outcome"] == "ABSTAIN_UNSPECIFIED" and verdict["etcd_operations"] == 0,
                "Unspecified guarantee did not abstain")
        emit(stream, {"record": "w3_pass1_guarantees", "result": verdict})
    save(CAPTURE, {"at_utc": now(), "raw_sha256": sha(RAW), "plan_sha256": sha(PLAN)})


def resume_controls():
    prior = rows(RAW)
    require(len(prior) == read(LOCK)["total"] + 1 and
            all(row["record"] == "w3_pass1_trial" for row in prior[1:]) and not CAPTURE.exists(),
            "Resume requires complete normal cases and zero race receipts")
    save(STORE / "pass1_resume.json", {"at_utc": now(), "preserved_raw_prefix_sha256": sha(RAW),
         "preserved_raw_prefix_bytes": RAW.stat().st_size,
         "new_source_sha256": sha(Path(__file__)),
         "change": "Supply required request identifier to controlled etcd state read; all normal decisions are preserved."})
    capture_controls(uuid4().hex)


def score():
    require(read(CAPTURE)["raw_sha256"] == sha(RAW) and read(CAPTURE)["plan_sha256"] == sha(PLAN) and
            read(PLAN)["native_lock_sha256"] == sha(LOCK) and sha(TRUTH) == read(LOCK)["truth_sha256"],
            "Unblind refused because a frozen hash changed")
    native = {r["case_id"]: r for r in rows(TRUTH)}
    tally = defaultdict(lambda: Counter(dict.fromkeys(BUCKETS, 0)))
    limits = []
    races = []
    trials = {}
    for row in rows(RAW):
        if row["record"] == "w3_pass1_trial":
            trials[row["case_id"]] = row
            audit(row)
            verdict = native[row["case_id"]]
            bucket = trial_bucket(verdict, row["result"])
            tally[row["source"]][bucket] += 1
            if bucket not in ("Correct Allow", "Correct Reject"):
                limits.append((row["case_id"], verdict["test"], bucket, str(row["result"]["reason"])))
        elif row["record"] == "w3_pass1_race":
            checked = audit(row)
            races.append((row["case_id"], checked, checked["cas"] is row["expected_cas"] and
                          checked["changed"] == ([] if row["expected_cas"] else [row["mutated_key"]])))
    require(set(trials) == set(native), "Incomplete trial corpus")
    metrics = read(PLAN)["metrics"]
    lines = ["# CSR-Spec v2 Week 3 — Sigstore Policy Controller", "",
             f"Official commit `{UPSTREAM_COMMIT}`. Go `{read(INTAKE)['go']}`. Real etcd v3.5.5.",
             f"Native truth SHA-256 `{sha(TRUTH)}`, locked before the adapter and declaration. "
             f"First decision capture SHA-256 `{sha(RAW)}`, locked before unblinding.", "",
             "| Source | " + " | ".join(BUCKETS) + " |", "|---|" + "---:|" * len(BUCKETS)]
    for pool, counts in tally.items():
        lines.append("| " + pool + " | " + " | ".join(str(counts[k]) for k in BUCKETS) + " |")
    lines += ["", f"Adapter decision branches **{metrics['adapter_decision_branches']}**. Frozen core diff LOC "
              f"**{metrics['core_engine_diff_loc']}**. Generated contract declaration LOC **{metrics['contract_decl_lines']}**.",
              "", "| Race | Txn.If | Changed locked keys | Expected |", "|---|---|---|---|"]
    for ident, detail, passed in races:
        lines.append(f"| {ident} | {detail['cas']} | {', '.join(detail['changed']) or 'None'} | {'PASS' if passed else 'FAIL'} |")
    lines += ["", "Consumption and idempotency returned `ABSTAIN_UNSPECIFIED` with zero etcd operations.",
              "The official webhook admission tests passed using their original test verifier stubs. Four supplementary "
              "native calls test nested combinations independently of those counts. Conforma and Policy Controller "
              "share the Sigstore ecosystem and use independent policy evaluators. etcd locks the observed mirrors.",
              "", "Ancillary package audit failures are retained separately from admission decisions. "
              "See the native lock and complete Go JSON logs for registry, policy and configuration tests.", "",
              "| Case | Native test | Bucket | Gate reason |", "|---|---|---|---|"]
    for ident, test, bucket, reason in limits:
        lines.append(f"| {ident} | {test.replace('|', '/')} | {bucket} | {reason.replace('|', '/')} |")
    with REPORT.open("x", encoding="utf-8") as stream:
        stream.write("\n".join(lines) + "\n")
    save(FINAL, {"report_sha256": sha(REPORT), "raw_sha256": sha(RAW), "capture_sha256": sha(CAPTURE),
                 "mapping_sha256": sha(PLAN), "native_sha256": sha(LOCK),
                 "counts": {key: dict(value) for key, value in tally.items()}, "races_passed": sum(r[2] for r in races)})
    print(dict(tally), "races", [(i, p) for i, _, p in races])


if __name__ == "__main__":
    import sys

    if not CAPTURE.exists():
        (resume_controls if sys.argv[1:] == ["--resume-controls"] else seal_replay)()
    score()
