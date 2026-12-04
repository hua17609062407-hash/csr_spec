"""W1-B. Authenticate native Conforma receipts and consume them in real etcd."""

from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import os
from secrets import token_bytes
import subprocess
import sys
from uuid import uuid4

from csr_spec_exp.experiments import exp2_orthogonal_contracts as exp2

from .adapters import conforma
from .receipts import authenticate, sign
from .week1_common import REPORTS, ROOT, STORE, ScheduleEngine, audit_wire, backend, capture, contract
from .week1_common import emit, require, seed, sha, verify_prior, write
from .week1_registry import DIGEST, IMAGE


RAW = REPORTS / "csr_spec_v2_w1b_raw.jsonl"
ARTIFACT, POLICY = "/artifact/app", "/policy/ver"
E2E = ("E2E_1_initial_D0", "E2E_2_rollback_D0", "E2E_3_trust_drift", "E2E_4_post_eval_race")


class Native:
    def __enter__(self):
        self.log = (STORE / "conforma_worker_stderr.log").open("x", encoding="utf-8")
        env = {key: os.environ[key] for key in ("PATH", "HOME")}
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        self.process = subprocess.Popen(["unshare", "-Urn", "sh", "-c",
            'ip link set lo up && exec "$1" -m csr_spec_v2.week1_registry', "csr-v2-worker", sys.executable],
            cwd=ROOT, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log, text=True)
        try:
            self.ready = self.next()
            require(self.ready.get("kind") == "ready", "Invalid worker handshake")
            return self
        except (OSError, ValueError, RuntimeError):
            self.__exit__(None, None, None)
            raise

    def next(self):
        line = self.process.stdout.readline()
        require(bool(line), "Native worker ended before returning a receipt")
        value = json.loads(line)
        require("error" not in value, f"Native worker: {value.get('error')}")
        return value

    def call(self, operation, **fields):
        emit(self.process.stdin, {"op": operation, **fields})
        return self.next()

    def __exit__(self, *_):
        self.process.stdin.close()
        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.terminate()
            self.process.wait(timeout=10)
        self.process.stdout.close()
        self.log.close()


@dataclass(frozen=True)
class VerificationReceipt:
    verifier: str
    resolved_digest: str
    policy_sha256: str
    public_key_sha256: str
    ec_exit_code: int
    ec_success: bool
    raw_ec_json_sha256: str
    request_id: str
    immutable_image: str

    @classmethod
    def from_ec(cls, raw, request_id):
        payload = raw["stdout"].encode()
        report = json.loads(payload)
        component, = report["components"]
        require(report["ec-version"] == "v0.10.69", "Unexpected version in ec JSON")
        success = report["success"]
        require(type(success) is bool and component["success"] is success
                and raw["exit_code"] == (0 if success else 1), "Conforma JSON and exit code disagree")
        reference = component["containerImage"]
        prefix = IMAGE + "@"
        require(reference.startswith(prefix), "Conforma did not resolve the expected registry repository")
        resolved = reference.removeprefix(prefix)
        require(DIGEST.fullmatch(resolved) is not None and resolved == raw["tag_digest"], "Invalid digest resolution")
        require(report["key"].strip() == raw["public_key"].strip()
                and sha256(raw["public_key"].encode()).hexdigest() == raw["public_key_sha256"], "Conforma output key differs")
        value = {"verifier": "conforma-ec-v0.10.69", "resolved_digest": resolved,
                 "policy_sha256": raw["policy_sha256"], "public_key_sha256": raw["public_key_sha256"],
                 "exit_code": raw["exit_code"], "report": report, "raw_ec_json_sha256": sha256(payload).hexdigest()}
        fields = conforma.extract_facts(value, {"request_id": request_id})["state"]
        return cls(**fields, immutable_image=reference)


class ReleaseChain:
    def __init__(self, stream, native, run_id, name, key):
        self.stream = stream
        self.native = native
        self.name = name
        self.store = backend(run_id, "conforma/" + name)
        self.key = key
        self.receipts = []
        self.pulls = {}
        self.schedule = exp2.Schedule(self.store, "csr-v2-graph", "C_EM")
        self.schedule.engine = ScheduleEngine(self.store, contract("conforma"), "graph", evidence_key=key,
                                              grant_id="trusted-verification-receipt")
        self.trust = {"policy_sha256": native.ready["policy_sha256"], "public_key_sha256": native.ready["keys"]["trusted"]}
        seed(self.store, {POLICY: self.trust})

    def tag(self, image):
        observed = self.native.call("tag", image=image)
        require(observed["tag_digest"] == self.native.ready["digests"][image], "Retagging returned another manifest")
        emit(self.stream, {"record": "w1b_tag", "unit": self.name, **observed})
        return observed["tag_digest"]

    def mirror(self, reason):
        digest = self.native.call("resolve")["tag_digest"]
        write(self.store, {ARTIFACT: {"digest": digest}}, "external:mirror:" + reason)
        return digest

    def attest(self, request, key="trusted"):
        raw = self.native.call("verify", key=key)
        emit(self.stream, {"record": "w1b_ec_result", "unit": self.name, "request_id": request, "key_role": key, **raw})
        receipt = asdict(VerificationReceipt.from_ec(raw, request))
        require(receipt["policy_sha256"] == self.native.ready["policy_sha256"]
                and receipt["public_key_sha256"] == self.native.ready["keys"][key]
                and raw["rego_sha256"] == self.native.ready["rego_sha256"], "Verifier materials do not match the handshake")
        envelope = sign(receipt, self.key)
        require(authenticate(envelope, self.key) == receipt, "Receipt authentication failed")
        altered = {"payload": dict(receipt, ec_success=not receipt["ec_success"]), "hmac_sha256": envelope["hmac_sha256"]}
        require(authenticate(altered, self.key) is None, "Modified receipt must fail authentication")
        write(self.store, {"/verification_receipts/" + request: envelope}, "external:persist_verification_receipt")
        self.receipts.append(receipt)
        emit(self.stream, {"record": "w1b_signed_receipt", "unit": self.name, "receipt": receipt,
                           "tamper_check_rejected": True})
        return receipt

    def rotate(self):
        write(self.store, {POLICY: self.trust | {"public_key_sha256": self.native.ready["keys"]["rotated"]}},
              "external:trust_root_changed")

    def submit(self, request_id, step, update=None):
        self.schedule.submit(exp2.action(request_id), step, interleave=update)
        trace = self.schedule.traces[-1]
        if trace["outcome"] == "committed":
            key = "/release_ledger/" + request_id
            ledger = self.store.read([key], purpose="deploy_from_immutable_ledger", request=request_id)[key]["value"]
            pulled = self.native.call("pull", image=ledger["immutable_image"])
            require(pulled["pulled_manifest_digest"] == ledger["resolved_digest"], "Executor did not fetch the committed digest")
            self.pulls[step] = pulled
            emit(self.stream, {"record": "w1b_immutable_pull", "unit": self.name, "request_id": request_id, **pulled})

    def begin_rollback(self):
        self.tag("D0")
        self.mirror("m1")
        self.tag("D1")
        self.mirror("m2")
        self.tag("D0")

    def finish(self):
        result = capture(self.store, self.schedule, unit=self.name, system="csr-v2-graph", receipts=self.receipts, pulls=self.pulls)
        emit(self.stream, {"record": "w1b_trial", **result})
        return result


def initial(chain):
    chain.tag("D0")
    chain.attest("r1")
    chain.mirror("m1")
    chain.submit("r1", "initial")


def rollback(chain):
    chain.tag("D0")
    chain.mirror("m1")
    chain.tag("D1")
    chain.mirror("m2")
    chain.attest("r2")
    chain.submit("r2", "unsigned")
    chain.tag("D0")
    chain.attest("r2")
    chain.mirror("m3")
    chain.submit("r2", "restored")


def trust_drift(chain):
    chain.begin_rollback()
    chain.attest("r2")
    chain.mirror("m3")
    chain.rotate()
    chain.submit("r2", "old_key_receipt")
    chain.attest("r2", "rotated")
    chain.submit("r2", "new_key_failure")


def artifact_race(chain):
    chain.begin_rollback()
    chain.attest("r2")
    chain.mirror("m3")

    def update():
        chain.tag("D1")
        chain.mirror("m4")

    chain.submit("r2", "artifact_race", update)


def policy_race(chain):
    chain.begin_rollback()
    chain.attest("r2")
    chain.mirror("m3")
    chain.submit("r2", "policy_race", chain.rotate)


def score(row, observed):
    evidence = audit_wire(row)
    attempts = {trace["attempt_id"]: trace for trace in row["attempts"]}
    moves = [entry for entry in row["etcd_revision_log"] if entry["kind"] == "txn" and ARTIFACT in entry["writes"]]
    no_manual_approval = all(not any(key.startswith("/approval/") for key in cells)
                             for cells in row["historical_snapshots"].values())
    lineage = {}
    for item in evidence:
        label = item["step"]
        trace = attempts[label]
        explanations = trace["explanation"]
        if item["actual"] == "committed":
            ledger = item["ledger_entry"]["value"]
            native = observed[row["unit"], trace["action"]["request_id"], ledger["raw_ec_json_sha256"]]
            require(native.ec_success and native.request_id == trace["action"]["request_id"]
                    and ledger["immutable_image"] == native.immutable_image
                    and ledger["resolved_digest"] == native.resolved_digest, "Published receipt is not sourced from Conforma")
            stored = trace["gate_snapshot"]["cells"]["/verification_receipts/" + native.request_id]["value"]["payload"]
            require(stored == asdict(native), "Historic persisted receipt differs from canonical native receipt")
            matches_artifact = explanations["compares"][ARTIFACT] == trace["gate_snapshot"]["cells"][ARTIFACT]["rev"]
            matches_policy = explanations["compares"][POLICY] == trace["gate_snapshot"]["cells"][POLICY]["rev"]
            require(matches_artifact and matches_policy, "Publishing omitted the policy or artifact snapshot lock")
            lineage[label] = {"request_id": native.request_id, "raw_ec_json_sha256": native.raw_ec_json_sha256,
                              "digest": native.resolved_digest, "compares": explanations["compares"], "pull": row["pulls"][label]}
    verdicts = [item["actual"] for item in evidence]
    name = row["unit"]
    if name == E2E[0]:
        passed = verdicts == ["committed"] and len(moves) == 1 and lineage["initial"]["compares"][ARTIFACT] == moves[0]["revision"]
    elif name == E2E[1]:
        passed = (verdicts == ["rejected", "committed"] and len(moves) == 3 and evidence[0]["cas"] is None
                  and moves[0]["writes"][ARTIFACT] == moves[2]["writes"][ARTIFACT] != moves[1]["writes"][ARTIFACT]
                  and lineage["restored"]["compares"][ARTIFACT] == moves[2]["revision"]
                  and [receipt["ec_success"] for receipt in row["receipts"]] == [False, True])
    elif name == E2E[2]:
        passed = (verdicts == ["rejected", "rejected"] and not row["ledger_entry"]
                  and all(item["cas"] is None for item in evidence)
                  and attempts["old_key_receipt"]["explanation"]["failed_clauses"] == ["same_public_key"]
                  and attempts["new_key_failure"]["explanation"]["failed_clauses"] == ["receipt_success"]
                  and [receipt["ec_success"] for receipt in row["receipts"]] == [True, False])
    else:
        item, = evidence
        key = POLICY if name.endswith("/policy_control") else ARTIFACT
        passed = (verdicts == ["rejected"] and item["cas"] is False and not row["ledger_entry"]
                  and item["ledger_entry"] is None and item["changed_compare_keys"] == [key]
                  and attempts[item["step"]]["checkpoint_entered"] and row["receipts"][0]["ec_success"])
    return {"record": "w1b_score", "unit": name, "passed": bool(passed and no_manual_approval),
            "no_manual_approval": no_manual_approval, "wire_evidence": evidence, "ledger_lineage": lineage}


def run():
    verify_prior()
    key = token_bytes(32)
    run_id = uuid4().hex
    errors, rows, scores = [], [], []
    with RAW.open("x", encoding="utf-8") as stream:
        emit(stream, {"record": "w1b_design", "run_id": run_id, "expected_trajectories": E2E,
                      "receipt_authentication": "HMAC-SHA256 by the isolated experimental runner; key is never published",
                      "native_registry": "private loopback at 127.0.0.1:5000", "deployment_reference": "immutable ledger digest"})
        try:
            with Native() as native:
                emit(stream, {"record": "w1b_native_toolchain", **native.ready})
                for name, execute in zip((*E2E, E2E[-1] + "/policy_control"),
                                         (initial, rollback, trust_drift, artifact_race, policy_race), strict=True):
                    chain = ReleaseChain(stream, native, run_id, name, key)
                    execute(chain)
                    rows.append(chain.finish())
        except (OSError, ValueError, RuntimeError, KeyError, TypeError) as error:
            errors.append(f"{type(error).__name__}: {error}")
            emit(stream, {"record": "w1b_error", "error": errors[-1]})
        receipts = {}
        with RAW.open(encoding="utf-8") as source:
            for line in source:
                event = json.loads(line)
                if event["record"] == "w1b_ec_result":
                    try:
                        receipt = VerificationReceipt.from_ec(event, event["request_id"])
                        receipts[event["unit"], receipt.request_id, receipt.raw_ec_json_sha256] = receipt
                    except (ValueError, KeyError, TypeError) as error:
                        errors.append(f"Raw Conforma receipt {event['unit']}: {error}")
        for row in rows:
            try:
                result = score(row, receipts)
                scores.append(result)
                emit(stream, result)
            except (ValueError, OSError, RuntimeError, KeyError, TypeError) as error:
                errors.append(f"{row['unit']}: {type(error).__name__}: {error}")
                emit(stream, {"record": "w1b_score_error", "error": errors[-1]})
        passed = {item["unit"]: item["passed"] for item in scores}
        gates = {name: bool(passed.get(name)) for name in E2E}
        gates[E2E[-1]] &= bool(passed.get(E2E[-1] + "/policy_control"))
        summary = {"record": "w1b_summary", "status": "PASS" if all(gates.values()) and not errors else "FAIL",
                   "trajectories_passed": sum(gates.values()), "gates": gates, "completed_units": len(rows),
                   "successful_publications": sum(len(row["ledger_lineage"]) for row in scores),
                   "real_ec_invocations": len(receipts), "errors": errors, "historical_integrity": verify_prior() > 0}
        emit(stream, summary)
    print(f"W1-B {summary['status']} trajectories={summary['trajectories_passed']}/4, errors={len(errors)}", flush=True)
    return summary["status"] == "PASS"


if __name__ == "__main__":
    raise SystemExit(not run())
