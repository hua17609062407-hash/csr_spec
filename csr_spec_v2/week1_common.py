"""Evidence helpers for the local Week 1 runners."""

from collections import Counter
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path

from csr_spec_exp.archive_paths import DATA_DIR, recorded_path

from csr_spec_exp.backends.real_etcd_client import RealEtcd
from csr_spec_exp.experiments.exp2_orthogonal_contracts import check_wire, normalize_reads
from csr_spec_exp.experiments.exp6_integrity import verify

from .compiler import compile_contract, digest, read_definition
from .gate import CommitGate


ROOT = Path(__file__).resolve().parents[1]
STORE = DATA_DIR / "csr_spec_v2_week1"
REPORTS = ROOT / "reports"
ENDPOINT = "http://127.0.0.1:12379"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read(file):
    return json.loads(file.read_bytes())


def emit(stream, row):
    print(json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False),
          file=stream, flush=True)


def sha(file):
    checksum = sha256()
    with file.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(block)
    return checksum.hexdigest()


def verify_prior():
    require(verify("comparison") == "8a951849d0345c60053b25e3c6180431dcaf0950f1d4bf9c0b657c9d224fea2c",
            "Exp 6 freeze changed")
    prior = read(STORE / "historical_sha256.json")
    require(prior["reports/exp6_kyverno_raw.jsonl"] == "033a680721c95f3bfdbee0d4c220f86458d769d13bbef45cc877141a29d13e09",
            "Invalid archived Exp 6 anchor")
    for name, fingerprint in prior.items():
        require(sha(recorded_path(name)) == fingerprint, f"Historical artifact changed: {name}")
    return len(prior)


@lru_cache
def contract(name):
    return compile_contract(read_definition(Path(__file__).with_name("contracts") / f"{name}.yaml"))


def backend(run_id, unit):
    store = RealEtcd(ENDPOINT, f"/csr-spec-stage3/csr-v2-week1-{run_id}/{unit}/")
    require(store.server_version == "3.5.5", "Week 1 requires real etcd v3.5.5")
    return store


def write(store, writes, purpose, compares=None):
    require(store.txn(compares or {}, writes, purpose=purpose), f"Fixture write failed: {purpose}")


def seed(store, values):
    write(store, values, "initialize", dict.fromkeys(values, 0))


def issue(store, spec, action, label, *, start=20, end=60, basis=None, evidence=None, limits=None):
    covered = {alias: key.render({"request": action, "grant": {"id": "grant-1"}}) for alias, key in spec.states.items()}
    cells = store.read(covered.values(), purpose="issue_witness", request="grant")
    versions = {key: cell["rev"] for key, cell in cells.items()}
    aliases = {alias: versions[key] for alias, key in covered.items()}
    value = {"id": "grant-1", "versions": versions | aliases, "valid_from": start, "expires_at": end,
             "target": {key: value for key, value in action.items() if key != "request_id"}, "contract": label,
             "basis": basis or {}, "evidence": evidence or {},
             "limits": limits or {"replicas": 5, "cpu_limit": 4, "egress": ["registry"]}}
    write(store, {"/approval/grant-1": value}, "external:issue_approval", versions | {"/approval/grant-1": 0})


class ScheduleEngine:
    """Translate frozen schedule records to generic engine calls."""

    def __init__(self, store, spec, strategy, request_for=None, evidence_key=None, grant_id="grant-1"):
        self.store = store
        self.gate = CommitGate(spec, strategy, evidence_key)
        self.request_for = request_for
        self.grant_id = grant_id

    def submit(self, trace, before_txn):
        action = trace["action"]
        request = {**action, "action": action}
        if self.request_for is not None:
            request |= self.request_for[trace["attempt_id"]]
        result = self.gate.execute(lambda: self.store, request, self.grant_id, before_txn=before_txn,
                                   lose_response=trace["lose_response"], audit_label=trace["attempt_id"])
        failed = set(result["failed_clauses"])
        trace.update(txn_seq=result["txn_seq"], gate_snapshot=result["gate_snapshot"], reason=result["reason"],
                     reapproval_requested=any(p["clause_id"] in failed and p["kind"] in ("issuance_revision", "content_identity")
                                              for p in result["predicates"]),
                     verification=[{"role": p["clause_id"], "reused": p["cache"] == "hit"} for p in result["predicates"]],
                     explanation=result)
        return result["outcome"]


def capture(store, replay, **identity):
    journal = store.revision_log()
    end, latest = store.snapshot()
    revisions = {store.initial_revision, end}
    for event in journal:
        if event["kind"] == "txn":
            revisions.update((event["revision"], event["before_etcd_revision"]))
        elif event["kind"] == "read":
            revisions.add(event["read_revision"])
    revisions.update(trace["decision_revision"] for trace in replay.traces if trace["txn_seq"] is None)
    return identity | {"namespace": store.namespace, "etcd_version": store.server_version,
                       "historical_snapshots": {str(rev): store.snapshot(rev)[1] for rev in sorted(revisions)},
                       "etcd_revision_log": journal, "attempts": replay.traces,
                       "ledger_entry": {key: cell for key, cell in latest.items() if key.startswith("/release_ledger/")},
                       "consumption_entry": {key: cell for key, cell in latest.items() if key.startswith("/single_use/")}}


def audit_wire(row):
    transactions = {event["seq"]: event for event in row["etcd_revision_log"] if event["kind"] == "txn"}
    snapshots = row["historical_snapshots"]
    findings = []
    for trace in row["attempts"]:
        evaluated = trace["gate_snapshot"]
        require(evaluated is not None, "A scheduled request lacks a snapshot")
        evaluated_cells = normalize_reads(snapshots[str(evaluated["revision"])], evaluated["cells"])
        require(evaluated_cells == evaluated["cells"], "Evaluation snapshot differs from server evidence")
        tx = transactions.get(trace["txn_seq"])
        action = trace["action"]
        key = "/release_ledger/" + action["request_id"]
        actual, receipt = trace["outcome"], None
        stale = []
        if tx:
            check_wire(row["namespace"], row["system"], trace, tx, evaluated_cells)
            require(set(trace["explanation"]["witness_keys"]) <= set(tx["compares"]), "Winner lacks a witness lock")
            require(trace["explanation"]["compares"] == tx["compares"], "Declared lock plan differs from wire")
            require(tx["compares"].get(key) == 0, "Publishing must lock an empty ledger key")
            revocations = [revision for key, revision in tx["compares"].items() if key.startswith("/revoked/")]
            require(revocations == [0], "Publishing must lock an absent revocation marker")
            spent = [key for key in tx["compares"] if key.startswith("/single_use/")]
            before = snapshots[str(tx["before_etcd_revision"])]
            stale = [key for key, revision in tx["compares"].items() if before.get(key, {}).get("rev", 0) != revision]
            if tx["succeeded"]:
                actual = "committed"
                receipt = snapshots[str(tx["revision"])][key]
                require(receipt["value"] == tx["writes"][key] == trace["explanation"]["ledger_value"]
                        and receipt["rev"] == tx["revision"] and set(tx["writes"]) == {key, *spent}, "Receipt differs from real etcd")
            else:
                require(actual == "rejected" and not tx["writes"] and stale, "Failed CAS did not expose a changed lock")
        findings.append({"step": trace["attempt_id"], "actual": actual, "ledger_entry": receipt,
                         "reason": trace["reason"], "cas": tx["succeeded"] if tx else None,
                         "changed_compare_keys": sorted(stale), "wire_compares": tx["wire_compares"] if tx else None})
    return findings
