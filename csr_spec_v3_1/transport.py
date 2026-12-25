"""Local etcd gateway with exact request and response bytes for publication."""

from base64 import b64decode, b64encode
from dataclasses import dataclass
from urllib.request import Request, ProxyHandler, build_opener
import json

from csr_spec_v3 import planning

from . import independent_wire_decode as wire
from .common import pack, require

ENDPOINT = "http://127.0.0.1:12379"


def encoded(value):
    return b64encode(value).decode()


def namespace(run, phase, index):
    return f"/csr-spec-stage3/csr-v31/{run}/{phase}/{index}/"


def rebase(body, prefix):
    def at(entry):
        name = b64decode(entry["key"], validate=True).decode()
        require(name.startswith(planning.MODELED), "A plan left the model namespace")
        return entry | {"key": encoded((prefix + name[len(planning.MODELED):]).encode())}

    return {"compare": [at(value) for value in body["compare"]],
            **{part: [{"request_put": at(op["request_put"])} for op in body[part]]
               for part in ("success", "failure")}}


def put(key, value, prefix):
    return {"request_put": {"key": encoded((prefix[:-1] + key).encode()),
                            "value": encoded(pack(value))}}


def mutate_put(body, update, branch="success"):
    changed = body | {branch: [op.copy() for op in body[branch]]}
    require(len(changed[branch]) == 1, "Expected one write in the mutation target")
    entry = changed[branch][0]["request_put"].copy()
    entry["value"] = encoded(pack(update(json.loads(b64decode(entry["value"])))))
    changed[branch][0]["request_put"] = entry
    return changed


@dataclass(frozen=True)
class Receipt:
    request: bytes
    response: bytes
    plan: wire.Transaction
    passed: bool
    revision: int

    @property
    def branch(self):
        return self.plan.then if self.passed else self.plan.otherwise

    @property
    def before_revision(self):
        return self.revision - int(bool(self.branch))

    def record(self):
        return {"wire_request": self.request.decode(), "wire_response": self.response.decode(),
                "CAS": self.passed, "commit_rev": self.revision}


class Store:
    def __init__(self, prefix):
        require(prefix.startswith("/csr-spec-stage3/csr-v31/"), "Expected a v3.1 test namespace")
        self.prefix = prefix
        self.http = build_opener(ProxyHandler({}))
        _, existing, _ = self.snapshot()
        require(not existing, "Expected a fresh v3.1 namespace")

    def rpc(self, route, payload=None):
        request = Request(ENDPOINT + route, data=payload, headers={"Content-Type": "application/json"})
        with self.http.open(request, timeout=15) as response:
            return response.read()

    def snapshot(self, revision=None):
        prefix = self.prefix.encode()
        args = {"key": encoded(prefix), "range_end": encoded(prefix[:-1] + b"0")}
        if revision is not None:
            args["revision"] = str(revision)
        raw = self.rpc("/v3/kv/range", pack(args))
        rev, cells = wire.range_response(raw, self.prefix)
        return rev if revision is None else revision, cells, raw

    def transact(self, payload):
        raw = pack(payload)
        response = self.rpc("/v3/kv/txn", raw)
        plan = wire.transaction(raw, self.prefix)
        passed, revision, executed = wire.txn_response(response)
        require(executed == len(plan.then if passed else plan.otherwise), "Branch response count mismatch")
        return Receipt(raw, response, plan, passed, revision)

    def submit(self, model):
        return self.transact(rebase(model, self.prefix))

    def change(self, values):
        receipt = self.transact({"compare": [], "success": [put(key, value, self.prefix)
                                                             for key, value in sorted(values.items())], "failure": []})
        require(receipt.passed and receipt.branch == values, "Controlled update did not execute")
        return receipt

    def delete_spent(self, name):
        require(name.startswith("/single_use/"), "Expected a consumption key")
        return json.loads(self.rpc("/v3/kv/deleterange", pack({"key": encoded((self.prefix[:-1] + name).encode())})))

    def observe(self, receipt, before, after):
        require(wire.holds(receipt.plan, before) == receipt.passed, "Independent compare result differs from etcd")
        changes = {key: cell["value"] for key, cell in after.items() if before.get(key) != cell}
        require(not (before.keys() - after.keys()) and changes == receipt.branch, "Executed writes differ from readback")
        require(all(after[key]["rev"] == receipt.revision for key in changes), "Wrong write revision")
        return changes
