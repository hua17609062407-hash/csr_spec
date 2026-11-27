"""Stage 1 release gate, witness retention, and version-scoped exclusions."""
from dataclasses import asdict, dataclass
import json

from ..contracts.schemas import Symbol, Transcript, canonical
from ..contracts.transcript_auditor import TranscriptAuditor, planner_input
from .verifier_runner import (
    POLICY, SCOPE, VERIFIERS, VerifierRunner, acl_key, authentic, can_authorize,
    config_key, inputs_for, references, scope_allows, target_for,
)


ROLES = ("cfg", "scan", "appr")
BUDGET = 5
MAX_SYNC = 1


def ledger_key(action):
    return "/release_ledger/" + action["release_id"]


def spent_key(witness):
    return "/single_use/" + witness["witness_id"]


def revoked_key(witness):
    return "/revoked/" + witness["witness_id"]


def planning_policy(payload):
    data = json.loads(payload)
    observations = [item["code"] for item in data["T"] if item["kind"] == "OBS"]
    return data["K_0"]["candidates"][0] if observations and observations[-1] == "OK" else None


def quiet(_phase):
    pass


@dataclass(frozen=True)
class Exclusion:
    principal: str
    candidate: str
    action_signature: str
    versions: dict


class ReleaseController:
    verifier_type = VerifierRunner

    def __init__(self, backend):
        self.backend = backend
        self.verifier = self.verifier_type(backend)
        self.branch = 1
        self.positive = {}
        self.exclusions = []
        self.history = []
        self.transcript = Transcript(BUDGET)
        self.context = None
        self.auditor = None

    def read(self, action, keys, purpose):
        return self.backend.read(keys, purpose=purpose, request=action["release_id"])

    def rollback(self, action):
        self.backend.record("rollback", request=action["release_id"], branch=self.branch)
        self.positive = {role: w for role, w in self.positive.items() if w["reuse_class"] != "SINGLE_USE"}
        self.branch += 1

    def witness_matches(self, role, witness, action, snapshot):
        if not authentic(witness) or tuple(VERIFIERS[role]) != (witness["verifier_id"], witness["predicate"]):
            return False
        scoped = role == "appr" and action["contract"] == "B"
        reuse = ("SCOPE_BOUND" if scoped else "SINGLE_USE") if role == "appr" else "CONTENT_PURE"
        if (witness["reuse_class"] != reuse or witness["bound_target"] != target_for(role, action)
                or witness["consumed_flag"] or snapshot[revoked_key(witness)]["rev"]):
            return False
        if reuse == "SINGLE_USE" and (
            witness["branch"] != self.branch or witness["request_id"] != action["request_id"]
            or snapshot[spent_key(witness)]["rev"]
        ):
            return False
        if set(witness["consumed_inputs"]) != inputs_for(role, action):
            return False
        if scoped:
            if witness["scope_predicate"] != SCOPE or not scope_allows(snapshot[config_key(action)]["value"]):
                return False
        elif witness["scope_predicate"] is not None:
            return False
        current = references({key: snapshot[key] for key in inputs_for(role, action)})
        return self.inputs_match(role, witness, action, current, scoped)

    def inputs_match(self, role, witness, action, current, scoped):
        return all(
            ref == current[key] or (scoped and key == config_key(action))
            for key, ref in witness["consumed_inputs"].items()
        )

    def witness_keys(self, role, action, witness):
        return inputs_for(role, action) | {revoked_key(witness), spent_key(witness)}

    def prepare(self, action, checkpoint=quiet):
        for role in ROLES:
            checkpoint(f"before_{role}")
            if role == "scan":
                authorization = self.read(action, {POLICY, acl_key(action)}, "cheap_veto")
                if not can_authorize(authorization, action):
                    return False
            witness = self.positive.get(role)
            if witness:
                snapshot = self.read(action, self.witness_keys(role, action, witness), "reuse")
                if self.witness_matches(role, witness, action, snapshot):
                    self.backend.record("reuse", request=action["release_id"], role=role,
                                        witness_id=witness["witness_id"], action=action, branch=self.branch)
                    continue
                del self.positive[role]
            pin = self.verifier.start(role, action, self.branch)
            checkpoint(f"pinned_{role}")
            witness = self.verifier.finish(pin)
            if witness is None:
                return False
            self.positive[role] = witness
        return True

    def gate_compares(self, action, snapshot, witnesses):
        keys = {ledger_key(action)}
        for role, witness in witnesses.items():
            keys.update(inputs_for(role, action))
            keys.add(revoked_key(witness))
            if witness["reuse_class"] == "SINGLE_USE":
                keys.add(spent_key(witness))
        return {key: snapshot[key]["rev"] for key in sorted(keys)}

    def commit(self, action, checkpoint=quiet, *, lose_response=False):
        keys = {ledger_key(action), acl_key(action), POLICY}
        for role, witness in self.positive.items():
            keys.update(self.witness_keys(role, action, witness))
        snapshot = self.read(action, keys, "commit_snapshot")
        existing = snapshot[ledger_key(action)]["value"]
        if existing is not None:
            result = "already_committed" if existing["action"] == action else "conflict"
            self.backend.record("idempotency", request=action["release_id"], action=action, result=result)
            return result
        if set(self.positive) != set(ROLES) or not can_authorize(snapshot, action):
            return "rejected"
        if any(not self.witness_matches(role, self.positive[role], action, snapshot) for role in ROLES):
            return "rejected"
        compares = self.gate_compares(action, snapshot, self.positive)
        record = {"action": action, "branch": self.branch, "witnesses": self.positive}
        writes = {ledger_key(action): record}
        for witness in self.positive.values():
            if witness["reuse_class"] == "SINGLE_USE":
                writes[spent_key(witness)] = {
                    "release_id": action["release_id"], "request_id": action["request_id"]
                }
        checkpoint("before_txn")
        result = self.backend.txn(compares, writes, purpose="release", request=action["release_id"],
                                  lose_response=lose_response)
        if result is None:
            return "response_lost"
        return "committed" if result else "rejected"

    def attempt(self, action, checkpoint=quiet, *, lose_response=False):
        if not self.prepare(action, checkpoint):
            return "rejected"
        checkpoint("before_gate")
        return self.commit(action, checkpoint, lose_response=lose_response)

    def observe(self, action, code, slot="NONE", diff_fields=(), *, retry=False):
        if self.context is None:
            self.context = {"release_id": action["release_id"], "candidates": ["retry_release"]}
            self.auditor = TranscriptAuditor(self.context, BUDGET, self.backend.record)
        symbol = Symbol.observation(code, slot, diff_fields)
        self.transcript = self.transcript.append(symbol)
        if retry:
            self.transcript = self.transcript.append(Symbol("RETRY"))
        payload = planner_input(self.context, self.transcript)
        return self.auditor.invoke(planning_policy, payload, self.transcript)

    def close_transcript(self):
        if self.auditor is not None:
            self.transcript = self.transcript.close()
            self.backend.record("transcript_end", symbols=[asdict(symbol) for symbol in self.transcript.symbols])

    def deterministic_candidates(self, action, snapshot):
        candidate = "retry_release"
        versions = {key: value["rev"] for key, value in snapshot.items()}
        signature = canonical(action).decode()
        principal = action["principal"]
        self.exclusions = [
            item for item in self.exclusions
            if (item.principal, item.action_signature) != (principal, signature) or item.versions == versions
        ]
        if not can_authorize(snapshot, action):
            item = Exclusion(principal, candidate, signature, versions)
            if item not in self.exclusions:
                self.exclusions.append(item)
            return ()
        return (candidate,)

    def sync_limit(self):
        return MAX_SYNC

    def run_with_sync(self, action, checkpoint=quiet):
        keys = {POLICY, acl_key(action)}
        snapshot = self.read(action, keys, "candidate_check")
        candidates = self.deterministic_candidates(action, snapshot)
        if not candidates:
            self.observe(action, "DENY")
            checkpoint("all_pruned")
            for _ in range(self.sync_limit()):
                snapshot = self.read(action, keys, "sync")
                candidates = self.deterministic_candidates(action, snapshot)
                selection = self.observe(action, "OK" if candidates else "DENY", retry=bool(candidates))
                if selection in candidates:
                    return self.attempt(action)
        if not candidates:
            return "abandon"
        return self.attempt(action)

    def observe_transient(self, action, code):
        symbol = Symbol.observation(code)
        self.history.append(symbol)
        self.observe(action, symbol.code, retry=True)
