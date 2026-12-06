"""Replays, timing probes, and real etcd controls for the witness extensions."""

from collections import Counter
from dataclasses import asdict
from statistics import mean
from time import perf_counter_ns

from csr_spec_exp.backends.real_etcd_client import RealEtcd
from csr_spec_v2.compiler import compile_contract, read_definition
from csr_spec_v2.week1_common import ENDPOINT, ROOT, emit, require, seed, sha, write
from csr_spec_v2.week2_kargo.score import rows
from csr_spec_v2.week3_sigstore.pass1 import audit
from csr_spec_v2.week5_witness import run as week5
from csr_spec_v2.witness import winning

from .witness_bounded import bounded_minimal

FULL, FIRST, MINIMAL = week5.STRATEGIES
WARN_FIRST = "First_Satisfying_WarnFirst"
BOUNDED = "Bounded_Minimal"
CAPS = (64, 256)
DEPTHS = (2, 4, 6, 8, 10, 12, 16, 20)
CURVE_REPEATS, WARN_REPEATS = 21, 41
CURVE_ARMS = ((FIRST, None), (BOUNDED, 64), (BOUNDED, 256), (MINIMAL, None))
WARN_ARMS = (FULL, FIRST, WARN_FIRST, MINIMAL)


def rotate(arms, offset):
    move = offset % len(arms)
    return arms[move:] + arms[:move]


def serialized(result):
    return asdict(result) | {"compared_keys": sorted(result.compared_keys) if result.compared_keys is not None else None}


def is_sound(tree, facts, locks, mandatory):
    if locks is None:
        return not week5.truth(tree, facts)
    if not mandatory <= locks:
        return False
    available = {name: fact | {"accepted": fact["accepted"] and set(fact["dependencies"]) <= locks}
                 for name, fact in facts.items()}
    return week5.truth(tree, available)


def selections(strategy, tree, evaluate, required, read_set, cap=None):
    if strategy == BOUNDED:
        result = bounded_minimal(tree, evaluate, required, max_candidates=cap)
        return result.compared_keys, result
    if strategy in (FIRST, WARN_FIRST):
        chosen = week5.first_satisfying(tree, evaluate)
        return (chosen | required if chosen is not None else None), None
    if strategy == MINIMAL:
        chosen, trace = winning(tree, evaluate, required)
        return (chosen | required if chosen is not None else None), trace
    if strategy == FULL:
        return read_set, None
    raise ValueError(strategy)


def synthetic(d):
    aliases = tuple((f"a{i:02}", f"b{i:02}") for i in range(d))
    declaration = week5.all_of(*(week5.any_of(*(week5.leaf(x) for x in pair)) for pair in aliases))
    values = {alias: True for pair in aliases for alias in pair}
    return declaration, values


def curve(stream):
    summaries = []
    for d in DEPTHS:
        declaration, values = synthetic(d)
        spec = compile_contract(week5.controlled_contract({"id": "curve", "proof": declaration, "values": values}))
        facts = {alias: {"clause_id": alias, "accepted": True, "dependencies": [week5.controlled_key(alias)]}
                 for alias in values}
        required = frozenset({"/release_ledger/curve", "/revoked/curve"})
        expected = required | {week5.controlled_key(alias) for alias in values if alias.startswith("a")}
        timings = {arm: [] for arm in CURVE_ARMS}
        metadata = {}
        arms = CURVE_ARMS if d <= 12 else CURVE_ARMS[:-1]
        for replicate in range(CURVE_REPEATS):
            ordered = rotate(arms, replicate)
            for position, (name, cap) in enumerate(ordered, 1):
                start = perf_counter_ns()
                chosen, evidence = selections(name, spec.proof, facts.__getitem__, required, None, cap)
                elapsed = perf_counter_ns() - start
                require(chosen == expected and is_sound(spec.proof, facts, chosen, required), "Unsound curve witness")
                row = {"d": d, "strategy": name, "cap": cap, "witness_cap": cap, "cmp_len": len(chosen),
                       "compared_keys": sorted(chosen), "status": "MEASURED", "fallback_triggered": False,
                       "fallback_reason": None, "peak_candidates": 1, "cartesian_pairs": None}
                if name == MINIMAL:
                    row["peak_candidates"] = week5.peak(evidence)
                    require(row["peak_candidates"] == 2**d, "Wrong unbounded antichain size")
                if name == BOUNDED:
                    row.update(serialized(evidence))
                    require(evidence.fallback_triggered == (2**d > cap) and
                            evidence.peak_candidates == min(2**d, cap + 1), "Wrong cap behavior")
                key = name, cap
                if key in metadata:
                    require(row == metadata[key], "Selection metadata changed across timed rounds")
                metadata[key] = row
                timings[key].append(elapsed)
                emit(stream, {"record": "p1_curve_trial", **row, "round": replicate + 1,
                              "arm_position": position, "elapsed_ns": elapsed, "elapsed_ms": elapsed / 1e6})
        for name, cap in CURVE_ARMS:
            key = name, cap
            if key not in metadata:
                result = {"d": d, "strategy": name, "cap": cap, "witness_cap": cap, "status": "SKIPPED_EXPONENTIAL",
                          "rounds": 0, "peak_candidates": None, "fallback_triggered": None, "fallback_reason": None,
                          "p50_ms": None, "p95_ms": None, "cmp_len": None}
            else:
                timing = week5.timing(timings[key], 1_000_000)
                result = metadata[key] | {"rounds": len(timings[key]), "p50_ms": timing["p50"], "p95_ms": timing["p95"]}
            emit(stream, {"record": "p1_curve_summary", **result})
            summaries.append(result)
        print(f"P1 curve d={d} complete", flush=True)
    return summaries


def frozen_cases():
    for project, cohort, raw, record, _, declarations in week5.CORPORA:
        for row in rows(raw):
            if row["record"] != record:
                continue
            result = row["result"]
            identity = {"project": project, "cohort": cohort, "case_id": row["case_id"], "source": row["source"],
                        "frozen_outcome": result["outcome"], "frozen_raw": str(raw.relative_to(ROOT))}
            if result["outcome"] == "UNEXPRESSIBLE":
                yield identity | {"abstain_reason": result["reason"]}, None, None, None, None, None
                continue
            path = declarations / (result["contract_id"] + ".json")
            spec = compile_contract(read_definition(path))
            facts = {p["clause_id"]: p for p in result["predicates"]}
            read_set = frozenset(result["gate_snapshot"]["cells"])
            required = read_set - {alias.render({}) for alias in spec.states.values()}
            require(required == {f"/release_ledger/{row['case_id']}", f"/revoked/{project.lower()}-admission"},
                    "Unexpected mandatory controls in frozen fixture")
            exact = frozenset(result["compares"]) if result["outcome"] == "committed" else None
            yield identity | {"contract_sha256": sha(path), "snapshot_revision": result["gate_snapshot"]["revision"]},                   spec.proof, facts, read_set, required, exact


def warn_first(tree):
    """Move only the existing warn-only leaves to the front of their OR nodes."""
    mode, value = tree
    if mode == "ref":
        return tree
    children = tuple(warn_first(child) for child in value)
    if mode == "any_of":
        warning, other = [], []
        for child in children:
            group = warning if child[0] == "ref" and child[1].endswith("_warning_only") else other
            group.append(child)
        return mode, tuple(warning + other)
    return mode, children


def warn_replay(stream, identity, tree, facts, read_set, required, exact):
    if tree is None:
        row = identity | {"record": "p2_case", "outcomes": dict.fromkeys(WARN_ARMS, "UNEXPRESSIBLE"),
                          "compares": dict.fromkeys(WARN_ARMS), "warn_first_changed_order": False}
        emit(stream, row)
        return row

    reordered = warn_first(tree)
    candidates = {}
    allowed = week5.truth(tree, facts)
    for name in WARN_ARMS:
        selected_tree = reordered if name == WARN_FIRST else tree
        chosen, _ = selections(name, selected_tree, facts.__getitem__, required, read_set) if (allowed or name != FULL) else (None, None)
        require(is_sound(tree, facts, chosen, required), "An arm returned an invalid Sigstore proof")
        candidates[name] = chosen
    require(candidates[MINIMAL] == exact and
            (exact is not None) == allowed == (identity["frozen_outcome"] == "committed"), "Frozen Sigstore replay differs")
    row = identity | {"record": "p2_case", "outcomes": {k: "committed" if v is not None else "rejected"
                                                       for k, v in candidates.items()},
                      "compares": {key: sorted(v) if v is not None else None for key, v in candidates.items()},
                      "warn_first_changed_order": reordered != tree}
    if exact is not None:
        observations = {arm: [] for arm in WARN_ARMS}
        for rnd in range(WARN_REPEATS):
            for position, arm in enumerate(rotate(WARN_ARMS, rnd), 1):
                selected_tree = reordered if arm == WARN_FIRST else tree
                start = perf_counter_ns()
                keys, trace = selections(arm, selected_tree, facts.__getitem__, required, read_set)
                elapsed = perf_counter_ns() - start
                require(keys == candidates[arm], "Unstable Sigstore witness")
                del trace
                observations[arm].append(elapsed)
                emit(stream, {"record": "p2_selection_trial", "case_id": identity["case_id"], "strategy": arm,
                              "round": rnd + 1, "arm_position": position, "elapsed_ns": elapsed,
                              "elapsed_us": elapsed / 1000, "cmp_len": len(keys)})
        row["samples_ns"] = observations
        if candidates[WARN_FIRST] != exact:
            row["residual_difference"] = {
                "extra_keys": sorted(candidates[WARN_FIRST] - exact), "missing_keys": sorted(exact - candidates[WARN_FIRST]),
                "reason": "First remaining satisfiable branches at their archived order produce a different support"}
    emit(stream, row)
    return row


def replays(stream):
    bounded_rows, warn_rows = [], []
    for identity, tree, facts, read_set, required, exact in frozen_cases():
        if tree is None:
            data = {"compared_keys": None, "peak_candidates": None, "fallback_triggered": None, "fallback_reason": None,
                    "witness_cap": 256, "cartesian_pairs": None, "key_difference": None}
        else:
            result = bounded_minimal(tree, facts.__getitem__, required, max_candidates=256)
            require(is_sound(tree, facts, result.compared_keys, required), "Unsound bounded frozen proof")
            data = serialized(result) | {"key_difference": result.compared_keys != exact}
        row = identity | {"record": "p1_frozen", **data}
        bounded_rows.append(row)
        emit(stream, row)
        if identity["project"] == "Sigstore":
            warn_rows.append(warn_replay(stream, identity, tree, facts, read_set, required, exact))
    return bounded_rows, warn_rows


def race(run_id, fixture, change, cap, expected_cas, expected_fallback, expected_truth):
    ident = fixture["id"]
    store = RealEtcd(ENDPOINT, f"/csr-spec-stage3/csr-v2-1-{run_id}/{ident}/{change}/")
    require(store.server_version == "3.5.5", "Run requires real etcd v3.5.5")
    spec = compile_contract(week5.controlled_contract(fixture))
    request = {"request_id": "r1", "action": {"request_id": "r1"}}
    grant = "witness-control"
    frame = {"request": request, "grant": {"id": grant}, "evidence": {}}
    ledger, revoke = spec.ledger.render(frame), spec.revoke.render(frame)
    required = frozenset({ledger, revoke})
    aliases = {alias: template.render(frame) for alias, template in spec.states.items()}
    seed(store, {aliases[name]: value for name, value in fixture["values"].items()})
    read_set = required | set(aliases.values())
    snapshot = store.read(read_set, purpose="commit_snapshot", request="r1")
    eval_rev = store.events[-1]["read_revision"]

    def leaf_facts(cells):
        observed = {alias: cells[key] for alias, key in aliases.items()}
        local_frame = frame | {"state": {alias: cell["value"] for alias, cell in observed.items()}}
        return {name: {"accepted": pred.test(local_frame, observed),
                       "dependencies": [aliases[key] for key in sorted(pred.aliases)]}
                for name, pred in spec.predicates.items()}

    facts = leaf_facts(snapshot)
    result = bounded_minimal(spec.proof, facts.__getitem__, required, max_candidates=cap)
    locks = result.compared_keys
    require(locks is not None and is_sound(spec.proof, facts, locks, required) and
            all(snapshot[key]["rev"] == 0 for key in required) and result.fallback_triggered == expected_fallback,
            "Invalid fixture witness before attempting Txn.If")
    key = aliases[fixture[change]]
    require(snapshot[key]["value"] is True and (key in locks) != expected_cas, "Bad mutation target or compare set")
    compare = {k: snapshot[k]["rev"] for k in locks}
    write(store, {key: False}, "external:controlled_evidence_change", {key: snapshot[key]["rev"]})
    cas = store.txn(compare, {ledger: {"action": request["action"], "grant": grant}}, purpose="release", request="r1")
    seq = store.events[-1]["seq"]
    journal = store.revision_log()
    tx = next(item for item in journal if item["seq"] == seq)
    revisions = {eval_rev, tx["revision"], tx["before_etcd_revision"], store.revision, store.initial_revision}
    historical = {str(rev): store.snapshot(rev)[1] for rev in sorted(revisions)}
    persisted = historical[str(max(revisions))].get(ledger)
    post_allows = week5.truth(spec.proof, leaf_facts(historical[str(tx["before_etcd_revision"])]))
    view = {"case_id": "r1", "grant": grant, "namespace": store.namespace, "full_read_control": False,
            "result": {"outcome": "committed" if cas else "rejected", "compares": compare,
                       "witness_keys": sorted(locks - required), "txn_seq": seq,
                       "gate_snapshot": {"revision": eval_rev, "cells": snapshot}},
            "evidence": {"historical_snapshots": historical, "wire_compares": tx["wire_compares"],
                         "ledger_entry": persisted, "etcd_revision_log": journal}}
    checked = audit(view)
    require(post_allows is expected_truth and cas is expected_cas and
            checked["changed"] == ([] if expected_cas else [key]), "Unexpected bounded CAS behavior")
    return {"record": "p1_real_etcd", "fixture": ident, "mutation_role": change, "mutated_key": key,
            "expected_cas": expected_cas, "cas": cas, "post_mutation_policy_allows": post_allows,
            "unauthorized_write": bool(persisted) and not post_allows,
            "etcd_version": store.server_version, "wire_audit": checked, **serialized(result), **view}


def races(stream, run_id):
    checks = []
    for fixture in week5.controlled_fixtures():
        for change in ("local", "shared"):
            safe = change == "local"
            row = race(run_id, fixture, change, 256, safe, False, safe)
            checks.append(row)
            emit(stream, row)
    declaration, values = synthetic(10)
    large = {"id": "Overflow_D10_Cap64", "proof": declaration, "values": values, "unselected": "b00", "selected": "a00"}
    for change in ("unselected", "selected"):
        row = race(run_id, large, change, 64, change == "unselected", True, True)
        checks.append(row)
        emit(stream, row)
    return checks


def corpus_summary(bounded_rows, warn_rows):
    p1 = {}
    for cohort in ("main", "original_projection_sensitivity"):
        for project in ("Kargo", "Sigstore"):
            trials = [row for row in bounded_rows if (row["project"], row["cohort"]) == (project, cohort)]
            if not trials:
                continue
            evaluated = [row for row in trials if row["fallback_triggered"] is not None]
            require(len(trials) == (26 if project == "Kargo" else 80), "Incomplete bounded frozen corpus")
            label = "Kargo 首轮投影" if cohort != "main" else project
            p1[label] = {"cases": len(trials), "evaluated": len(evaluated), "abstained": len(trials) - len(evaluated),
                         "fallback_false": sum(not row["fallback_triggered"] for row in evaluated),
                         "diff_ids": [row["case_id"] for row in evaluated if row["key_difference"]]}
    scored = [row for row in warn_rows if row["outcomes"][MINIMAL] == "committed"]
    outcomes = {arm: dict(Counter(row["outcomes"][arm] for row in warn_rows)) for arm in WARN_ARMS}
    require(len(warn_rows) == 80 and len(scored) == 49 and
            outcomes[MINIMAL] == {"committed": 49, "rejected": 27, "UNEXPRESSIBLE": 4}, "Wrong frozen Sigstore split")
    p2 = {"outcomes": outcomes,
          "outcome_disagreements": [row["case_id"] for row in warn_rows
                                    if set(row["outcomes"].values()) != {row["frozen_outcome"]}],
          "arms": {}}
    for arm in WARN_ARMS:
        counts = [len(row["compares"][arm]) for row in scored]
        times = [x for row in scored for x in row["samples_ns"][arm]]
        p2["arms"][arm] = {"cmp_mean": mean(counts), "cmp_max": max(counts), "timing_us": week5.timing(times, 1000),
                          "diff_ids": [row["case_id"] for row in scored if row["compares"][arm] != row["compares"][MINIMAL]]}
    p2["residual_differences"] = {row["case_id"]: row["residual_difference"] for row in scored if "residual_difference" in row}
    return p1, p2
