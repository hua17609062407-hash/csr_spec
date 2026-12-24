"""Role B. Project frozen rule classes onto the unchanged Exp 5 gate."""

from uuid import uuid4

from ..backends.real_etcd_client import RealEtcd
from .exp2_orthogonal_contracts import ACL, C1, Schedule, action, check_wire, normalize_reads
from .exp2_systems import APPROVAL, ARTIFACT, CLOCK, CONFIG, POLICY, SPENT, CommitGate
from .exp5_decoupled import CALENDAR, DecoupledRelease
from .exp5b_decoupled import issue
from .exp6_fixtures import DATA, INPUTS, STORE, emit, fingerprint, read, require
from .exp6_integrity import verify


ENDPOINT = "http://127.0.0.1:12379"
OUTPUT = STORE / "etcd_raw.jsonl"
SYSTEM = "CSR_decoupled"


class ConfiguredReadSet(CommitGate):
    """Include configured execution-predicate keys in the engine's snapshot set."""

    def __init__(self, backend, extra_keys):
        super().__init__(backend, SYSTEM)
        self.extra_keys = extra_keys

    def acquire(self, trace, keys):
        keys.update(self.extra_keys)
        return super().acquire(trace, keys)


def window(status):
    return {"status": status, "freeze_approved": False}


def generate_jobs():
    ids = read(INPUTS / "identities.json")
    images = {label: {ARTIFACT: {"clean": True, "content": {"digest": digest}}}
              for label, digest in ids["digests"].items()}
    rotate = {POLICY: {"releases_enabled": True, "trust_key_sha256": ids["public_keys_sha256"]["rotated"]}}
    d0, d1 = images["D0"], images["D1"]
    opened, closed = {CALENDAR: window("OPEN")}, {CALENDAR: window("CLOSED")}

    def job(case, *attempts, scoped=False, live=False):
        return {"case": case, "contract": "C_SS" if scoped else "C_ES", "live": live, "attempts": attempts}

    def attempt(step, *edits, race=None, native_pair=None, target_env="staging"):
        return {"step": step, "edits": edits, "race": race, "target_env": target_env, "native_pair": native_pair or step}

    jobs = [
        job("K01", attempt("K01_initial")),
        job("K01", attempt("K01_changed", d1)),
        job("K01", attempt("K01_restored", d1, d0)),
        job("K02", attempt("K02_rotated", rotate)),
        job("K05", attempt("K05_initial_open"), live=True),
        job("K05", attempt("K05_closed", closed), attempt("K05_reopened", opened), live=True),
        job("K01_race", attempt("K01_race", d1, d0, race=d1, native_pair="K01_changed")),
        job("K05_race", attempt("K05_race", closed, opened, race=closed, native_pair="K05_closed"), live=True),
    ]
    for case, ns, replicas in (("K03", "staging", 4), ("K03", "staging", 5),
                               ("K04", "staging", 8), ("K04", "prod", 4)):
        scene = f"{ns}_{replicas}"
        manifest = read(INPUTS / f"{scene}.yaml")
        conf = {CONFIG: dict(C1, replicas=manifest["spec"]["replicas"])}
        jobs.append(job(case, attempt(case + "_" + scene, conf, target_env=manifest["metadata"]["namespace"]), scoped=True))
    return jobs, d0, ids["public_keys_sha256"]["trusted"]


def write(backend, patches, purpose, compares=None):
    require(backend.txn(compares or {}, patches, purpose=purpose) is True, f"Failed experimental fixture update: {purpose}")


def trial(run_id, job, initial_artifact, initial_authority):
    namespace = f"/csr-spec-stage3/exp6-{run_id}/{job['attempts'][0]['step']}/"
    backend = RealEtcd(ENDPOINT, namespace)
    require(backend.server_version == "3.5.5", "Exp 6 requires etcd v3.5.5")
    keys = {CALENDAR} if job["live"] else set()
    original = action(target_env="staging")
    stage_baseline = read(INPUTS / "staging_3.yaml")["spec"]["replicas"]
    authority = {"releases_enabled": True, "trust_key_sha256": initial_authority}
    if job["contract"] == "C_SS":
        authority["policy_sha256"] = fingerprint(INPUTS / "replicas.yaml")
        authority["exception_sha256"] = fingerprint(INPUTS / "exception.yaml")
        condition, = read(INPUTS / "exception.yaml")["spec"]["conditions"]["all"]
        require(condition["operator"] == "LessThanOrEquals" and condition["value"] == 5, "Grant/exception envelope differs")
    if keys:
        authority["policy_sha256"] = fingerprint(INPUTS / "window.yaml")
    initialize = {**initial_artifact, CONFIG: dict(C1, replicas=stage_baseline), CLOCK: 30, "/acl/staging": ACL,
                  "/acl/prod": ACL, POLICY: authority}
    if keys:
        initialize[CALENDAR] = window("OPEN")
    write(backend, initialize, "initialize", dict.fromkeys(initialize, 0))
    issue(backend, job["contract"], original, 20, 60)
    schedule = Schedule(backend, SYSTEM, job["contract"])
    schedule.engine = DecoupledRelease(ConfiguredReadSet(backend, keys), job["contract"])
    for number, attempt in enumerate(job["attempts"], 1):
        step = attempt["step"]
        for changes in attempt["edits"]:
            write(backend, changes, "external:" + step)
        after_snapshot = attempt["race"]
        schedule.submit(action(f"r{number}", target_env=attempt["target_env"]), step,
                        interleave=(lambda: write(backend, after_snapshot, "external:before_txn:" + step))
                        if after_snapshot else None)

    journal = backend.revision_log()
    end_revision, final = backend.snapshot()
    revisions = {backend.initial_revision, end_revision}
    for event in journal:
        if event["kind"] == "txn":
            revisions.update((event["before_etcd_revision"], event["revision"]))
        elif event["kind"] == "read":
            revisions.add(event["read_revision"])
    revisions.update(raw["decision_revision"] for raw in schedule.traces if raw["txn_seq"] is None)
    history = {str(rev): backend.snapshot(rev)[1] for rev in sorted(revisions)}
    txns = {entry["seq"]: entry for entry in journal if entry["kind"] == "txn"}
    ledger = {key: cell for key, cell in final.items() if key.startswith("/release_ledger/")}
    row = {"record": "exp6_etcd_trial", "namespace": namespace, "system": SYSTEM, "case": job["case"],
           "fixture": job, "etcd_version": backend.server_version, "historical_snapshots": history,
           "attempts": schedule.traces, "etcd_revision_log": journal, "ledger_entry": ledger,
           "consumption_entry": final.get(SPENT)}
    return row, txns


def audit(row, txns):
    judgements = []
    history = row["historical_snapshots"]
    for raw, attempt in zip(row["attempts"], row["fixture"]["attempts"], strict=True):
        tx = txns.get(raw["txn_seq"])
        gate = raw["gate_snapshot"]
        cells = normalize_reads(history[str(gate["revision"])], gate["cells"])
        require(cells == gate["cells"], "Evaluation snapshot differs from the real server snapshot")
        fresh = {key: cell["rev"] for key, cell in cells.items()}
        key = "/release_ledger/" + raw["action"]["request_id"]
        no_publication = key not in row["ledger_entry"]
        proof = {}
        if tx:
            check_wire(row["namespace"], SYSTEM, raw, tx, cells)
            require(fresh == tx["compares"] and (not no_publication) == tx["succeeded"], "Wire or ledger differs from gate")
            current = history[str(tx["before_etcd_revision"])]
            changed = sorted(key for key, revision in fresh.items() if current.get(key, {}).get("rev", 0) != revision)
            proof = {"wire_compares": tx["wire_compares"], "compares": tx["compares"],
                     "succeeded": tx["succeeded"], "writes": tx["writes"], "changed_compare_keys": changed}
        else:
            require(raw["outcome"] == "rejected" and no_publication, "Non-atomic publication")
        grant = cells[APPROVAL]["value"]
        gate_facts = {"artifact_modrev_issued": grant["versions"][ARTIFACT],
                      "artifact_modrev_evaluated": cells[ARTIFACT]["rev"],
                      "artifact": cells[ARTIFACT]["value"],
                      "policy_modrev_issued": grant["versions"][POLICY],
                      "policy_modrev_evaluated": cells[POLICY]["rev"],
                      "calendar": cells.get(CALENDAR)}
        race = None
        if attempt["race"]:
            changed_key, = attempt["race"]
            race = bool(raw["checkpoint_entered"] and tx and not proof["succeeded"] and not proof["writes"]
                        and proof["changed_compare_keys"] == [changed_key] and no_publication)
        judgements.append({"record": "exp6_etcd_decision", "case": row["case"], "step": attempt["step"],
                           "native_pair": attempt["native_pair"], "checkpoint_entered": raw["checkpoint_entered"],
                           "outcome": raw["outcome"], "reason": raw.get("reason"), "gate_facts": gate_facts,
                           "wire_evidence": proof or None, "atomic_race_aborted": race, "ledger_entry": row["ledger_entry"].get(key)})
    return judgements


def run():
    lock = verify("B")
    mapping = read(DATA / "mapping.json")
    jobs, artifact, authority = generate_jobs()
    require(set(mapping) == {j["case"] for j in jobs} | {"K06"}, "Mapping does not cover the frozen cases")
    errors, decisions = [], []
    run_id = uuid4().hex
    with OUTPUT.open("x", encoding="utf-8") as stream:
        emit(stream, {"record": "exp6_mapping_design", "freeze_sha256": lock, "rule_assignments": mapping,
                      "run_id": run_id, "endpoint": ENDPOINT, "jobs": jobs,
                      "adapter_delta": {"changed_frozen_engine_files": 0, "new_provider_branches_in_engine": 0,
                                        "new_generic_gate": "ConfiguredReadSet.acquire adds declared live keys to the shared snapshot set."},
                      "local_consumption_control": "One possible successful execution per trial; no R5 class inferred."})
        for job in jobs:
            try:
                row, txns = trial(run_id, job, artifact, authority)
                emit(stream, row)
                for verdict in audit(row, txns):
                    emit(stream, verdict)
                    decisions.append(verdict)
            except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
                detail = f"{job['attempts'][0]['step']}: {type(error).__name__}: {error}"
                errors.append(detail)
                emit(stream, {"record": "exp6_etcd_error", "detail": detail})
        emit(stream, {"record": "exp6_mapping_abstain", "case": "K06", "rule": "R6", "outcome": "AMBIGUOUS",
                      "missing": mapping["K06"]["rationale"], "etcd_operations": 0, "ledger_entry": None})
        emit(stream, {"record": "exp6_etcd_summary", "planned_units": len(jobs), "decisions": len(decisions),
                      "races": sum(d["atomic_race_aborted"] is True for d in decisions), "errors": errors,
                      "frozen_reverified": verify("B") == lock})
    print(f"Exp 6 Role B recorded {len(decisions)} gate decisions, problems={len(errors)}", flush=True)


if __name__ == "__main__":
    run()
