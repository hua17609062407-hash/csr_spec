"""Live etcd trials for the output-commitment comparison."""

from collections import Counter, defaultdict
from copy import deepcopy
from itertools import count

from . import cases
from . import planning as p
from .common import emit, require
from .independent_spec_v3 import eval_wire_cmp, invariants, unpack_wire

R0 = "R0_no_mutation"
R1 = "R1_unused_sibling"
R2 = "R2_auth_invalidate"
R3 = "R3_export_only"
R4 = "R4_same_value_new_rev"
RACES = (R0, R1, R2, R3, R4)
SIG_MODES = (p.O0, p.O1, p.O2, p.O3_STATIC, p.O3_WITNESS)
ARMS = (p.FULL, p.AUTH, p.CSR, p.HAND)


def namespace(run, block, ident):
    return f"/csr-spec-stage3/csr-v3/{run}/{block}/{ident}/"


def initial(values):
    return {key: {"rev": 1, "value": value} for key, value in values.items()}


def updated(cells, writes, revision=2):
    return cells | {key: {"rev": revision, "value": value} for key, value in writes.items()}


def auth_break(case):
    if case.platform == "Sigstore":
        key = next(key for key, cell in case.values.items() if key.startswith("/sigstore/i") and "reference_valid" in cell)
        return {key: case.values[key] | {"reference_valid": False}}
    if case.platform == "Kargo":
        return {cases.STAGE: case.values[cases.STAGE] | {"present": False}}
    return {"/policy/ver": case.values["/policy/ver"] | {"public_key_sha256": case.native["rotated_key"]}}


def toggle(candidate, value):
    if "verified" in value:
        return value | {"verified": not value["verified"]}
    if "verified_stages" in value:
        return value | {"verified_stages": [] if value["verified_stages"] else [value["name"]]}
    if candidate == cases.APPROVAL:
        return value | {"approved_stages": []}
    return None


def export_changes(case, S):
    if case.platform != "Sigstore":
        yield "external_provenance", {cases.PROVENANCE: {"ref": "ticket-B"}}
        if case.platform == "Kargo":
            for key, value in case.values.items():
                if key.startswith("/kargo/upstream/"):
                    yield "native_promotion_basis", {key: toggle(key, value)}
        return
    for ident, rule in case.exports["warn_flags"].items():
        if rule["op"] == "no_match_warning":
            key = rule["key"]
            if case.values[key]["no_match_mode"] == "warn":
                yield f"no_match:{ident}", {key: case.values[key] | {"no_match_mode": "allow"}}
            continue
        keys = rule["keys"]
        if not keys:
            continue
        passes = [key for key in keys if case.values[key]["verified"]]
        keys = passes or keys[:1]
        yield f"warn:{ident}", {key: toggle(key, case.values[key]) for key in keys}


def interventions(case):
    S = initial(case.values)
    compiler = p.Engine(case, p.O0, p.CSR)
    plan, body, _ = compiler.plan(S, 1)
    require(body is not None, f"Reference initial plan refused {case.id}")
    full_output = p.Engine(case, p.O2, p.CSR).plan(S, 1)[0]["compares"]
    expected = p.expected(case, p.O2, S, S, 1)
    sibling = []
    for key, value in case.values.items():
        if key in plan["compares"] or key in full_output or not isinstance(value, dict):
            continue
        new = toggle(key, value)
        if new is None or new == value:
            continue
        independent = p.expected(case, p.O2, S, updated(S, {key: new}), 1)
        if independent["allows_commit"] and independent["exports"] == expected["exports"]:
            sibling.append(("unused_sibling", ({key: new},)))
    needed = auth_break(case)
    exports = []
    for label, writes in export_changes(case, S):
        changed = p.expected(case, p.O2, S, updated(S, writes), 1)
        if changed["allows_commit"] and changed["exports"] != expected["exports"]:
            exports.append((label, (writes,)))
    # One trace per Sigstore group distinguishes changes to chosen and unchosen O3 witnesses.
    rollback = exports[0][1][0] if exports else needed
    return {R0: [("stable", ())], R1: sibling[:1], R2: [("authorization", (needed,))],
            R3: exports, R4: [("value_restored", (rollback, {key: case.values[key] for key in rollback}))]}


def execute(store, engine, writes, request=None):
    rev, S = store.snapshot()
    verdict, body, fallback = engine.plan(S, rev, request)
    for mutation in writes:
        store.change(mutation)
    T_rev, T = store.snapshot()
    if body:
        wire, cas, commit_rev = p.submit(body, store)
        linearization = commit_rev - int(cas)
        if linearization != T_rev:
            _, at_linearization = store.snapshot(linearization)
            require(at_linearization == T, "An unexpected write changed the isolated trial namespace")
            T_rev, T = linearization, at_linearization
        expected = p.expected(engine.case, engine.mode, S, T, rev, request)
        compares, proposed, valid = unpack_wire(wire, store.namespace)
        require(eval_wire_cmp(compares, p.pack_state(T)) == cas, "Real etcd comparison disagrees with independent check")
        _, final = store.snapshot(commit_rev)
        actual = {key: cell["value"] for key, cell in final.items() if cell != T.get(key)}
        if set(T) - set(final):
            valid = False
        flags = invariants(engine.case.contract, expected, p.pack_state(T), cas,
                           proposed["success"], proposed["failure"], valid, actual)
    else:
        expected = p.expected(engine.case, engine.mode, S, T, rev, request)
        wire, cas, commit_rev = None, None, None
        _, final = store.snapshot()
        actual = {key: cell["value"] for key, cell in final.items() if cell != T.get(key)}
        flags = [] if not actual and final.keys() == T.keys() else ["I4"]
        if expected["allows_commit"]:
            raise RuntimeError(f"An applicable plan was refused for {engine.case.id}")
    ledger = final.get(expected["controls"]["ledger"])
    spend = final.get(expected["controls"]["spent"])
    reference_S = p.expected(engine.case, engine.mode, S, S, rev, request)
    spurious = bool(cas is False and expected["allows_commit"] and
                    reference_S["ledger_value"] == expected["ledger_value"])
    return {"s_revision": rev, "t_revision": T_rev, "commit_rev": commit_rev, "CAS": cas,
            "authorizes_T": expected["allows_commit"], "expected_ledger": expected["ledger_value"],
            "expected_writes": expected["writes"], "planned_ledger": verdict["ledger_value"],
            "planned_outcome": verdict["outcome"], "compares": verdict["compares"], "wire": wire,
            "ledger_readback": ledger, "spent_readback": spend, "observed_writes": actual,
            "zero_bytes_written": not actual and final.keys() == T.keys(), "violations": flags,
            "spurious_abort": spurious, "fallback": fallback, "S": S, "T": T}


def reverse_s006(frozen):
    case = deepcopy(next(item for item in frozen if item.id == "S006"))
    case.id = "S006_reverse"
    case.cohort = "controlled_derivative"
    key = next(key for key, value in case.values.items() if "verified" in value)
    case.values[key] = case.values[key] | {"verified": False}
    return case


def output_modes(case):
    return SIG_MODES if case.platform == "Sigstore" else (p.O0, p.O2)


def run(stream, run_id, platforms, conforma_pull, include_reverse=True):
    trial_num = count(1)
    metrics = defaultdict(Counter)
    lock_counts = defaultdict(Counter)
    gaps = Counter()
    examples = {}
    selected = [*platforms, reverse_s006(platforms)] if include_reverse else platforms
    for case in selected:
        emit(stream, "e1_case", **case.description())
        phases = interventions(case)
        for race, actions in phases.items():
            if not actions:
                emit(stream, "e1_not_applicable", case=case.id, platform=case.platform, origin=case.origin, race=race,
                     reason="fixture_has_no_nonexport_sibling" if race == R1 else "no_authorization_preserving_export_delta")
                gaps[case.platform, race] += 1
                continue
            for label, mutation in actions:
                for mode in output_modes(case):
                    arms = [(arm, p.MIN) for arm in ARMS] + [(p.CSR, strategy) for strategy in
                                                            (p.FIRST, p.WARN, p.BOUNDED)]
                    for arm, strategy in arms:
                        store = p.Live(namespace(run_id, "e1", next(trial_num)))
                        store.seed(case.values)
                        engine = p.Engine(case, mode, arm, strategy)
                        row = execute(store, engine, mutation)
                        row_origin = "constructed_external_export" if label == "external_provenance" else case.origin
                        fields = {"platform": case.platform, "origin": row_origin, "cohort": case.cohort,
                                  "fixture_origin": case.origin,
                                  "case": case.id, "commitment": mode, "arm": arm,
                                  "strategy": strategy, "race": race, "intervention": label, "mutations": mutation}
                        if row["CAS"] and case.platform == "Conforma":
                            ref = (row["ledger_readback"]["value"].get("immutable_image") or
                                   case.native["receipt"]["immutable_image"])
                            row["immutable_pull"] = conforma_pull("pull", image=ref)
                            row["pull_reference_source"] = "ledger" if mode == p.O2 else "authenticated_receipt"
                        if row["violations"] and (case.platform, arm, mode, row["violations"][0]) not in examples:
                            examples[case.platform, arm, mode, row["violations"][0]] = {
                                key: row[key] for key in ("authorizes_T", "expected_ledger", "ledger_readback", "violations")}
                        emit(stream, "e1_trial", **fields, **row)
                        bucket = metrics[case.platform, row_origin, mode, arm, strategy, race]
                        bucket.update(trials=1, auth_true=row["authorizes_T"], successes=bool(row["CAS"]),
                                      zero_write=row["zero_bytes_written"], spurious_abort=row["spurious_abort"],
                                      cas_false=row["CAS"] is False, fallback=row["fallback"])
                        bucket.update(row["violations"])
                        if race == R0:
                            lock_counts[case.platform, case.cohort, case.origin, mode, case.native.get("source", ""), case.id][
                                f"{arm}/{strategy}"] = len(row["compares"])
    return {"rates": [{"platform": k[0], "origin": k[1], "mode": k[2], "arm": k[3], "strategy": k[4],
                       "race": k[5], "counts": v} for k, v in sorted(metrics.items())],
            "static_locks": [{"platform": k[0], "cohort": k[1], "origin": k[2], "mode": k[3], "native_source": k[4],
                              "case": k[5], "counts": v} for k, v in sorted(lock_counts.items())],
            "not_applicable": [{"platform": k[0], "race": k[1], "count": v} for k, v in sorted(gaps.items())],
            "examples": [{"platform": k[0], "arm": k[1], "mode": k[2], "invariant": k[3], "example": v}
                         for k, v in examples.items()]}


def summarize(records):
    """Rebuild identical counts from sealed rows when a case is retried."""
    lookup = {}
    counts = defaultdict(Counter)
    locks = defaultdict(Counter)
    gaps = Counter()
    examples = {}
    for row in records:
        rec = row["record"]
        if rec == "e1_case":
            lookup[row["case"]] = row
        if rec == "e1_not_applicable":
            gaps[row["platform"], row["race"]] += 1
        if rec != "e1_trial":
            continue
        arm, strategy, mode, race = (row[k] for k in ("arm", "strategy", "commitment", "race"))
        key = (row["platform"], row["origin"], mode, arm, strategy, race)
        bucket = counts[key]
        bucket.update(trials=1, auth_true=row["authorizes_T"], successes=bool(row["CAS"]),
                      zero_write=row["zero_bytes_written"], spurious_abort=row["spurious_abort"],
                      cas_false=row["CAS"] is False, fallback=row["fallback"])
        bucket.update(row["violations"])
        if race == R0:
            case = lookup[row["case"]]
            lock_key = (row["platform"], row["cohort"], row["origin"], mode, case["native"].get("source", ""), row["case"])
            locks[lock_key][f"{arm}/{strategy}"] = len(row["compares"])
        if row["violations"]:
            flag = row["violations"][0]
            examples.setdefault((row["platform"], arm, mode, flag), {
                name: row[name] for name in ("authorizes_T", "expected_ledger", "ledger_readback", "violations")})
    return {"rates": [{"platform": k[0], "origin": k[1], "mode": k[2], "arm": k[3], "strategy": k[4],
                       "race": k[5], "counts": v} for k, v in sorted(counts.items())],
            "static_locks": [{"platform": k[0], "cohort": k[1], "origin": k[2], "mode": k[3], "native_source": k[4],
                              "case": k[5], "counts": v} for k, v in sorted(locks.items())],
            "not_applicable": [{"platform": k[0], "race": k[1], "count": v} for k, v in sorted(gaps.items())],
            "examples": [{"platform": k[0], "arm": k[1], "mode": k[2], "invariant": k[3], "example": v}
                         for k, v in examples.items()]}
