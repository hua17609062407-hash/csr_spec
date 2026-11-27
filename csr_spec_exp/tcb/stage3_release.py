"""Common Stage 3 scheduler, commit gate, and three positive retention policies."""
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns, sleep

from jsonschema import Draft202012Validator

from ..contracts.schemas import canonical, digest
from .csr_bdg import ReleaseController, ledger_key, revoked_key, spent_key
from .verifier_runner import (
    POLICY, VerifierRunner, acl_key, artifact_key, can_authorize, config_key, inputs_for, scope_allows,
)


SYSTEMS = ("B_strong", "B_cache", "CSR-Spec")
SCHEMA = Draft202012Validator({
    "type": "object", "required": ["replicas", "cpu_limit", "egress", "channel"],
    "additionalProperties": False,
    "properties": {
        "replicas": {"type": "integer", "minimum": 1},
        "cpu_limit": {"type": "integer", "minimum": 1},
        "egress": {"type": "array", "items": {"type": "string"}},
        "channel": {"enum": ["x", "y"]},
    },
})


def artifact_contents(root):
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in sorted(root.rglob("*.py"))}


def artifact_manifest(contents):
    return {path: sha256(content).hexdigest() for path, content in contents.items()}


def scan_artifact(scratch, tools, expected_count):
    if str(tools) not in sys.path:
        sys.path.insert(0, str(tools))
    from bandit.core.config import BanditConfig
    from bandit.core.manager import BanditManager

    manager = BanditManager(BanditConfig(), "file", quiet=True, ignore_nosec=True,
                            profile={"include": {"B102", "B307"}, "exclude": set()})
    manager.discover_files([scratch], recursive=True)
    if len(manager.files_list) != expected_count:
        raise RuntimeError("Bandit did not discover every pinned source file")
    manager.run_tests()
    if manager.get_skipped():
        raise RuntimeError("Bandit skipped pinned source files")
    return len(manager.get_issue_list())


class ToolRunner(VerifierRunner):
    def __init__(self, backend, corpus, approval_delay):
        super().__init__(backend)
        self.corpus = corpus
        self.approval_delay = approval_delay
        self.timings = []

    def finish(self, pin):
        start = perf_counter_ns()
        role = pin.role
        snapshot = json.loads(pin.snapshot)
        detail = {}
        passed = True
        if role == "cfg":
            passed = SCHEMA.is_valid(snapshot[config_key(pin.action)]["value"])
        elif role == "appr":
            if self.approval_delay:
                sleep(self.approval_delay)
        elif role == "scan":
            artifact = snapshot[artifact_key(pin.action)]["value"]
            contents = artifact_contents(self.corpus / artifact["package"])
            actual = "sha256:" + sha256(canonical(artifact_manifest(contents))).hexdigest()
            if actual != artifact["content"]:
                raise ValueError("Artifact pinned manifest differs from the validator input")
            with TemporaryDirectory(prefix="csr-stage3-scan-") as scratch:
                for path, value in contents.items():
                    output = Path(scratch, path)
                    output.parent.mkdir(parents=True, exist_ok=True)
                    output.write_bytes(value)
                tool_start = perf_counter_ns()
                hits = scan_artifact(scratch, self.corpus.parent / "tools", len(contents))
                detail["tool_ns"] = perf_counter_ns() - tool_start
            passed = hits == 0
            detail.update(content=actual, findings=hits, files=len(contents), target=artifact["package"])
        if not passed:
            self.record("tool_denied", verification_id=pin.verification_id, role=role)
            result = None
        else:
            result = super().finish(pin)
        self.timings.append({"role": role, "verification_id": pin.verification_id,
                             "ns": perf_counter_ns() - start, "passed": result is not None, **detail})
        return result


class DuelController(ReleaseController):
    def __init__(self, backend, system, workflow, corpus, approval_delay):
        super().__init__(backend)
        self.verifier = ToolRunner(backend, corpus, approval_delay)
        self.system = system
        self.workflow = workflow
        self.cache = {}
        self.derived = {}
        self.children = {}
        self.parents = {}
        self.derived_log = []
        self.bundle = None

    def token(self, role, action, snapshot):
        keys = inputs_for(role, action)
        if role == "appr" and action["contract"] == "B":
            keys = keys - {config_key(action)}
        target = () if role != "appr" else tuple(action[name] for name in (
            "contract", "principal", "target_env", "release_id", "window"
        ))
        if role == "appr" and action["contract"] == "A":
            target += (self.branch, action["request_id"])
        return ("1.0.0", role, target, tuple((key, snapshot[key]["rev"]) for key in sorted(keys)))

    def retain_or_verify(self, role, action):
        if self.system == "B_cache":
            snapshot = self.read(action, inputs_for(role, action), "cache_lookup")
            candidate = self.cache.get(self.token(role, action, snapshot))
        else:
            candidate = self.positive.get(role)
        if candidate is not None:
            snapshot = self.read(action, self.witness_keys(role, action, candidate), "reuse")
            if self.witness_matches(role, candidate, action, snapshot):
                self.positive[role] = candidate
                self.backend.record("reuse", request=action["release_id"], role=role, action=action,
                                    branch=self.branch, witness_id=candidate["witness_id"])
                return True
        self.positive.pop(role, None)
        pin = self.verifier.start(role, action, self.branch)
        result = self.verifier.finish(pin)
        if result is None:
            return False
        self.positive[role] = result
        if self.system == "B_cache":
            # Insert under consumed revisions even if a concurrent write advances the head.
            self.cache[self.token(role, action, result["consumed_inputs"])] = result
        return True

    def forget_derived(self, key):
        receipt = self.derived.pop(key)
        if self.system == "CSR-Spec":
            for dependency in self.children.pop(key):
                self.parents.setdefault(dependency, set()).discard(key)
            for parent in tuple(self.parents.get(receipt["id"], ())):
                self.forget_derived(parent)
            self.parents.pop(receipt["id"], None)

    def derive(self, role, inputs, dependencies, output, action):
        key = (role, tuple((name, cell["rev"]) for name, cell in sorted(inputs.items())), tuple(dependencies))
        existing = self.derived.get(key)
        if existing is not None:
            status = self.read(action, {"/revoked/" + existing["id"]}, "derived_revocation")
            if not next(iter(status.values()))["rev"]:
                self.backend.record("derived_reuse", role=role, witness_id=existing["id"])
                return existing
            self.forget_derived(key)
        if self.system == "CSR-Spec":
            for old_key in tuple(self.derived):
                if old_key in self.derived and old_key[0] == role:
                    self.forget_derived(old_key)
        sequence = self.backend.tick()
        receipt = {"id": f"d-{sequence}", "seq": sequence, "role": role, "inputs": inputs,
                   "output": output, "dependencies": dependencies}
        self.derived[key] = receipt
        if self.system == "CSR-Spec":
            self.children[key] = set(dependencies)
            for dependency in dependencies:
                self.parents.setdefault(dependency, set()).add(key)
        self.derived_log.append(receipt)
        return receipt

    def prepare_bundle(self, action):
        artifact, config = artifact_key(action), config_key(action)
        config_snapshot = self.read(action, {config}, "bundle_selector")
        selected = "/bundle/source/" + config_snapshot[config]["value"]["channel"]
        inputs = self.read(action, {artifact, config, POLICY, selected}, "bundle_inputs")
        if inputs[config] != config_snapshot[config] or not inputs[selected]["rev"]:
            return False
        provenance = inputs[artifact]["value"]
        contents = artifact_contents(self.verifier.corpus / provenance["package"])
        if digest(artifact_manifest(contents)) != provenance["content"]:
            return False
        sbom = self.derive("sbom", {name: inputs[name] for name in (artifact, POLICY)}, (),
                           {"inventory_ref": provenance["inventory_ref"], "python_files": len(contents)}, action)
        scan = self.positive["scan"]["witness_id"]
        lineage = {"inputs": inputs, "scan": scan, "sbom": sbom["id"]}
        bundle = self.derive("bundle", inputs, (scan, sbom["id"]),
                             {"scan": scan, "sbom": sbom["id"], "digest": digest(lineage)}, action)
        self.bundle = dict(lineage, bundle=bundle["id"])
        return True

    def prepare(self, action):
        acl_policy = self.read(action, {acl_key(action), POLICY}, "cheap_authorize")
        if not can_authorize(acl_policy, action):
            return False
        if not self.retain_or_verify("cfg", action):
            return False
        if action["contract"] == "B":
            config = self.read(action, {config_key(action)}, "cheap_scope_check")
            if not scope_allows(config[config_key(action)]["value"]):
                return False
        if not self.retain_or_verify("scan", action):
            return False
        if self.workflow == "derived" and not self.prepare_bundle(action):
            return False
        return self.retain_or_verify("appr", action)

    def rollback(self, action):
        super().rollback(action)
        self.bundle = None
        if self.system == "B_strong":
            self.positive.clear()
            self.derived.clear()
        elif self.system == "B_cache":
            self.cache = {key: witness for key, witness in self.cache.items()
                          if witness["reuse_class"] != "SINGLE_USE"}

    def publish(self, action, before_txn):
        keys = {ledger_key(action)}
        for role, witness in self.positive.items():
            keys.update(self.witness_keys(role, action, witness))
        if self.bundle is not None:
            keys.update(self.bundle["inputs"])
            keys.update("/revoked/" + self.bundle[role] for role in ("bundle", "sbom"))
        snapshot = self.read(action, keys, "commit_snapshot")
        if snapshot[ledger_key(action)]["rev"]:
            return "conflict"
        if set(self.positive) != {"cfg", "scan", "appr"} or not can_authorize(snapshot, action):
            return "rejected"
        if any(not self.witness_matches(role, witness, action, snapshot) for role, witness in self.positive.items()):
            return "rejected"
        compares = self.gate_compares(action, snapshot, self.positive)
        record = {"action": action, "branch": self.branch, "witnesses": self.positive}
        if self.workflow == "derived":
            bundle = self.bundle
            if bundle is None or any(snapshot[key] != cell for key, cell in bundle["inputs"].items()):
                return "rejected"
            for role in ("bundle", "sbom"):
                key = "/revoked/" + bundle[role]
                if snapshot[key]["rev"]:
                    return "rejected"
                compares[key] = 0
            compares.update({key: snapshot[key]["rev"] for key in bundle["inputs"]})
            record["bundle"] = bundle
        writes = {ledger_key(action): record}
        for witness in self.positive.values():
            if witness["reuse_class"] == "SINGLE_USE":
                writes[spent_key(witness)] = {"release_id": action["release_id"], "request_id": action["request_id"]}
        before_txn()
        success = self.backend.txn(compares, writes, purpose="release", request=action["release_id"])
        return "committed" if success else "rejected"
