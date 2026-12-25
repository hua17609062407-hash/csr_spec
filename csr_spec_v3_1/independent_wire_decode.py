"""Independent decoder for isolated point-compare etcd HTTP JSON transactions."""

from base64 import b64decode
from dataclasses import dataclass
import json
import operator


def parse(raw):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"Duplicate JSON member: {key}")
            result[key] = value
        return result

    return json.loads(raw, object_pairs_hook=unique)


def octets(encoded):
    return b64decode(encoded, validate=True)


def key(encoded, prefix):
    absolute = octets(encoded).decode("utf-8")
    if not absolute.startswith(prefix) or absolute == prefix:
        raise ValueError("Key is outside the experiment namespace")
    return "/" + absolute[len(prefix):]


@dataclass(frozen=True)
class Transaction:
    compares: tuple
    then: dict
    otherwise: dict


def transaction(raw, prefix):
    value = parse(raw)
    comparisons = []
    for clause in value.get("compare", []):
        if clause.get("range_end"):
            raise ValueError("Expected a point comparison")
        field = {"MOD": "mod_revision", "CREATE": "create_revision"}[clause["target"]]
        revision = int(clause.get(field, 0))
        if revision < 0:
            raise ValueError("Negative comparison revision")
        comparisons.append((key(clause["key"], prefix), field, clause.get("result", "EQUAL"), revision))

    def branch(operations):
        result = {}
        for operation in operations:
            if set(operation) != {"request_put"}:
                raise ValueError("Only isolated Put operations are expected")
            put = operation["request_put"]
            if set(put) != {"key", "value"}:
                raise ValueError("Unexpected Put fields")
            name = key(put["key"], prefix)
            if name in result:
                raise ValueError("Repeated write key")
            result[name] = parse(octets(put["value"]))
        return result

    return Transaction(tuple(comparisons), branch(value.get("success", [])), branch(value.get("failure", [])))


def holds(plan, state):
    predicates = {"EQUAL": operator.eq, "NOT_EQUAL": operator.ne, "GREATER": operator.gt, "LESS": operator.lt}
    for name, field, relation, expected in plan.compares:
        entry = state.get(name, {})
        actual = entry.get("rev", 0) if field == "mod_revision" else entry.get("create", 0)
        if not predicates[relation](actual, expected):
            return False
    return True


def txn_response(raw):
    doc = parse(raw)
    accepted = doc.get("succeeded", False)
    if type(accepted) is not bool:
        raise ValueError("Invalid CAS status")
    responses = doc.get("responses", [])
    if any(set(item) != {"response_put"} for item in responses):
        raise ValueError("Unexpected release response operation")
    return accepted, int(doc["header"]["revision"]), len(responses)


def range_response(raw, prefix):
    doc = parse(raw)
    if doc.get("more", False):
        raise ValueError("Truncated namespace read")
    cells = {}
    for entry in doc.get("kvs", []):
        name = key(entry["key"], prefix)
        if name in cells:
            raise ValueError("Duplicate range key")
        cells[name] = {"rev": int(entry["mod_revision"]), "create": int(entry["create_revision"]),
                       "value": parse(octets(entry["value"]))}
    return int(doc["header"]["revision"]), cells
