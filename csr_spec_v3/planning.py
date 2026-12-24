"""Generate and capture comparable, complete etcd transactions."""

from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import dataclass
from functools import lru_cache
from unittest.mock import patch

from csr_spec_exp.backends.real_etcd_client import RealEtcd
from csr_spec_v2 import gate
from csr_spec_v2.compiler import compile_contract
from csr_spec_v2.expressions import get
from csr_spec_v2.receipts import authenticate
from csr_spec_v2.week4_duel.handwritten import Handwritten
from csr_spec_v2.week5_witness.run import first_satisfying
from csr_spec_v2.witness import winning
from csr_spec_v2_1.witness_bounded import bounded_minimal
from csr_spec_v2_1.witness_experiments import warn_first

from . import independent_spec_v3 as oracle
from .common import ENDPOINT, canonical, require

O0 = "O0_auth_only"
O1 = "O1_snapshot_audit"
O2 = "O2_commit_per_group"
O3_STATIC = "O3_static_fields"
O3_WITNESS = "O3_witness_aware"
FULL = "Full_ReadSet"
AUTH = "Auth_Only_Witness"
CSR = "CSR_Spec_AuthExport"
HAND = "Handwritten_Correct"
MIN = "Minimal_Witness"
FIRST = "First_Satisfying"
WARN = "First_Satisfying_WarnFirst"
BOUNDED = "Bounded_Minimal_cap256"
SELECTOR = ContextVar("v3_witness_selector")
MODELED = "/csr-spec-stage3/v3-model/"


def dispatch(tree, evaluate, mandatory):
    return SELECTOR.get(winning)(tree, evaluate, mandatory)


@contextmanager
def selected_witnesses():
    with patch.object(gate, "winning", dispatch):
        yield


class Capture(RealEtcd):
    """Use the production transaction serializer with either a live or finite snapshot."""

    namespace = MODELED

    def __init__(self):
        self.events = []
        self._sequence = 0

    def begin(self, cells, revision):
        self.cells = cells
        self.snapshot_revision = revision
        self.events.clear()
        self.body = None

    def read(self, keys, *, purpose, request):
        self.events.append({"read_revision": self.snapshot_revision})
        return {key: self.cells.get(key, {"rev": 0, "value": None}) for key in keys}

    def _request(self, path, body=None):
        require(path == "/v3/kv/txn" and self.body is None, "Unexpected serializer call")
        self.body = body
        return {"succeeded": True, "header": {"revision": str(self.snapshot_revision)}}


class Live(RealEtcd):
    def __init__(self, namespace):
        super().__init__(ENDPOINT, namespace, timeout=10)
        require(self.server_version == "3.5.5", "Unexpected live etcd version")

    def seed(self, values):
        require(self.txn(dict.fromkeys(values, 0), values, purpose="initialize"), "Namespace was not fresh")
        self.events.clear()

    def change(self, values):
        if values:
            require(self.txn({}, values, purpose="controlled_update"), "Controlled state write failed")
            self.events.clear()

    def delete_control(self, key):
        require(key.startswith(("/single_use/", "/revoked/", "/release_ledger/")), "Expected isolated experimental control key")
        return self._request("/v3/kv/deleterange", {"key": self._key(key)})


def pack_state(snapshot):
    return {key: {"modrev": value["rev"], "value": value["value"]} for key, value in snapshot.items()}


def unpack_state(snapshot):
    return {key: {"rev": value["modrev"], "value": value["value"]} for key, value in snapshot.items()}


@lru_cache(maxsize=256)
def compiled(declaration):
    import json

    return compile_contract(json.loads(declaration))


def direct_fields(case, mode):
    if mode == O2 and "receipt_fields" in case.exports:
        return case.exports["receipt_fields"]
    if mode == O2 and "provenance_ref" in case.exports:
        return {"provenance_ref": "state.provenance.ref"}
    return {}


def input_args(case):
    return {"grant_id": case.grant, "guarantees": (), "evidence_key": case.evidence_key}


def expected(case, mode, S, T, revision, request=None):
    return oracle.reference(case.contract, case.exports, mode, pack_state(T), request or case.request,
                            input_args(case), pack_state(S), revision)


def alias_state(spec, case, request, cells):
    frame = {"request": request, "grant": {"id": case.grant}}
    observed = {alias: cells.get(template.render(frame), {"rev": 0, "value": None})
                for alias, template in spec.states.items()}
    frame["state"] = {alias: cell["value"] for alias, cell in observed.items()}
    return frame, observed


def manual_kargo_basis(model, value):
    """Mirror Kargo's approval, direct, and upstream precedence in the manual arm."""
    stage = value("/kargo/stage")
    freight = value("/kargo/freight")
    for source in stage["requested"]:
        if source["origin"] != freight["origin"]:
            continue
        if stage["name"] in value("/kargo/approved")["approved_stages"]:
            return {"kind": "approval", "stages": [stage["name"]]}
        if source["direct"]:
            return {"kind": "direct", "stages": []}
        satisfied = []
        for upstream in source["stages"]:
            index = model["upstreams"].index(upstream)
            observed = value(f"/kargo/upstream/u{index}")
            if upstream in observed["verified_stages"] and (
                    not source["required_soak_ns"] or
                    (observed["current_since"] is None and observed["longest_completed_ns"] >= source["required_soak_ns"])):
                satisfied.append(upstream)
        if source["strategy"] == "All" and len(satisfied) == len(source["stages"]):
            return {"kind": "verified", "stages": satisfied}
        if source["strategy"] == "OneOf" and satisfied:
            return {"kind": "verified", "stages": satisfied[:1]}
    return None


@dataclass
class Export:
    fields: dict
    keys: set


def output(case, spec, mode, request, snapshot, rev, manual=False, protect=True):
    if mode == O0:
        return Export({}, set())

    def value(key):
        return snapshot.get(key, {}).get("value") or {}

    fields = {}
    dependencies = set()
    if "warn_flags" in case.exports:
        group_deps = {}
        flags = {}
        for name, rule in case.exports["warn_flags"].items():
            if rule["op"] == "any_verified":
                flags[name] = any(value(key).get("verified") is True for key in rule["keys"])
                group_deps[name] = set(rule["keys"])
            else:
                flags[name] = value(rule["key"]).get("no_match_mode") != "warn"
                group_deps[name] = {rule["key"]}
        if mode.startswith("O3_"):
            warning = any(not ok for ok in flags.values())
            fields["has_any_warning"] = warning
        else:
            fields["warn_flags"] = flags
        candidates = [keys for name, keys in group_deps.items() if not flags[name]]
        if mode == O3_WITNESS and candidates:
            # Selection overlaps existing required keys when possible in Engine.select.
            dependencies = candidates
        else:
            dependencies.update(*(group_deps.values()))
    if "promotion_basis" in case.exports:
        if manual:
            basis = manual_kargo_basis(case.model, value)
        else:
            frame, observed = alias_state(spec, case, request, snapshot)
            basis = next((rule["basis"] for rule in case.exports["promotion_basis"]
                          if all(spec.predicates[p].test(frame, observed) for p in rule["when"])), None)
        fields["promotion_basis"] = basis
        for alias, template in spec.states.items():
            if alias != "provenance":
                dependencies.add(template.render({"request": request, "grant": {"id": case.grant}}))
    if "receipt_fields" in case.exports:
        frame, _ = alias_state(spec, case, request, snapshot)
        frame["evidence"] = authenticate(frame["state"].get("receipt"), case.evidence_key)
        if frame["evidence"] is not None:
            fields.update({name: get(frame, tuple(path.split("."))) for name, path in case.exports["receipt_fields"].items()
                           if path.startswith("evidence.")})
        dependencies.add(f"/verification_receipts/{request['request_id']}")
    if "provenance_ref" in case.exports:
        rule = case.exports["provenance_ref"]
        fields["provenance_ref"] = value(rule["key"]).get(rule["field"])
        dependencies.add(rule["key"])
    if mode == O1:
        return Export({"observed": fields, "observed_at_revision": rev}, set())
    return Export(fields, dependencies if protect else set())


class Engine:
    def __init__(self, case, mode, arm, strategy=MIN):
        self.case, self.mode, self.arm, self.strategy = case, mode, arm, strategy
        fields = direct_fields(case, mode) if arm != AUTH else {}
        if arm == HAND:
            fields = {name: path for name, path in fields.items() if path.startswith("evidence.")}
        self.contract = case.contract | {"ledger_fields": fields}
        self.spec = compiled(canonical(self.contract))
        self.capture = Capture()
        self.runner = (Handwritten(self.spec, case.model, case.evidence_key) if arm == HAND
                       else gate.CommitGate(self.spec, evidence_key=case.evidence_key))

    def select(self, tree, evaluate, mandatory):
        def choose(extra):
            guarded = mandatory | extra
            if self.strategy in (FIRST, WARN):
                branch = warn_first(tree) if self.strategy == WARN else tree
                support = first_satisfying(branch, evaluate)
                return (support | extra if support is not None else None), {"children": []}, False
            if self.strategy == BOUNDED:
                selection = bounded_minimal(tree, evaluate, guarded, max_candidates=256)
                return (selection.compared_keys - mandatory if selection.compared_keys is not None else None,
                        {"children": []}, selection.fallback_triggered)
            support, proof = winning(tree, evaluate, guarded)
            return (support | extra if support is not None else None), proof, False

        options = self.export.keys
        if isinstance(options, list):
            candidates = [(extra, choose(extra)) for extra in options]
            candidates = [(extra, answer) for extra, answer in candidates if answer[0] is not None]
            if candidates:
                _, result = min(candidates, key=lambda candidate: (
                    len(candidate[1][0] | mandatory), len(candidate[0]), sorted(candidate[0])))
            else:
                result = choose(set())
        else:
            result = choose(options)
        support, proof, self.fallback = result
        return support, proof

    def plan(self, snapshot, revision, request=None):
        case = self.case
        request = request or case.request
        self.capture.begin(snapshot, revision)
        self.fallback = False
        self.export = output(case, self.spec, self.mode, request, snapshot, revision,
                             manual=self.arm == HAND, protect=self.arm != AUTH)
        token = SELECTOR.set(self.select)
        try:
            result = self.runner.execute(lambda: self.capture, request, case.grant, guarantees=())
        finally:
            SELECTOR.reset(token)
        if self.capture.body is None:
            return result, None, self.fallback
        _, branches, _ = oracle.unpack_wire(self.capture.body, MODELED)
        locks = result["compares"]
        writes = branches["success"]
        ledger = self.spec.ledger.render({"request": request, "grant": {"id": case.grant}})
        writes[ledger] |= self.export.fields
        if self.arm == FULL:
            locks = {key: snapshot.get(key, {}).get("rev", 0)
                     for key in set(result["gate_snapshot"]["cells"]) | set(case.values)}
        if self.arm == HAND:
            extra = self.export.keys
            if isinstance(extra, list):
                extra = min(extra, key=lambda option: (len(set(locks) | option), len(option), sorted(option)))
            locks = locks | {key: snapshot.get(key, {}).get("rev", 0) for key in extra}
        self.capture.body = None
        self.capture.txn(locks, writes, purpose="release")
        return result | {"compares": locks, "ledger_value": writes[ledger]}, self.capture.body, self.fallback


def physical_body(body, store):
    from base64 import b64decode

    def encode_key(entry):
        physical = b64decode(entry["key"], validate=True).decode()
        require(physical.startswith(MODELED), "Unexpected modeled namespace")
        return entry | {"key": store._key("/" + physical[len(MODELED):])}

    return {"compare": [encode_key(clause) for clause in body["compare"]],
            **{branch: [{"request_put": encode_key(operation["request_put"])}
                        for operation in body[branch]] for branch in ("success", "failure")}}


def submit(body, store):
    request = physical_body(body, store)
    response = store._request("/v3/kv/txn", request)
    return request, bool(response.get("succeeded")), int(response["header"]["revision"])
