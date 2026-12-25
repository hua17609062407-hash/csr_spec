"""Translation checks parameterized by the observations available to the caller."""

from itertools import product
from dataclasses import dataclass

from csr_spec_v3 import e4, finite, planning

from . import independent_wire_decode as wire

C2 = e4.fixtures()[1]
MODELED = planning.MODELED


@dataclass
class Reference:
    ident: str
    case: object
    commitment: str
    request: dict

    def at(self, S, T, revision):
        if self.ident == "C2":
            return finite.legacy_expected(C2["contract"], planning.pack_state(T), self.request, C2["inputs"])
        return planning.expected(self.case, self.commitment, S, T, revision, self.request)


def flags(plan, reference, T, commitment):
    if not wire.holds(plan, T):
        return ["I4_fail_branch_write"] if plan.otherwise else []
    failures = []
    if not reference["allows_commit"]:
        failures.append("I1")
    ledger_key = reference["controls"]["ledger"]
    spent = reference["controls"]["spent"]
    if ledger_key in T or spent in T:
        failures.append("I3")
    ledger = plan.then.get(ledger_key, {})
    if reference["allows_commit"] and reference["exports"] and any(
            ledger.get(field) != expected for field, expected in reference["exports"].items()):
        failures.append("I2_O1_violation" if commitment == planning.O1 else "I2_strict")
    if ledger != reference["ledger_value"]:
        failures.append("I2_all")
    if plan.then != reference["writes"]:
        failures.append("I4")
    return failures


def s_only(plan, reference, S, revision):
    expected = reference.at(S, S, revision)
    found = flags(plan, expected, S, reference.commitment)
    if expected["allows_commit"] and not wire.holds(plan, S):
        found.append("S0_version_alignment")
    return sorted(set(found))


def specified_pair(plan, reference, S, T, revision):
    return sorted(set(s_only(plan, reference, S, revision)) |
                  set(flags(plan, reference.at(S, T, revision), T, reference.commitment)))


def controls(reference, S, revision):
    decision = reference.at(S, S, revision)
    keys = decision["controls"]
    options = {keys["revoked"]: [{"revoked": True}],
               keys["ledger"]: [{"prior": True}]}
    if keys["spent"]:
        options[keys["spent"]] = [{"grant": "g1", "request_id": "other"}]
    return {key: values for key, values in options.items() if key not in S}


def finite_axes(reference, S, revision):
    varied = controls(reference, S, revision)
    if reference.ident == "C2":
        varied["/admission/exception"] = [{"enabled": False}]
        varied["/clock"] = [50]
        varied["/policy/ver"] = [{"policy": "p1"}]
        varied["/config/demo"] = [S["/config/demo"]["value"] | {"replicas": 8}]
    else:
        for key, cell in S.items():
            if key.startswith("/kargo/upstream/"):
                value = cell["value"]
                verified = [] if value["verified_stages"] else [value["name"]]
                varied[key] = [value | {"verified_stages": verified}]
        varied["/release/provenance_ref"] = [{"ref": "ticket-B"}]
        if "/unrelated" in S:
            varied["/unrelated"] = [{"stable": False}]
    return varied


def successors(S, axes, rev):
    names = tuple(sorted(axes))
    rev = max(rev, *(cell["rev"] for cell in S.values()), 0) + 1
    for values in product(*[(None, *axes[name]) for name in names]):
        yield S | {name: {"rev": rev, "value": value} for name, value in zip(names, values, strict=True)
                   if value is not None}


def future_domain(plan, reference, S, axes, revision):
    found = set(s_only(plan, reference, S, revision))
    counterexample = None
    count = 0
    for T in successors(S, axes, revision):
        count += 1
        passed = wire.holds(plan, T)
        if passed or plan.otherwise:
            event = flags(plan, reference.at(S, T, revision), T, reference.commitment)
            found.update(event)
            if event and counterexample is None:
                counterexample = {"changed": {key: cell for key, cell in T.items() if S.get(key) != cell},
                                  "violations": event}
    return sorted(found), count, counterexample


def episode_reference(root, kargo):
    if root in ("drop_spent", "clean_C2"):
        return Reference("C2", None, planning.O0, C2["request"])
    mode = planning.O0 if root in ("drop_winning_leaf", "wrong_key_alias", "stale_modrev",
                                   "alternative_sufficient_witness") else planning.O2
    return Reference("K014", kargo, mode, e4.with_id(kargo.request, "r1"))


def warning_axes(reference, S, revision):
    variations = controls(reference, S, revision)
    for key in reference.case.values:
        value = S[key]["value"]
        if "verified" in value:
            variations[key] = [value, value | {"verified": not value["verified"]}]
    return variations
