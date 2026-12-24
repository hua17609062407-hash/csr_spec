"""Exhaustive translation validation over explicitly published revision domains."""

from collections import Counter
from itertools import product

from csr_spec_v2_2 import exhaustive as old_runner

from . import e1, e4, planning as p
from .common import canonical, emit, require
from .independent_spec_v3 import ABSENT, control_keys, eval_wire_cmp, invariants, spec_decision, unpack_wire


def legacy_expected(contract, state, request, arg):
    decision = spec_decision(contract, state, request, arg)
    controls = control_keys(contract, request, arg["grant_id"])
    ledger = decision["ledger_value"]
    writes = {controls["ledger"]: ledger} if decision["allows_commit"] else {}
    if writes and controls["spent"]:
        writes[controls["spent"]] = {"request_id": request["request_id"], "grant": arg["grant_id"]}
    exported = ({name: ledger[name] for name in contract.get("ledger_fields", {})} if ledger and writes else None)
    return decision | {"writes": writes, "controls": controls, "exports": exported}


def enumerate_plans(stream, ident, contract, domains, strategy, planner, judge, modeled):
    keys = tuple(domains)
    table = tuple(domains.values())
    indices = tuple(product(*(range(len(domain)) for domain in table)))
    states = {ix: {key: domain[i] for key, domain, i in zip(keys, table, ix, strict=True)} for ix in indices}
    decisions = {ix: judge(state) for ix, state in states.items()}
    reach = [old_runner.reachability((domain,))[0] if len(domain) > 1 else [(0,)] for domain in table]
    counts = Counter(initial_states=len(states), plans=0, successor_pairs=0, compares_pass=0,
                     I1=0, I2_strict=0, I2_all=0, I3=0, I4=0, initial_status_mismatch=0)
    shapes = set()
    examples = {}
    for origin, S in states.items():
        outcome, wire = planner(S)
        if outcome != decisions[origin]["status"]:
            counts["initial_status_mismatch"] += 1
        if wire is None:
            continue
        counts["plans"] += 1
        compare, branches, valid = unpack_wire(wire, modeled)
        shapes.add((tuple(sorted(c["key"] for c in compare)), tuple(sorted(branches["success"])),
                    tuple(sorted(branches["failure"]))))
        emit(stream, "e1d_plan", fixture=ident, strategy=strategy, initial=origin, wire=wire)
        for dest in product(*(ranks[i] for ranks, i in zip(reach, origin, strict=True))):
            T = states[dest]
            passed = eval_wire_cmp(compare, T)
            flags = invariants(contract, decisions[dest], T, passed, branches["success"], branches["failure"], valid)
            for flag in flags:
                if flag not in examples:
                    examples[flag] = {"initial": origin, "successor": dest, "wire": wire,
                                      "expected_writes": decisions[dest]["writes"]}
            counts["successor_pairs"] += 1
            counts["compares_pass"] += passed
            counts.update(flags)
            emit(stream, "e1d_pair", fixture=ident, strategy=strategy, initial=origin, successor=dest,
                 compares_pass=passed, violations=flags)
    return {"fixture": ident, "strategy": strategy, **counts, "plan_shapes": len(shapes), "examples": examples}


def legacy(stream):
    result = []
    for fixture in e4.fixtures():
        contract, request, arg = fixture["contract"], fixture["request"], old_runner.inputs(fixture)
        compiled = p.compiled(canonical(contract))
        emit(stream, "e1d_domain", fixture=fixture["id"], cohort="legacy_v2_2", domain=fixture["domain"],
             contract=contract, request=request, inputs=fixture["inputs"],
             public_fixture_key=fixture.get("public_fixture_key_utf8"))
        for strategy in fixture["strategies"]:
            def plan(S):
                transport = old_runner.RecordingTransport(S)
                event = old_runner.gate_plan(compiled, fixture, transport, strategy)
                return event["result"]["outcome"], event["body"]

            def judge(T):
                return legacy_expected(contract, T, request, arg)

            row = enumerate_plans(stream, fixture["id"], contract, fixture["domain"], strategy,
                                  plan, judge, old_runner.MODELED)
            result.append(row)
    return result


def state_domain(case):
    varying = dict(e1.auth_break(case))
    for label, variant in e1.export_changes(case, e1.initial(case.values)):
        if label == "native_promotion_basis" and len(varying) >= 4:
            continue
        varying |= {key: value for key, value in variant.items() if value != case.values[key]}
    S = {key: [{"create_revision": 1, "modrev": 1, "value": value}] for key, value in case.values.items()}
    for key, value in varying.items():
        S[key].append({"create_revision": 1, "modrev": 2, "value": value})
        if len(varying) <= 3:
            S[key].append({"create_revision": 1, "modrev": 3, "value": case.values[key]})
    keys = control_keys(case.contract, case.request, case.grant)
    base = p.expected(case, p.O0, e1.initial(case.values), e1.initial(case.values), 1)["ledger_value"]
    for control, value in (("ledger", base), ("revoked", {"revoked": True}), ("spent", {"request_id": "prior"})):
        if keys[control]:
            S[keys[control]] = [ABSENT, {"create_revision": 2, "modrev": 2, "value": value}]
    return S


def platforms(stream, run, platform_cases):
    result = []
    live = []
    for case in platform_cases:
        domains = state_domain(case)
        emit(stream, "e1d_domain", fixture=case.id, cohort="platform", domain=domains, declaration=case.description(),
             reachability="point keys monotonically advance revision ranks; no delete or recreate")
        modes = (p.O2,) if case.platform == "Conforma" else ((p.O0, p.O2) if case.platform == "Kargo" else
                                                             (p.O0, p.O2, p.O3_STATIC, p.O3_WITNESS))
        for mode in modes:
            engine = p.Engine(case, mode, p.CSR)

            def plan(S):
                result, body, _ = engine.plan(p.unpack_state(S), 1)
                return result["outcome"], body

            def judge(T):
                return p.expected(case, mode, p.unpack_state(T), p.unpack_state(T), 1)

            result.append(enumerate_plans(stream, case.id, case.contract, domains, mode, plan, judge, p.MODELED))
        runs = [(p.CSR, ())]
        variants = e1.interventions(case)[e1.R3]
        if variants:
            runs += [(p.AUTH, variants[0][1]), (p.CSR, variants[0][1])]
        for index, (arm, mutations) in enumerate(runs):
            store = p.Live(e1.namespace(run, "e1d", f"{case.id}/{index}"))
            store.seed(case.values)
            row = e1.execute(store, p.Engine(case, p.O2, arm), mutations)
            emit(stream, "e1d_live", case=case.id, platform=case.platform, origin=case.origin,
                 arm=arm, mutations=mutations, **row)
            live.append({"case": case.id, "arm": arm, "CAS": row["CAS"], "violations": row["violations"]})
    return result, live


def run(stream, run_id, platform_cases):
    regressions = legacy(stream)
    require(len(platform_cases) == 8, "Track D expects eight platform contracts")
    platform_results, live = platforms(stream, run_id, platform_cases)
    counts = {"legacy": regressions, "platforms": platform_results, "live": live}
    emit(stream, "e1d_summary", **counts)
    return counts
