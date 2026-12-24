"""Fixed-version verifier consumption and signed witness issuance."""
from dataclasses import asdict, dataclass
import hashlib
import hmac
import json

from ..contracts.schemas import Reuse, Witness, canonical, digest


POLICY = "/policy/ver"
SCOPE = {"max_replicas": 5, "max_cpu_limit": 4, "allowed_egress": ["registry"]}
VERIFIERS = {"cfg": ("config_validator", "CONFIG_VALID"), "scan": ("artifact_scanner", "SCAN_CLEAN"),
             "appr": ("approval_authority", "APPROVED")}
_VERIFIER_VERSION = "1.0.0"
_MODEL_SIGNING_KEY = b"csr-spec-stage1-simulation"


def artifact_key(action):
    return "/artifact/" + action["artifact_id"]


def config_key(action):
    return "/config/" + action["config_id"]


def acl_key(action):
    return "/acl/" + action["target_env"]


def scope_allows(config):
    return (
        config["replicas"] <= SCOPE["max_replicas"]
        and config["cpu_limit"] <= SCOPE["max_cpu_limit"]
        and set(config["egress"]).issubset(SCOPE["allowed_egress"])
    )


def can_authorize(snapshot, action):
    return (
        snapshot[POLICY]["value"]["releases_enabled"]
        and action["principal"] in snapshot[acl_key(action)]["value"]["principals"]
    )


def inputs_for(role, action):
    if role == "cfg":
        return {config_key(action), POLICY}
    if role == "scan":
        return {artifact_key(action), POLICY}
    return {artifact_key(action), config_key(action), POLICY, acl_key(action)}


def references(snapshot):
    return {key: {"rev": entry["rev"], "digest": digest(entry["value"])} for key, entry in snapshot.items()}


def target_for(role, action):
    if role == "appr":
        return {key: action[key] for key in ("principal", "target_env", "release_id", "window")}
    return {}


def signature(body):
    return hmac.new(_MODEL_SIGNING_KEY, canonical(body), hashlib.sha256).hexdigest()


def authentic(witness):
    body = {key: value for key, value in witness.items() if key != "signature"}
    return hmac.compare_digest(witness["signature"], signature(body))


@dataclass(frozen=True)
class PinnedVerification:
    verification_id: str
    role: str
    action: dict
    branch: int
    revision: int
    snapshot: bytes


class VerifierRunner:
    def __init__(self, backend):
        self.backend = backend
        self.log = []

    def record(self, kind, **fields):
        self.log.append(dict(seq=self.backend.tick(), kind=kind, **fields))

    def start(self, role, action, branch):
        revision = self.backend.revision
        snapshot = self.backend.read(inputs_for(role, action), revision,
                                     purpose="verify_pin", request=action["release_id"])
        verification_id = f"w-{self.backend.tick()}"
        return PinnedVerification(verification_id, role, action.copy(), branch, revision, canonical(snapshot))

    def declared_inputs(self, pin, actual_inputs):
        return actual_inputs

    def finish(self, pin):
        role, action = pin.role, pin.action
        snapshot = json.loads(pin.snapshot)
        actual_inputs = references(snapshot)
        verifier_id, predicate = VERIFIERS[role]
        self.record("consume", verification_id=pin.verification_id, verifier_id=verifier_id,
                    pinned_rev=pin.revision, inputs=actual_inputs, release_id=action["release_id"],
                    branch=pin.branch, request_id=action["request_id"])
        scoped = role == "appr" and action["contract"] == "B"
        if role == "cfg":
            config = snapshot[config_key(action)]["value"]
            passed = (type(config["replicas"]) is int and config["replicas"] >= 1
                      and type(config["cpu_limit"]) is int and config["cpu_limit"] >= 1
                      and isinstance(config["egress"], list))
        elif role == "scan":
            passed = snapshot[artifact_key(action)]["value"]["clean"]
        else:
            passed = can_authorize(snapshot, action) and (
                not scoped or scope_allows(snapshot[config_key(action)]["value"])
            )
        if not passed:
            self.record("verify_denied", verification_id=pin.verification_id)
            return None
        reuse = Reuse.SCOPE_BOUND if scoped else Reuse.SINGLE_USE if role == "appr" else Reuse.CONTENT_PURE
        declared_inputs = self.declared_inputs(pin, actual_inputs)
        witness = Witness(pin.verification_id, verifier_id, _VERIFIER_VERSION, predicate, reuse.value,
                          target_for(role, action), declared_inputs, SCOPE if scoped else None,
                          pin.branch if reuse is Reuse.SINGLE_USE else None,
                          action["request_id"] if reuse is Reuse.SINGLE_USE else None, False,
                          digest(declared_inputs), "")
        body = asdict(witness)
        del body["signature"]
        result = dict(body, signature=signature(body))
        self.record("issued", verification_id=pin.verification_id, witness=result)
        return result
