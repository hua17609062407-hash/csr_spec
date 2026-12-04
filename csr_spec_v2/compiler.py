"""Compile JSON/YAML declarations into a typed snapshot and proof program."""

from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re

from jsonschema import Draft202012Validator

from .expressions import CONSTRAINTS, ROOTS, compile_expr, get, path
from .static import key_template, observable


SCHEMA = Path(__file__).with_name("schema.json")
SHA256 = re.compile(r"(?:sha256:)?[0-9a-f]{64}\Z")


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def digest(value):
    return sha256(canonical(value)).hexdigest()


def reference(text):
    parts = path(text)
    if parts[0] not in ROOTS or parts[0] == "value":
        raise ValueError(f"Invalid external field reference: {text}")
    return parts


def read_definition(file):
    file = Path(file)
    data = file.read_text(encoding="utf-8")
    if file.suffix == ".json":
        def unique(items):
            out = dict(items)
            if len(out) != len(items):
                raise ValueError("Duplicate JSON key in contract")
            return out
        return json.loads(data, object_pairs_hook=unique)

    import yaml

    class UniqueLoader(yaml.SafeLoader):
        def construct_mapping(self, node, deep=False):
            if len(node.value) != len(set(self.construct_object(key) for key, _ in node.value)):
                raise ValueError("Duplicate YAML key in contract")
            return super().construct_mapping(node, deep)

    return yaml.load(data, Loader=UniqueLoader)


@dataclass(frozen=True)
class Predicate:
    name: str
    kind: str
    aliases: frozenset
    references: frozenset
    test: object


@dataclass(frozen=True)
class Contract:
    contract_id: str
    states: dict
    predicates: dict
    proof: tuple
    warnings: tuple
    grant: object
    revoke: object
    spent: object
    ledger: object
    consumption: str
    idempotency: str
    body_fields: tuple
    evidence_alias: object
    authentication: object
    ledger_fields: dict


def compile_predicate(name, item):
    ref = item.get("state_ref")
    kind = item["kind"]
    refs = set()
    if kind == "runtime_predicate":
        compute, used = compile_expr(item["expr"])
        refs.update(used)
        if not ref and any(p[0] == "value" for p in refs):
            raise ValueError(f"{name} uses value without a state_ref")

        def test(frame, _observed):
            return compute(frame)

    elif kind == "issuance_revision":
        pinned = reference(item["pinned_from"])
        refs.add(pinned)

        def test(frame, observed):
            revision = get(frame, pinned)
            return type(revision) is int and observed[ref]["rev"] == revision

    elif kind == "content_identity":
        expected = reference(item["expected_from"])
        refs.add(expected)
        subfield = path(item["value_field"]) if "value_field" in item else ()

        def test(frame, _observed):
            value = get(frame["value"], subfield)
            match = get(frame, expected)
            if value is None or not isinstance(match, str) or not SHA256.fullmatch(match):
                return False
            if item.get("digest_representation", "canonical_json") == "sha256":
                return isinstance(value, str) and SHA256.fullmatch(value) is not None and value.removeprefix("sha256:") == match.removeprefix("sha256:")
            return digest(value) == match.removeprefix("sha256:")

    else:
        limits = [(path(rule["field"]), CONSTRAINTS[rule["op"]], reference(rule["limit_from"])) for rule in item["constraints"]]
        refs.update(limit for _, _, limit in limits)

        def test(frame, _observed):
            return all(compare(get(frame["value"], parts), get(frame, limit)) for parts, compare, limit in limits)

    aliases = {ref} if ref else set()
    for parts in refs:
        if parts[0] == "state":
            if len(parts) < 2:
                raise ValueError("A predicate must reference a specific state alias")
            aliases.add(parts[1])

    def evaluate(frame, observed):
        return test(frame | {"value": observed[ref]["value"] if ref else None}, observed)

    return Predicate(name, kind, frozenset(aliases), frozenset(refs), evaluate)


def compile_contract(declaration):
    Draft202012Validator(json.loads(SCHEMA.read_bytes())).validate(declaration)
    selected = set()

    def proof(tree):
        mode, value = next(iter(tree.items()))
        if mode == "ref":
            if value not in declaration["predicates"]:
                raise ValueError(f"Unknown predicate: {value}")
            selected.add(value)
            return mode, value
        return mode, tuple(map(proof, value))

    tree = proof(declaration["justification"])
    predicates = {name: compile_predicate(name, item) for name, item in declaration["predicates"].items()}
    used = set().union(*(predicates[name].aliases for name in selected))
    all_declared_refs = set().union(*(pred.aliases for pred in predicates.values()))
    alias = declaration.get("evidence_from")
    auth = declaration.get("evidence_authentication")
    if auth and not alias:
        raise ValueError("Evidence authentication requires a state alias")
    ledger_fields = {}
    for key, value in declaration.get("ledger_fields", {}).items():
        if key in {"action", "grant", "req_digest"}:
            raise ValueError(f"Reserved ledger field: {key}")
        parts = reference(value)
        if parts[0] == "state":
            if len(parts) < 2:
                raise ValueError("A ledger field must name a state alias")
            used.add(parts[1])
        ledger_fields[key] = parts
    if alias:
        used.add(alias)
    all_refs = used | all_declared_refs
    all_warnings = observable(declaration["state_keys"], all_refs)
    warnings = tuple(w for w in all_warnings if w["state_ref"] in used)
    states = {name: key_template(declaration["state_keys"][name]["etcd_key"]) for name in sorted(used)}
    gram = declaration.get("grant_key_template", "/approval/{grant.id}")
    if gram is None and any(parts[0] == "grant" and parts != ("grant", "id")
                            for predicate in predicates.values() for parts in predicate.references):
        raise ValueError("Grant fields require a grant record")
    idem = declaration["idempotency"]
    fields = tuple(path(field) for field in idem.get("body_digest_fields", ()))
    if idem["mode"] == "body_digest" and not fields:
        raise ValueError("Body idempotency requires explicit digest fields")
    consumption = declaration["consumption"]
    return Contract(declaration["contract_id"], states, predicates, tree, warnings,
                    key_template(gram, ("grant", "id")) if gram else None,
                    key_template(declaration.get("revocation_key_template", "/revoked/{grant.id}"), ("grant", "id")),
                    key_template(consumption.get("key_template", "/single_use/{grant.id}"), ("grant", "id")),
                    key_template(idem.get("ledger_key_template", "/release_ledger/{request.request_id}"), ("request", "request_id")),
                    consumption["mode"], idem["mode"], fields, alias, auth, ledger_fields)
