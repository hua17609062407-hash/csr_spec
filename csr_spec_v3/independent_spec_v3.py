"""Independent specification derived from the v2.2 reference interpreter."""

import ast
from base64 import b64decode
from functools import lru_cache
from hashlib import sha256
import hmac
import json
import operator
import re

ABSENT = {"value": None, "modrev": 0, "create_revision": 0}
IDENTIFIER = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*\Z")
DIGEST = re.compile(r"(?:sha256:)?[0-9a-f]{64}\Z")
PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_.]*)\}")
LITERALS = {"true": True, "false": False, "null": None}
NUMERIC = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge}


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def digest(value):
    return sha256(canonical(value)).hexdigest()


def at(value, text):
    for segment in text.split(".") if text else ():
        if not isinstance(value, dict):
            raise KeyError(segment)
        value = value[segment]
    return value


def render(template, frame):
    def field(match):
        value = at(frame, match[1])
        if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
            raise ValueError("Unsafe key component")
        return value
    return PLACEHOLDER.sub(field, template)


def control_keys(contract, request, grant_id):
    frame = {"request": request, "grant": {"id": grant_id}}
    grant = contract.get("grant_key_template", "/approval/{grant.id}")
    consumption = contract["consumption"]
    return {
        "ledger": render(contract["idempotency"].get("ledger_key_template", "/release_ledger/{request.request_id}"), frame),
        "revoked": render(contract.get("revocation_key_template", "/revoked/{grant.id}"), frame),
        "spent": render(consumption.get("key_template", "/single_use/{grant.id}"), frame)
        if consumption["mode"] == "single_use" else None,
        "grant": render(grant, frame) if grant is not None else None,
    }


def equal(a, b):
    # JSON canonicalizes mapping order while preserving booleans, integers and strings.
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(equal(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)):
        return len(a) == len(b) and all(equal(x, y) for x,y in zip(a,b))
    return a == b


def boolean(value):
    if type(value) is not bool:
        raise TypeError("Expected boolean")
    return value


def compare(op, left, right):
    if op in NUMERIC:
        if type(left) not in (int, float) or type(right) not in (int, float):
            raise TypeError("Expected numbers")
        return NUMERIC[op](left, right)
    if op in ("==", "!="):
        return equal(left, right) == (op == "==")
    if op in ("in", "not in"):
        if not isinstance(right, (list, tuple)):
            raise TypeError("Expected array for membership")
        return any(equal(left, x) for x in right) == (op == "in")
    if op == "subset_of" and isinstance(left, (list, tuple)):
        return all(compare("in", term, right) for term in left)
    raise ValueError(f"Unsupported operator {op}")


COMPARISONS = {ast.Eq: "==", ast.NotEq: "!=", ast.In: "in", ast.NotIn: "not in", ast.Lt: "<", ast.LtE: "<=",
               ast.Gt: ">", ast.GtE: ">="}


@lru_cache
def parse(text):
    return ast.parse(text, mode="eval").body


def evaluate(node, frame):
    if isinstance(node, ast.Name):
        return LITERALS[node.id] if node.id in LITERALS else frame[node.id]
    if isinstance(node, ast.Attribute):
        return at(evaluate(node.value, frame), node.attr)
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, (ast.List, ast.Tuple)):
        return [evaluate(item, frame) for item in node.elts]
    if isinstance(node, ast.BoolOp):
        combine = all if isinstance(node.op, ast.And) else any
        return combine(boolean(evaluate(x, frame)) for x in node.values)
    if isinstance(node, ast.UnaryOp):
        term = evaluate(node.operand, frame)
        if isinstance(node.op, ast.Not):
            return not boolean(term)
        if isinstance(node.op, ast.USub) and type(term) in (int, float):
            return -term
    if isinstance(node, ast.Compare):
        left = evaluate(node.left, frame)
        for op, expr in zip(node.ops, node.comparators, strict=True):
            right = evaluate(expr, frame)
            if not compare(COMPARISONS[type(op)], left, right):
                return False
            left = right
        return True
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and len(node.args) == 1 and not node.keywords:
        term = evaluate(node.args[0], frame)
        if node.func.id == "is_int":
            return type(term) is int
        if node.func.id == "is_array":
            return isinstance(term, list)
    raise ValueError("Unsupported expression")


def satisfies(contract, tree, frame, versions):
    if "all_of" in tree:
        return all(satisfies(contract, child, frame, versions) for child in tree["all_of"])
    if "any_of" in tree:
        return any(satisfies(contract, child, frame, versions) for child in tree["any_of"])
    entry = contract["predicates"][tree["ref"]]
    alias = entry.get("state_ref")
    kind = entry["kind"]
    value = frame["state"].get(alias)
    try:
        if kind == "runtime_predicate":
            return boolean(evaluate(parse(entry["expr"]), frame | {"value": value}))
        if kind == "issuance_revision":
            expected = at(frame, entry["pinned_from"])
            return type(expected) is int and versions[alias] == expected
        if kind == "content_identity":
            expected = at(frame, entry["expected_from"])
            body = at(value, entry.get("value_field", ""))
            if body is None or not isinstance(expected, str) or not DIGEST.fullmatch(expected):
                return False
            if entry.get("digest_representation", "canonical_json") == "sha256":
                return isinstance(body, str) and bool(DIGEST.fullmatch(body)) and (
                    body.removeprefix("sha256:") == expected.removeprefix("sha256:"))
            return digest(body) == expected.removeprefix("sha256:")
        if kind == "scoped_envelope":
            return all(compare(item["op"], at(value, item["field"]), at(frame, item["limit_from"]))
                       for item in entry["constraints"])
        raise ValueError("Unknown binding primitive")
    except (KeyError, TypeError, ValueError):
        return False


def authenticate(envelope, key):
    if not isinstance(envelope, dict) or set(envelope) != {"payload", "hmac_sha256"}:
        return None
    payload, proof = envelope["payload"], envelope["hmac_sha256"]
    if not isinstance(payload, dict) or not isinstance(proof, str) or not re.fullmatch(r"[0-9a-f]{64}", proof):
        return None
    return payload if hmac.compare_digest(proof, hmac.new(key, canonical(payload), sha256).hexdigest()) else None


def spec_decision(contract, S, q, inputs):
    def decision(status, reason, ledger=None):
        return {"status": status, "allows_commit": status == "committed", "ledger_value": ledger, "reason": reason}

    grant_id = inputs["grant_id"]
    signing_key = inputs.get("evidence_key")
    if any(contract[name]["mode"] == "unspecified" for name in inputs.get("guarantees", ("consumption", "idempotency"))):
        return decision("ABSTAIN_UNSPECIFIED", "unspecified_guarantee")
    if contract.get("evidence_authentication") and not signing_key:
        return decision("UNSUPPORTED_GUARANTEE", "missing_evidence_verifier_key")
    try:
        if not all(isinstance(x,str) and IDENTIFIER.fullmatch(x) for x in (q["request_id"], grant_id)):
            raise ValueError("Invalid request ID")
        frame = {"request": q, "grant": {"id": grant_id}}
        keys = control_keys(contract, q, grant_id)
        aliases = {name: render(obj["etcd_key"], frame) for name,obj in contract["state_keys"].items()}
        controls = [k for k in keys.values() if k is not None]
        declared = controls + list(aliases.values())
        if len(set(declared)) != len(declared):
            raise ValueError("Duplicate physical key")
        idempotency = contract["idempotency"]
        body_digest = (digest({path: at(q, path) for path in idempotency["body_digest_fields"]})
                       if idempotency["mode"] == "body_digest" else None)
        action = q["action"]
        if not isinstance(action,dict) or action.get("request_id") != q["request_id"]:
            raise ValueError("Invalid action ID")
    except (KeyError, TypeError, ValueError):
        return decision("rejected", "invalid_request")

    ledger = S.get(keys["ledger"], ABSENT)
    if ledger["modrev"]:
        prior = ledger["value"]
        if body_digest is None:
            return decision("rejected", "ledger_id_in_use")
        if not isinstance(prior,dict) or prior.get("req_digest") != body_digest:
            return decision("conflict", "request_body_digest_mismatch")
        return decision("already_committed", "same_request_body_digest", prior)
    if S.get(keys["revoked"], ABSENT)["modrev"]:
        return decision("rejected", "grant_revoked")
    if S.get(keys["spent"], ABSENT)["modrev"]:
        return decision("rejected", "grant_consumed")
    if keys["grant"]:
        grant = S.get(keys["grant"], ABSENT)["value"]
        if not isinstance(grant,dict) or grant.get("id") != grant_id:
            return decision("rejected", "grant_missing_or_mismatched")
        frame["grant"] = grant

    cells = {name: S.get(key, ABSENT) for name,key in aliases.items()}
    frame["state"] = {name: item["value"] for name,item in cells.items()}
    source = contract.get("evidence_from")
    if source is None:
        frame["evidence"] = frame["grant"].get("evidence", {})
    elif contract.get("evidence_authentication"):
        frame["evidence"] = authenticate(frame["state"][source], signing_key)
        if frame["evidence"] is None:
            return decision("rejected", "untrusted_evidence")
    else:
        frame["evidence"] = frame["state"][source]
    if not satisfies(contract, contract["justification"], frame, {k: cell["modrev"] for k,cell in cells.items()}):
        return decision("rejected", "no_satisfied_justification")
    try:
        ledger = {"action": action, "grant": grant_id} | {name: at(frame, path)
                                                        for name,path in contract.get("ledger_fields", {}).items()}
    except (KeyError, TypeError):
        return decision("rejected", "ledger_evidence_missing")
    if body_digest is not None:
        ledger["req_digest"] = body_digest
    return decision("committed", "published", ledger)


def eval_wire_cmp(wire_compares, S):
    """Check point compares on physical keys; etcd absent MOD and CREATE are zero."""
    rel = {"EQUAL": operator.eq, "NOT_EQUAL": operator.ne, "GREATER": operator.gt, "LESS": operator.lt}
    rev = {"MOD": ("modrev", "mod_revision"), "CREATE": ("create_revision", "create_revision")}
    for clause in wire_compares:
        if clause.get("range_end"):
            raise ValueError("V1 expects a point compare")
        key = b64decode(clause["key"], validate=True).decode()
        attr, expected = rev[clause["target"]]
        if not rel[clause.get("result", "EQUAL")](S.get(key, ABSENT)[attr], int(clause.get(expected, 0))):
            return False
    return True


def reference(contract, outputs, commitment, state, request, inputs, snapshot=None, snapshot_revision=None):
    contract = contract | {"ledger_fields": {}}
    decision = spec_decision(contract, state, request, inputs)
    keys = control_keys(contract, request, inputs["grant_id"])
    if not decision["allows_commit"]:
        return decision | {"writes": {}, "exports": None, "controls": keys}
    observed = snapshot if commitment == "O1_snapshot_audit" else state
    fields = {}
    if commitment != "O0_auth_only":
        fields = committed_fields(contract, outputs, observed, request, inputs)
        if commitment == "O1_snapshot_audit":
            fields = {"observed": fields, "observed_at_revision": snapshot_revision}
        elif commitment.startswith("O3_"):
            fields = {"has_any_warning": False in fields["warn_flags"].values()}
    value = decision["ledger_value"] | fields
    writes = {keys["ledger"]: value}
    if keys["spent"]:
        writes[keys["spent"]] = {"request_id": request["request_id"], "grant": inputs["grant_id"]}
    return decision | {"writes": writes, "exports": fields, "controls": keys, "ledger_value": value}


def committed_fields(contract, outputs, state, request, inputs):
    def value(key):
        return state.get(key, ABSENT)["value"]

    fields = {}
    if "warn_flags" in outputs:
        flags = {}
        for name, rule in outputs["warn_flags"].items():
            if rule["op"] == "any_verified":
                flags[name] = any(isinstance(value(k), dict) and value(k).get("verified") is True for k in rule["keys"])
            else:
                flags[name] = (value(rule["key"]) or {}).get("no_match_mode") != "warn"
        fields["warn_flags"] = flags
    if "receipt_fields" in outputs or "promotion_basis" in outputs:
        frame = {"request": request, "grant": {"id": inputs["grant_id"]}, "state": {}}
        aliases = {alias: render(spec["etcd_key"], frame) for alias, spec in contract["state_keys"].items()}
        frame["state"] = {alias: value(key) for alias, key in aliases.items()}
        if "receipt_fields" in outputs:
            envelope = frame["state"][contract["evidence_from"]]
            frame["evidence"] = authenticate(envelope, inputs["evidence_key"])
            fields.update({name: at(frame, path) for name, path in outputs["receipt_fields"].items()})
        else:
            versions = {alias: state.get(key, ABSENT)["modrev"] for alias, key in aliases.items()}
            route = next(rule for rule in outputs["promotion_basis"]
                         if all(satisfies(contract, {"ref": name}, frame, versions) for name in rule["when"]))
            fields["promotion_basis"] = route["basis"]
    if "provenance_ref" in outputs:
        rule = outputs["provenance_ref"]
        fields["provenance_ref"] = at(value(rule["key"]), rule["field"])
    return fields


def unpack_wire(body, prefix):
    def key(data):
        physical = b64decode(data["key"], validate=True).decode()
        if not physical.startswith(prefix):
            raise ValueError("Wire operation targets a foreign namespace")
        return "/" + physical[len(prefix):]

    compares = [clause | {"key": canonical_key(key(clause))} for clause in body["compare"]]
    branches = {}
    valid = True
    for label in ("success", "failure"):
        writes = {}
        for operation in body[label]:
            if len(operation) != 1 or "request_put" not in operation:
                valid = False
                continue
            put = operation["request_put"]
            path = key(put)
            if path in writes or set(put) != {"key", "value"}:
                valid = False
            writes[path] = json.loads(b64decode(put["value"], validate=True))
        branches[label] = writes
    return compares, branches, valid


def canonical_key(path):
    from base64 import b64encode
    return b64encode(path.encode()).decode()


def invariants(contract, decision, state, compares_pass, then, otherwise, shape_ok=True, observed_writes=None):
    expected = decision["writes"]
    writes = observed_writes if observed_writes is not None else then
    failures = set()
    if otherwise or not shape_ok or (not compares_pass and observed_writes):
        failures.add("I4")
    if not compares_pass:
        return sorted(failures)
    ledger_key = decision["controls"]["ledger"]
    ledger = writes.get(ledger_key)
    if not decision["allows_commit"]:
        failures.add("I1")
    if ledger != decision["ledger_value"]:
        failures.add("I2_all")
    export = decision["exports"]
    if decision["allows_commit"] and export and isinstance(ledger, dict) and (
            any(field not in ledger or ledger[field] != value for field, value in export.items())):
        failures.add("I2_strict")
    spent = decision["controls"]["spent"]
    if state.get(ledger_key, ABSENT)["modrev"] or (spent and state.get(spent, ABSENT)["modrev"]):
        failures.add("I3")
    if then != expected or writes != expected:
        failures.add("I4")
    return sorted(failures)


def canonical_key_bytes(value):
    from base64 import b64encode
    return b64encode(canonical(value)).decode()
