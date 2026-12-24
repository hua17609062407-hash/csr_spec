"""Content-bound authorization with a revision-locked, real etcd commit."""

from hashlib import sha256

from ..contracts.schemas import canonical
from .exp2_systems import APPROVAL, ARTIFACT, CLOCK, CONFIG, CONTRACTS, GRANT_ID, POLICY, REVOKED, SPENT
from .exp2_systems import PredicateGraph, acl_key, commit_keys, ledger_key, receipt_outcome, revisions, value


SYSTEMS = ("B_cache_decoupled", "CSR_decoupled")
CALENDAR = "/calendar/window"
HEAD = "/release/head"


def digest(data):
    return sha256(canonical(data)).hexdigest()


def artifact_identity(artifact):
    return digest(artifact["content"])


def bound_content(profile, binding):
    if profile == "github_pr":
        return {key: binding[key] for key in ("diff", "merge_base")}
    if profile == "gcp":
        return {"digest": binding["digest"]}
    return binding


class DecoupledRelease:
    def __init__(self, gate, contract, profile=None, requests=None):
        if gate.system not in SYSTEMS:
            raise ValueError("Unknown decoupled system")
        self.gate = gate
        self.contract = contract
        scope, use = CONTRACTS[contract]
        self.scoped = scope == "scoped"
        self.once = use == "single"
        self.profile = profile
        self.requests = requests
        self.flat = {}
        self.graph = PredicateGraph() if gate.system == "CSR_decoupled" else None

    def predicate(self, trace, role, identity, anchors, compute):
        key = (role, identity)
        if self.graph is None:
            token = (key, anchors)
            reused = token in self.flat
            if not reused:
                self.flat[token] = compute()
            decision = self.flat[token]
        else:
            decision, reused = self.graph.get(key, anchors, (), compute)
        trace["verification"].append({"role": role, "accepted": decision, "reused": reused,
                                      "consumed_revisions": dict(anchors)})
        return decision

    def submit(self, trace, before_txn):
        action = trace["action"]
        request = action if self.requests is None else self.requests[trace["attempt_id"]]
        request_digest = digest(request)
        trace["req_digest"] = request_digest
        keys = commit_keys(action)
        if self.profile in ("aws_manual", "aws_auto"):
            keys.add(CALENDAR)
        if self.profile == "github_pr":
            keys.add(HEAD)
        snapshot = self.gate.acquire(trace, keys)
        existing = value(snapshot, ledger_key(action))
        if existing is not None:
            return "already_committed" if existing["req_digest"] == request_digest else "conflict"

        policy = value(snapshot, POLICY)
        acl = value(snapshot, acl_key(action))
        if not policy or not acl or not policy["releases_enabled"] or action["principal"] not in acl["principals"]:
            trace["reason"] = "cheap_access_veto"
            return "rejected"
        if CALENDAR in keys:
            calendar = value(snapshot, CALENDAR)
            if not calendar or not (calendar["status"] == "OPEN" or calendar["freeze_approved"]):
                trace["reason"] = "execution_calendar_veto"
                return "rejected"
        artifact = value(snapshot, ARTIFACT)
        if not artifact:
            trace["reason"] = "artifact_missing"
            return "rejected"
        identity = artifact_identity(artifact)
        if self.profile:
            binding = request["binding"]
            if (digest(bound_content(self.profile, binding)) != identity
                    or (HEAD in keys and binding["head"] != value(snapshot, HEAD))):
                trace["reason"] = "external_request_mismatch"
                return "rejected"
        if self.graph is not None:
            self.graph.refresh(snapshot)

        config = value(snapshot, CONFIG)
        config_ok = self.predicate(
            trace, "config", (), revisions(snapshot, (CONFIG, POLICY)),
            lambda: bool(config and type(config["replicas"]) is int and config["replicas"] > 0
                         and type(config["cpu_limit"]) is int and config["cpu_limit"] > 0
                         and isinstance(config["egress"], list)),
        )
        if not config_ok:
            trace["reason"] = "config_invalid"
            return "rejected"
        artifact_ok = self.predicate(
            trace, "artifact", identity, revisions(snapshot, (ARTIFACT, POLICY)), lambda: bool(artifact["clean"]),
        )
        if not artifact_ok:
            trace["reason"] = "artifact_invalid"
            return "rejected"

        target = {key: part for key, part in action.items() if key != "request_id"}
        approval_identity = (tuple(sorted(target.items())), identity)
        issued_versions = {POLICY, acl_key(action)}
        if not self.scoped:
            issued_versions.add(CONFIG)
        approval_inputs = issued_versions | {APPROVAL, CONFIG, CLOCK, REVOKED}
        if self.once:
            approval_inputs.add(SPENT)
        grant = value(snapshot, APPROVAL)

        def approval_check():
            if (not grant or grant["contract"] != self.contract or grant["target"] != target
                    or not grant["valid_from"] <= value(snapshot, CLOCK) < grant["expires_at"]
                    or value(snapshot, REVOKED) or (self.once and value(snapshot, SPENT))):
                return False
            if grant["artifact_digest"] != identity:
                return False
            if any(snapshot[key]["rev"] != grant["versions"].get(key) for key in issued_versions):
                return False
            if self.scoped:
                limits = grant["limits"]
                return (config["replicas"] <= limits["replicas"] and config["cpu_limit"] <= limits["cpu_limit"]
                        and set(config["egress"]) <= set(limits["egress"]))
            return True

        approval_ok = self.predicate(
            trace, "approval", approval_identity, revisions(snapshot, approval_inputs), approval_check,
        )
        release_ok = approval_ok
        if self.graph is not None:
            release_ok, reused = self.graph.get(
                ("release_ready", approval_identity), (),
                (("config", ()), ("artifact", identity), ("approval", approval_identity)),
                lambda: config_ok and artifact_ok and approval_ok,
            )
            trace["verification"].append({"role": "release_ready", "accepted": release_ok, "reused": reused})
        if not release_ok:
            trace["reason"] = "approval_incompatible"
            trace["reapproval_requested"] = True
            return "rejected"

        writes = {ledger_key(action): {"action": action, "grant": GRANT_ID, "req_digest": request_digest}}
        if self.once:
            writes[SPENT] = {"request_id": action["request_id"], "grant": GRANT_ID}
        # The issuing artifact revision is archival evidence. The transaction
        # protects the newly evaluated revision of every key read by this gate.
        compares = dict(revisions(snapshot, keys))
        before_txn()
        result = self.gate.store(trace, compares, writes)
        if result is False:
            trace["reason"] = "snapshot_changed_before_txn"
        return receipt_outcome(result)
