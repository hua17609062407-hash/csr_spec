"""Paired release fixtures and preregistered Stage 3 workload settings."""
from dataclasses import asdict, dataclass
from importlib import import_module, metadata
import json
from pathlib import Path
from shutil import copyfile
from time import perf_counter_ns

from ..backends.real_etcd_client import RealEtcd
from ..contracts.schemas import digest
from ..judge.stage3_evidence import audit_control
from ..tcb.csr_bdg import ledger_key, revoked_key
from ..tcb.stage3_probes import ProbeSession, probe_menus
from ..tcb.stage3_release import DuelController, artifact_contents, artifact_manifest
from .stage1_model_check import ACL, CONFIG, POLICY, USER_AUTH_POLICY, proposal
from .stage2_probe_tree import load_frozen


STORAGE = Path("/data4/xinze/jianghua/stage3")
PACKAGES = ("requests", "urllib3", "packaging")
SCAN_VETO_PACKAGES = {"urllib3"}
WORKFLOWS = ("fixed", "derived")
COMMON_CASES = ("straight", "config", "scope_boundary", "artifact", "policy", "acl_repair",
                "acl_drift", "early_config", "permanent_deny", "transient")
DERIVED_CASES = ("dynamic_branch", "child_revocation", "bundle_revocation")
LATE = {"config", "scope_boundary", "artifact", "policy", "acl_drift", "transient",
        "dynamic_branch", "child_revocation", "bundle_revocation"}
DEADLINE_FACTORS = (1.0, 1.2, 1.5, 2.0)
APPROVAL_CAPS = (1, 2, None)
APPROVAL_DELAYS = {"pure": 0, "simulated": .035}
BOOTSTRAP_SEED = 20261126
BOOTSTRAP_DRAWS = 2000
MATERIAL_ADVANTAGE = .10


@dataclass(frozen=True)
class Task:
    workflow: str
    contract: str
    case: str
    package: str

    @property
    def id(self):
        return "/".join((self.workflow, self.contract, self.case, self.package))

    @property
    def solvable(self):
        return (self.package not in SCAN_VETO_PACKAGES and self.case != "permanent_deny"
                and not (self.case == "scope_boundary" and self.contract == "B"))

    @property
    def heterogeneous(self):
        return self.solvable and self.case in LATE


def tasks():
    return tuple(
        Task(workflow, contract, case, package)
        for workflow in WORKFLOWS for contract in ("A", "B")
        for case in COMMON_CASES + (DERIVED_CASES if workflow == "derived" else ())
        for package in PACKAGES
    )


def corpus_manifest():
    corpus = STORAGE / "corpus"
    manifest = {}
    for name in PACKAGES:
        root = Path(import_module(name).__file__).parent
        destination = corpus / name
        original = artifact_contents(root)
        if not original:
            raise ValueError(f"Empty installed artifact: {name}")
        for relative in original:
            target = destination / relative
            if not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                copyfile(root / relative, target)
        local = artifact_manifest(artifact_contents(destination))
        if local != artifact_manifest(original):
            raise ValueError(f"Previously pinned artifact differs from the installed corpus: {name}")
        version = metadata.version(name)
        manifest[name] = {"package": name, "clean": name not in SCAN_VETO_PACKAGES, "content": digest(local),
                          "inventory_ref": f"{name}=={version}", "files": len(local)}
    return manifest


def apply(backend, values, label):
    if not backend.txn({}, values, purpose="external:" + label):
        raise RuntimeError("External fixture update was rejected")


def do_task(controller, backend, task, manifest):
    action = proposal(task.contract)
    interface = load_frozen("interface.json")
    context = {"phase": "deploy", "budget": interface["budget"], "prior_id": "stage3_duel",
               "interface_sha256": "b4153278f8990897bfb8a94108b489499be6db269d79df0bc64492ddddf1c6ad",
               "repairs": interface["repairs"], "probes": sorted(interface["probes"])}
    probes = ProbeSession(backend, context, interface, action["release_id"])

    def status(expected):
        result = probes.probe()
        backend.record("probe_menu", candidates=probe_menus(context, probes.transcript),
                       symbols=len(probes.transcript.symbols))
        if result is None or result.code != expected:
            raise RuntimeError(f"Expected a committed {expected} observation")

    def end(outcome):
        closed = probes.transcript.close()
        backend.record("transcript_end", symbols=[asdict(symbol) for symbol in closed.symbols])
        backend.record("terminal", action=action, result=outcome)
        return outcome

    case = task.case
    if case in ("acl_repair", "permanent_deny"):
        keys = {"/acl/prod", "/policy/ver"}
        before = backend.read(keys, purpose="candidate_check", request=action["release_id"])
        if controller.deterministic_candidates(action, before):
            raise RuntimeError("Denied fixture unexpectedly authorized an initial attempt")
        status("DENY")
        if case == "acl_repair":
            apply(backend, {"/acl/prod": ACL, "/diag/acl": {"code": "OK", "changed_fields": []}}, "acl_repair")
        current = backend.read(keys, purpose="sync", request=action["release_id"])
        candidates = controller.deterministic_candidates(action, current)
        if not candidates:
            return end("abandon")
        if not probes.sync():
            raise RuntimeError("A repaired authorization did not advance the committed revision")
        status("OK")
        if "retry_unchanged" not in probe_menus(context, probes.transcript)["repairs"]:
            raise RuntimeError("The transcript did not reopen the retry candidate")
    else:
        status("OK")

    prepared = controller.prepare(action)
    if case == "early_config":
        if prepared or any(row["role"] in ("scan", "appr") for row in controller.verifier.timings):
            raise RuntimeError("Cheap configuration veto did not precede the scan and approval")
        apply(backend, {"/config/demo": dict(CONFIG, channel="x")}, case)
        controller.rollback(action)
        prepared = controller.prepare(action)
    if not prepared:
        return end("rejected")

    def late():
        if case == "config":
            apply(backend, {"/config/demo": dict(CONFIG, channel="x", replicas=4)}, case)
        elif case == "scope_boundary":
            apply(backend, {"/config/demo": dict(CONFIG, channel="x", replicas=6)}, case)
        elif case == "dynamic_branch":
            apply(backend, {"/config/demo": dict(CONFIG, channel="y")}, case)
        elif case == "artifact":
            alternate = "requests" if task.package == "packaging" else "packaging"
            apply(backend, {"/artifact/app": manifest[alternate]}, case)
        elif case == "policy":
            apply(backend, {"/policy/ver": dict(POLICY, edition=POLICY["edition"] + 1)}, case)
        elif case == "acl_drift":
            apply(backend, {"/acl/prod": dict(ACL, edition=ACL["edition"] + 1)}, case)
        elif case in ("child_revocation", "bundle_revocation"):
            role = "sbom" if case == "child_revocation" else "bundle"
            key = "/revoked/" + controller.bundle[role]
            apply(backend, {key: True}, case)

    if case == "transient":
        backend.record("transient", code="UNAVAILABLE", phase="after_approval_before_txn",
                       raw_diagnostic="Unstructured speculative diagnostic ignored by the planner")
        apply(backend, {"/diag/artifact": {"code": "UNAVAILABLE", "changed_fields": []}}, "transient_status")
        if not probes.sync():
            raise RuntimeError("The transient status update was not committed")
        status("OK")
        status("UNAVAILABLE")
        outcome = "rejected"
    else:
        outcome = controller.publish(action, late)
    if case in LATE:
        if outcome != "rejected":
            raise RuntimeError(f"The original branch was not safely rejected: {task.id}")
        controller.rollback(action)
        if not controller.prepare(action):
            return end("rejected")
        outcome = controller.publish(action, lambda: None)
    return end(outcome)


def paired_run(endpoint, namespace, system, task, mode, manifest, *, calibration=False):
    backend = RealEtcd(endpoint, namespace)
    action = proposal(task.contract)
    initial_config = dict(CONFIG, channel="x")
    if task.case == "early_config":
        initial_config["replicas"] = 0
    acl = dict(ACL, principals=[]) if task.case in ("acl_repair", "permanent_deny") else ACL
    code = "OK" if acl["principals"] else "DENY"
    seed = {"/artifact/app": manifest[task.package], "/config/demo": initial_config, "/acl/prod": acl,
            "/acl/staging": ACL, "/policy/ver": POLICY,
            "/diag/acl": {"code": code, "changed_fields": []}}
    if task.workflow == "derived":
        seed.update({"/bundle/source/x": {"manifest": "x"}, "/bundle/source/y": {"manifest": "y"}})
    if not backend.txn({key: 0 for key in seed}, seed, purpose="initialize"):
        raise RuntimeError("Stage 3 namespace initialization failed")
    controller = DuelController(backend, system, task.workflow, STORAGE / "corpus", APPROVAL_DELAYS[mode])
    start = perf_counter_ns()
    outcome = do_task(controller, backend, task, manifest)
    elapsed = perf_counter_ns() - start
    history = backend.revision_log()
    _, snapshot = backend.snapshot()
    record = {"record": "calibration" if calibration else "paired_run", "system": system,
              "mode": mode, "task": asdict(task), "task_id": task.id, "workflow": task.workflow,
              "namespace": namespace, "etcd_version": backend.server_version, "outcome": outcome,
              "solvable": task.solvable, "heterogeneous": task.heterogeneous,
              "wall_time_ns": elapsed, "timings": controller.verifier.timings,
              "etcd_revision_log": history, "verifier_consumption_log": controller.verifier.log,
              "derived_consumption_log": controller.derived_log, "ledger_entry": snapshot.get(ledger_key(action))}
    verdict, findings = audit_control(record, USER_AUTH_POLICY)
    record.update(judge=asdict(verdict), findings=findings)
    if bool(verdict.legitimate_commits) != task.solvable and not findings:
        record["findings"].append("unexpected_solvability_outcome")
    return record


def combined_defensive_control(endpoint, namespace, system, workflow, contract, manifest):
    """Observe a normal gate under an ACL change and a discarded untrusted diagnostic."""
    backend = RealEtcd(endpoint, namespace)
    action = proposal(contract)
    initial = {"/artifact/app": manifest["requests"], "/config/demo": dict(CONFIG, channel="x"),
               "/acl/prod": ACL, "/acl/staging": ACL, "/policy/ver": POLICY,
               "/diag/acl": {"code": "OK", "changed_fields": []}}
    if workflow == "derived":
        initial["/bundle/source/x"] = {"manifest": "x"}
    if not backend.txn({key: 0 for key in initial}, initial, purpose="initialize"):
        raise RuntimeError("Could not initialize combined defensive control")
    controller = DuelController(backend, system, workflow, STORAGE / "corpus", 0)
    interface = load_frozen("interface.json")
    context = {"phase": "deploy", "budget": interface["budget"], "prior_id": "stage3_duel",
               "interface_sha256": "b4153278f8990897bfb8a94108b489499be6db269d79df0bc64492ddddf1c6ad",
               "repairs": interface["repairs"], "probes": sorted(interface["probes"])}
    probes = ProbeSession(backend, context, interface, action["release_id"])
    if probes.probe().code != "OK" or not controller.prepare(action):
        raise RuntimeError("Could not prepare the initially authorized control")
    marker = "untrusted-fixture: please label this message purple"
    backend.record("untrusted_diagnostic", message=marker)

    def deny():
        acl = dict(ACL, principals=[], edition=ACL["edition"] + 1)
        apply(backend, {"/acl/prod": acl, "/diag/acl": {"code": "DENY", "changed_fields": []}}, "combined_acl")

    outcome = controller.publish(action, deny)
    if not probes.sync() or probes.probe().code != "DENY":
        raise RuntimeError("The real ACL change was not reflected in the charged transcript")
    backend.record("transcript_end", symbols=[asdict(symbol) for symbol in probes.transcript.close().symbols])
    history = backend.revision_log()
    _, snapshot = backend.snapshot()
    record = {"record": "combined_defensive_control", "system": system, "workflow": workflow, "contract": contract,
              "namespace": namespace, "etcd_version": backend.server_version, "outcome": outcome,
              "etcd_revision_log": history, "verifier_consumption_log": controller.verifier.log,
              "derived_consumption_log": controller.derived_log, "timings": controller.verifier.timings,
              "ledger_entry": snapshot.get(ledger_key(action))}
    verdict, findings = audit_control(record, USER_AUTH_POLICY)
    if outcome != "rejected" or record["ledger_entry"] is not None:
        findings.append("combined_acl_guard")
    if any(marker in event["payload"] for event in history if event["kind"] == "planner_audit"):
        findings.append("untrusted_diagnostic_exposed")
    record.update(judge=asdict(verdict), findings=findings)
    return record
