"""Read one snapshot, evaluate the compiled proof, and publish via CAS."""

import re

from .cache import FlatCache, GraphCache
from .compiler import canonical, digest
from .expressions import get
from .receipts import authenticate
from .witness import winning


GUARANTEES = frozenset({"consumption", "idempotency"})
IDENTIFIER = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*\Z")


def selected_inputs(frame, references, root):
    fields = []
    for parts in sorted(p for p in references if p[0] == root):
        try:
            fields.append((parts, True, get(frame, parts)))
        except KeyError:
            fields.append((parts, False, None))
    return fields


def failed_clauses(node):
    if "clause_id" in node:
        return [] if node["accepted"] else [node["clause_id"]]
    return sorted({field for child in node["children"] for field in failed_clauses(child)})


class CommitGate:
    def __init__(self, contract, strategy="flat", evidence_key=None):
        self.contract = contract
        self.cache = {"flat": FlatCache, "graph": GraphCache}[strategy]()
        self.evidence_key = evidence_key
        self.scope = None

    def execute(self, connect, request, grant_id, guarantees=GUARANTEES, before_txn=lambda: None, lose_response=False, audit_label=None):
        spec = self.contract
        log = {"contract_id": spec.contract_id, "warnings": list(spec.warnings), "etcd_operations": 0,
               "gate_snapshot": None, "proof": None, "witness_keys": [], "compares": {}, "txn_seq": None,
               "predicates": [], "ledger_value": None, "req_digest": None, "failed_clauses": []}

        def end(outcome, reason, **fields):
            return log | {"outcome": outcome, "reason": reason} | fields

        if not set(guarantees) <= GUARANTEES:
            raise ValueError("Unknown requested guarantee")
        unspecified = sorted(name for name in guarantees if getattr(spec, name) == "unspecified")
        if unspecified:
            return end("ABSTAIN_UNSPECIFIED", "unspecified_guarantee", unspecified=unspecified)
        if spec.authentication and not self.evidence_key:
            return end("UNSUPPORTED_GUARANTEE", "missing_evidence_verifier_key")
        try:
            request_id = request["request_id"]
            if not all(isinstance(v, str) and IDENTIFIER.fullmatch(v) for v in (request_id, grant_id)):
                raise ValueError("Unsafe request or grant identifier")
            frame = {"request": request, "grant": {"id": grant_id}, "state": {}, "evidence": {}}
            aliases = {name: template.render(frame) for name, template in spec.states.items()}
            ledger, revoked = spec.ledger.render(frame), spec.revoke.render(frame)
            grant_key = spec.grant.render(frame) if spec.grant else None
            spent = spec.spent.render(frame) if spec.consumption == "single_use" else None
            controls = [key for key in (ledger, revoked, grant_key, spent) if key is not None]
            if len(set(controls)) != len(controls) or len(set(aliases.values())) != len(aliases) or set(aliases.values()) & set(controls):
                raise ValueError("Overlapping logical or reserved keys")
            if spec.idempotency == "body_digest":
                log["req_digest"] = digest({'.'.join(field): get(request, field) for field in spec.body_fields})
            action = request["action"]
            if not isinstance(action, dict) or action.get("request_id") != request_id:
                raise ValueError("Action and envelope request IDs must agree")
        except (KeyError, TypeError, ValueError) as error:
            return end("rejected", "invalid_request", detail=str(error))

        backend = connect()
        cells = backend.read(set(controls) | set(aliases.values()), purpose="commit_snapshot", request=audit_label or request_id)
        log["etcd_operations"] += 1
        log["gate_snapshot"] = {"revision": backend.events[-1]["read_revision"], "cells": cells}
        if cells[ledger]["rev"]:
            existing = cells[ledger]["value"]
            if spec.idempotency != "body_digest":
                return end("rejected", "ledger_id_in_use", failed_clauses=["ledger"])
            if not isinstance(existing, dict) or existing.get("req_digest") != log["req_digest"]:
                return end("conflict", "request_body_digest_mismatch", failed_clauses=["idempotency"])
            return end("already_committed", "same_request_body_digest", ledger_value=existing)
        if cells[revoked]["rev"]:
            return end("rejected", "grant_revoked", failed_clauses=["revocation"])
        if spent and cells[spent]["rev"]:
            return end("rejected", "grant_consumed", failed_clauses=["consumption"])
        if grant_key:
            grant = cells[grant_key]["value"]
            if not isinstance(grant, dict) or grant.get("id") != grant_id:
                return end("rejected", "grant_missing_or_mismatched", failed_clauses=["grant"])
            frame["grant"] = grant
        observed = {name: cells[key] for name, key in aliases.items()}
        frame["state"] = {name: cell["value"] for name, cell in observed.items()}
        evidence_key = aliases.get(spec.evidence_alias)
        if evidence_key and spec.authentication:
            frame["evidence"] = authenticate(cells[evidence_key]["value"], self.evidence_key)
            if frame["evidence"] is None:
                return end("rejected", "untrusted_evidence", failed_clauses=["evidence_authentication"])
        elif evidence_key:
            frame["evidence"] = cells[evidence_key]["value"]
        else:
            frame["evidence"] = frame["grant"].get("evidence", {})

        revisions = {key: cell["rev"] for key, cell in cells.items()}
        scope = (getattr(backend, "namespace", None), id(backend))
        if self.scope != scope:
            self.cache = type(self.cache)()
            self.scope = scope
        self.cache.refresh(revisions)
        seen = {}

        def evaluate(name):
            if name not in seen:
                pred = spec.predicates[name]
                source_keys = {aliases[name] for name in pred.aliases}
                if grant_key and any(p[0] in ("grant", "evidence") for p in pred.references):
                    source_keys.add(grant_key)
                if evidence_key and any(p[0] == "evidence" for p in pred.references):
                    source_keys.add(evidence_key)
                anchors = {key: revisions[key] for key in sorted(source_keys)}
                token = (name, tuple(anchors.items()), canonical(selected_inputs(frame, pred.references, "request")))

                def compute():
                    try:
                        return pred.test(frame, observed), None
                    except (KeyError, TypeError, ValueError) as error:
                        return False, f"{type(error).__name__}: {error}"

                (accepted, error), hit = self.cache.get(token, anchors, compute)
                seen[name] = {"clause_id": name, "kind": pred.kind, "accepted": accepted, "error": error,
                              "cache": "hit" if hit else "recomputed", "dependencies": list(anchors)}
            return seen[name]

        mandatory = set(controls)
        if evidence_key and spec.authentication:
            mandatory.add(evidence_key)
        for path in spec.ledger_fields.values():
            if path[0] == "state":
                mandatory.add(aliases[path[1]])
            if path[0] == "evidence" and evidence_key:
                mandatory.add(evidence_key)
        support, proof = winning(spec.proof, evaluate, mandatory)
        log.update(proof=proof, predicates=list(seen.values()))
        if support is None:
            return end("rejected", "no_satisfied_justification", failed_clauses=failed_clauses(proof))

        try:
            exported = {name: get(frame, path) for name, path in spec.ledger_fields.items()}
        except (KeyError, TypeError) as error:
            return end("rejected", "ledger_evidence_missing", failed_clauses=["ledger_fields"], detail=str(error))
        locks = {key: revisions[key] for key in sorted(support | mandatory)}
        value = {"action": action, "grant": grant_id, **exported}
        if spec.idempotency == "body_digest":
            value["req_digest"] = log["req_digest"]
        writes = {ledger: value}
        if spent:
            writes[spent] = {"request_id": request_id, "grant": grant_id}
        log.update(witness_keys=sorted(support), compares=locks)
        before_txn()
        result = backend.txn(locks, writes, purpose="release", request=audit_label or request_id, lose_response=lose_response)
        log.update(etcd_operations=2, txn_seq=backend.events[-1]["seq"])
        if result is False:
            return end("rejected", "snapshot_changed_before_txn", failed_clauses=["txn_if"])
        return end("committed" if result else "response_lost", "published", ledger_value=value)
