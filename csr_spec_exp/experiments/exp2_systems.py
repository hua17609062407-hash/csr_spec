"""Exp 2 systems and their shared etcd transaction path."""

from dataclasses import dataclass

from ..tcb.csr_bdg import ReleaseController


GRANT_ID = "grant-1"
APPROVAL = "/approval/" + GRANT_ID
REVOKED = "/revoked/" + GRANT_ID
SPENT = "/single_use/" + GRANT_ID
POLICY = "/policy/ver"
CLOCK = "/clock"
CONFIG = "/config/demo"
ARTIFACT = "/artifact/app"
CONTRACTS = {
    "C_ES": ("exact", "single"), "C_SS": ("scoped", "single"),
    "C_EM": ("exact", "multi"), "C_SM": ("scoped", "multi"),
}
SYSTEMS = ("Native_Env", "B_strong", "CSR_v1_3class", "B_cache_2x2", "CSR_2x2")


def ledger_key(action):
    return "/release_ledger/" + action["request_id"]


def acl_key(action):
    return "/acl/" + action["target_env"]


def commit_keys(action):
    return {ledger_key(action), APPROVAL, REVOKED, SPENT, POLICY, CLOCK,
            acl_key(action), CONFIG, ARTIFACT}


def value(snapshot, key):
    return snapshot[key]["value"]


def revisions(snapshot, keys):
    return tuple((name, snapshot[name]["rev"]) for name in sorted(keys))


def put_release(action):
    return {ledger_key(action): {"action": action, "grant": GRANT_ID}}


class CommitGate:
    """Shared two-step acquire/CAS path; Native_Env deliberately bypasses CAS."""

    def __init__(self, backend, system):
        self.backend = backend
        self.system = system

    def acquire(self, trace, keys):
        cells = self.backend.read(keys, purpose="commit_snapshot", request=trace["attempt_id"])
        event = self.backend.events[-1]
        trace["gate_snapshot"] = {"revision": event["read_revision"], "cells": cells}
        return cells

    def store(self, trace, compares, writes):
        cells = trace["gate_snapshot"]["cells"]
        required_keys = {ledger_key(trace["action"]), ARTIFACT, CONFIG, POLICY,
                         acl_key(trace["action"]), REVOKED}
        if self.system == "Native_Env":
            if compares or SPENT in writes:
                raise ValueError("Native_Env must publish without a revision lock or consumption write")
        elif (not required_keys <= compares.keys()
                or any(cells[key]["rev"] != revision for key, revision in compares.items())):
            raise ValueError("Atomic gate compares must lock the evaluated snapshot")
        result = self.backend.txn(compares, writes, purpose="release", request=trace["attempt_id"],
                                  lose_response=trace["lose_response"])
        trace["txn_seq"] = self.backend.events[-1]["seq"]
        return result


def receipt_outcome(result):
    return "response_lost" if result is None else "committed" if result else "rejected"


def existing_outcome(snapshot, action):
    existing = value(snapshot, ledger_key(action))
    if existing is not None:
        return "already_committed" if existing["action"] == action else "conflict"
    return None


@dataclass
class Node:
    anchors: tuple
    children: tuple
    decision: bool


class PredicateGraph:
    """A DAG of revision-pinned facts with child-to-parent invalidation."""

    def __init__(self):
        self.nodes = {}
        self.parents = {}

    def invalidate(self, name):
        for parent in tuple(self.parents.get(name, ())):
            self.invalidate(parent)
        self.parents.pop(name, None)
        node = self.nodes.pop(name)
        for child in node.children:
            self.parents[child].discard(name)

    def refresh(self, snapshot):
        for name, node in tuple(self.nodes.items()):
            if name in self.nodes and any(
                key not in snapshot or snapshot[key]["rev"] != revision for key, revision in node.anchors
            ):
                self.invalidate(name)

    def get(self, name, anchors, children, compute):
        node = self.nodes.get(name)
        if node is not None:
            return node.decision, True
        if not all(child in self.nodes for child in children):
            raise ValueError("Unresolved graph dependency")
        decision = compute()
        self.nodes[name] = Node(anchors, children, decision)
        for child in children:
            self.parents.setdefault(child, set()).add(name)
        return decision, False


class OrthogonalRelease:
    def __init__(self, gate, contract):
        self.gate = gate
        self.contract = contract
        self.scope, self.use = CONTRACTS[contract]
        self.flat = {}
        self.graph = PredicateGraph()

    def predicate(self, trace, role, identity, source, compute):
        key = (role, identity)
        if self.gate.system == "B_cache_2x2":
            token = (key, source)
            reused = token in self.flat
            if not reused:
                self.flat[token] = compute()
            result = self.flat[token]
        elif self.gate.system == "CSR_2x2":
            result, reused = self.graph.get(key, source, (), compute)
        else:
            result, reused = compute(), False
        trace["verification"].append({"role": role, "reused": reused, "accepted": result,
                                      "consumed_revisions": dict(source)})
        return result

    def submit(self, trace, before_txn):
        action = trace["action"]
        snapshot = self.gate.acquire(trace, commit_keys(action))
        idempotent = existing_outcome(snapshot, action)
        if idempotent:
            return idempotent
        grant = value(snapshot, APPROVAL)
        clock = value(snapshot, CLOCK)
        time_valid = bool(grant and grant["valid_from"] <= clock < grant["expires_at"])
        if self.gate.system == "Native_Env":
            if not time_valid:
                return "rejected"
            before_txn()
            return receipt_outcome(self.gate.store(trace, {}, put_release(action)))

        current_policy = value(snapshot, POLICY)
        current_acl = value(snapshot, acl_key(action))
        if not current_policy["releases_enabled"] or action["principal"] not in current_acl["principals"]:
            trace["reason"] = "cheap_access_veto"
            return "rejected"
        if self.gate.system == "CSR_2x2":
            self.graph.refresh(snapshot)
        config = value(snapshot, CONFIG)
        artifact = value(snapshot, ARTIFACT)
        config_ok = self.predicate(
            trace, "config", (), revisions(snapshot, (CONFIG, POLICY)),
            lambda: type(config["replicas"]) is int and config["replicas"] > 0
            and type(config["cpu_limit"]) is int and config["cpu_limit"] > 0 and isinstance(config["egress"], list),
        )
        if not config_ok:
            trace["reason"] = "config_invalid"
            return "rejected"
        artifact_ok = self.predicate(
            trace, "artifact", (), revisions(snapshot, (ARTIFACT, POLICY)), lambda: bool(artifact["clean"]),
        )
        if not artifact_ok:
            trace["reason"] = "artifact_invalid"
            return "rejected"

        target = {key: part for key, part in action.items() if key != "request_id"}
        identity = tuple(sorted(target.items()))
        version_keys = {ARTIFACT, POLICY, acl_key(action)}
        if self.scope == "exact":
            version_keys.add(CONFIG)
        approval_keys = version_keys | {APPROVAL, CONFIG, CLOCK, REVOKED}
        if self.use == "single":
            approval_keys.add(SPENT)

        def approval_check():
            if not time_valid or grant["target"] != target or grant["contract"] != self.contract:
                return False
            if value(snapshot, REVOKED) or (self.use == "single" and value(snapshot, SPENT)):
                return False
            if any(snapshot[key]["rev"] != grant["versions"].get(key) for key in version_keys):
                return False
            if self.scope == "scoped":
                limits = grant["limits"]
                return (config["replicas"] <= limits["replicas"] and config["cpu_limit"] <= limits["cpu_limit"]
                        and not set(config["egress"]).difference(limits["egress"]))
            return True

        approval_ok = self.predicate(trace, "approval", identity, revisions(snapshot, approval_keys), approval_check)
        release_ok = approval_ok
        if self.gate.system == "CSR_2x2":
            release_ok, reused = self.graph.get(
                ("release_ready", identity), (),
                (("config", ()), ("artifact", ()), ("approval", identity)),
                lambda: config_ok and artifact_ok and approval_ok,
            )
            trace["verification"].append({"role": "release_ready", "reused": reused, "accepted": release_ok})
        if not release_ok:
            trace["reason"] = "approval_incompatible"
            trace["reapproval_requested"] = True
            return "rejected"

        writes = put_release(action)
        if self.use == "single":
            writes[SPENT] = {"request_id": action["request_id"], "grant": GRANT_ID}
        compares = dict(revisions(snapshot, approval_keys | {ledger_key(action)}))
        before_txn()
        return receipt_outcome(self.gate.store(trace, compares, writes))


class LegacyBackend:
    """Translate names only. The frozen controller still decides and writes its own ledger."""

    def __init__(self, gate, trace, approval):
        self.gate = gate
        self.backend = gate.backend
        self.trace = trace
        self.name_map = {
            "/release_ledger/" + trace["action"]["release_id"]: ledger_key(trace["action"]),
            "/single_use/" + approval["witness_id"]: SPENT,
            "/revoked/" + approval["witness_id"]: REVOKED,
        }

    def keys(self, keys):
        return {key: self.name_map.get(key, key) for key in keys}

    @property
    def revision(self):
        return self.backend.revision

    def tick(self):
        return self.backend.tick()

    def record(self, kind, **fields):
        self.backend.record(kind, operation=self.trace["attempt_id"], **fields)

    def read(self, keys, revision=None, *, purpose, request):
        mapping = self.keys(keys)
        cells = (self.gate.acquire(self.trace, mapping.values()) if purpose == "commit_snapshot"
                 else self.backend.read(mapping.values(), revision, purpose=purpose, request=self.trace["attempt_id"]))
        return {original: cells[stored] for original, stored in mapping.items()}

    def txn(self, compares, writes, *, purpose, request=None, lose_response=False):
        if purpose != "release" or lose_response != self.trace["lose_response"]:
            raise ValueError("Unexpected legacy transaction")
        compare_map, write_map = self.keys(compares), self.keys(writes)
        return self.gate.store(self.trace, {stored: compares[key] for key, stored in compare_map.items()},
                               {stored: writes[key] for key, stored in write_map.items()})


class LegacyRelease:
    def __init__(self, gate, contract, original_action):
        self.gate = gate
        self.contract = "A" if CONTRACTS[contract][0] == "exact" else "B"
        self.content = {}
        issuer = ReleaseController(gate.backend)
        self.approval = issuer.verifier.finish(issuer.verifier.start(
            "appr", dict(original_action, contract=self.contract), issuer.branch,
        ))
        if self.approval is None:
            raise ValueError("Legacy approval issuance failed for the common initial fixture")
        self.issuance = issuer.verifier.log

    def submit(self, trace, before_txn):
        backend = LegacyBackend(self.gate, trace, self.approval)
        controller = ReleaseController(backend)
        action = dict(trace["action"], contract=self.contract)
        controller.positive["appr"] = self.approval
        for role in ("cfg", "scan"):
            witness = self.content.get(role)
            reused = bool(witness) and controller.witness_matches(
                role, witness, action, controller.read(action, controller.witness_keys(role, action, witness), "reuse"),
            )
            if not reused:
                witness = controller.verifier.finish(controller.verifier.start(role, action, controller.branch))
            trace["verification"].append({"role": role, "reused": reused, "accepted": witness is not None})
            if witness is None:
                trace["legacy_verifier_log"] = controller.verifier.log
                return "rejected"
            self.content[role] = controller.positive[role] = witness

        result = controller.commit(action, lambda phase: before_txn() if phase == "before_txn" else None,
                                   lose_response=trace["lose_response"])
        trace["legacy_verifier_log"] = controller.verifier.log
        gate_view = trace["gate_snapshot"]["cells"]
        mapping = backend.keys(controller.witness_keys("appr", action, self.approval))
        if result == "rejected" and trace["txn_seq"] is None and not controller.witness_matches(
            "appr", self.approval, action, {original: gate_view[stored] for original, stored in mapping.items()}
        ):
            trace["reapproval_requested"] = True
            trace["reason"] = "legacy_approval_incompatible"
        return result
