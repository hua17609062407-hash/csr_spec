"""Real etcd load with bounded retries, revision readback, and round-level uncertainty."""

from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import dataclass
from math import ceil
from random import Random
from statistics import mean, median
from threading import Event, Thread
from time import perf_counter, perf_counter_ns

from csr_spec_v2.week2_kargo.pass1 import checked_inputs as kargo_inputs
from csr_spec_v2.week2_kargo.posthoc import corrected
from csr_spec_v2.week3_sigstore.pass1 import checked_inputs as sig_inputs, normalized

from . import cases, e1, e4, planning as p
from .common import emit, require
from .independent_spec_v3 import eval_wire_cmp, invariants, unpack_wire

SEED = 20270310
THREADS = (1, 4, 16)
ROUNDS = 5
REQUESTS = 48
MAX_RETRIES = 3
LOAD_ARMS = {"Full_ReadSet": (p.FULL, p.MIN), "Auth_Only_Witness": (p.AUTH, p.MIN),
             "AuthExport_First": (p.CSR, p.FIRST), "AuthExport_BoundedMin": (p.CSR, p.BOUNDED)}


def frequency():
    kargo = [corrected(raw) for raw in kargo_inputs()]
    sigstore = [normalized(raw) for raw in sig_inputs()]

    def repeated(values):
        return len(values) != len(set(values))

    kargo_shared = sum(repeated([source for rule in case["stage"]["requested"] for source in rule["stages"]])
                       for case in kargo)
    sigstore_shared = sum(repeated([a for image in case["layout"]["images"]
                                   for group in image["groups"] for a in group["authorities"]]) for case in sigstore)
    return {"Kargo": {"sharing": kargo_shared, "cases": len(kargo)},
            "Sigstore": {"sharing": sigstore_shared, "cases": len(sigstore)},
            "definition": "Same upstream evidence key appears in two policy branches. Shared input context and control keys excluded."}


@dataclass
class Load:
    label: str
    case: cases.Case
    modes: tuple
    interval: float
    update: object


def configurations(platform):
    kargo = next(case for case in platform if case.id == "K014")
    warn = next(case for case in platform if case.id == "V3S06")
    raw = deepcopy(e4.fixtures()[3])
    declaration = raw["contract"]
    declaration["contract_id"] = "v3_shared_hotspot"
    declaration["justification"] = {"all_of": [{"any_of": [{"ref": "a"}, {"ref": "b"}]},
                                                  {"any_of": [{"ref": "c"}, {"ref": "b"}]}]}
    values = {key: True for key in ("/fixture/a", "/fixture/b", "/fixture/c", "/fixture/d")}
    shared = cases.Case("Controlled", "shared_fixture", "native_supplement", {"request": raw["request"], "snapshot": values},
                        declaration, {}, "constructed_contention")
    sibling = "/kargo/upstream/u0"
    warn_key = next(key for key in warn.values if key.endswith("p1_a0"))
    return (
        Load("C_unused_sibling", kargo, (p.O0,), .002,
             lambda i: {sibling: kargo.values[sibling] | {"verified_at": f"transient-{i % 2}"}}),
        Load("C_warn_churn", warn, (p.O0, p.O2, p.O3_STATIC, p.O3_WITNESS), .002,
             lambda i: {warn_key: warn.values[warn_key] | {"verified": bool(i % 2)}}),
        Load("C_export_churn", kargo, (p.O2,), .006,
             lambda i: {cases.PROVENANCE: {"ref": f"ticket-{i % 2}"}}),
        Load("C_shared_hotspot:nonshared_hot", shared, (p.O0,), .002,
             lambda i: {"/fixture/a": True, **({"/fixture/b": True} if i % 8 == 0 else {})}),
        Load("C_shared_hotspot:shared_hot", shared, (p.O0,), .002,
             lambda i: {"/fixture/b": True, **({"/fixture/a": True, "/fixture/c": True} if i % 8 == 0 else {})}),
    )


def percentile(values, quantile):
    return sorted(values)[max(0, ceil(quantile * len(values)) - 1)]


def load_round(store, mode, load, arm, concurrency, order):
    case = load.case
    arm, strategy = LOAD_ARMS[arm]
    stop = Event()
    ready = Event()
    start = Event()
    writer_result = {"updates": 0}
    writer_faults = []

    def churn():
        try:
            seq = 0
            while not stop.is_set():
                store.change(load.update(seq))
                seq += 1
                ready.set()
                stop.wait(load.interval)
            writer_result["updates"] = seq
        except Exception as error:
            writer_faults.append(error)
            ready.set()

    def worker(ids):
        engine = p.Engine(case, mode, arm, strategy)
        completed = []
        start.wait()
        for number in ids:
            identifier = f"r{number}"
            req = e4.with_id(case.request, identifier)
            began = perf_counter_ns()
            attempts = []
            for retry in range(MAX_RETRIES + 1):
                revision, snapshot = store.snapshot()
                result, body, fallback = engine.plan(snapshot, revision, req)
                if body is None:
                    attempts.append({"read_rev": revision, "S": snapshot, "wire": None, "CAS": None,
                                     "result": result["outcome"], "fallback": fallback})
                    break
                wire, cas, txrev = p.submit(body, store)
                attempts.append({"read_rev": revision, "S": snapshot, "wire": wire, "CAS": cas, "commit_rev": txrev,
                                 "result": "committed" if cas else "cas_failed", "fallback": fallback})
                if cas:
                    break
            completed.append({"request": req, "attempts": attempts, "e2e_ns": perf_counter_ns() - began})
        return completed

    writer = Thread(target=churn)
    with ThreadPoolExecutor(max_workers=concurrency) as executor:
        futures = [executor.submit(worker, order[index::concurrency]) for index in range(concurrency)]
        writer.start()
        try:
            require(ready.wait(10) and not writer_faults, "Competition writer failed to initialize")
            started = perf_counter()
            start.set()
            completed = [record for future in futures for record in future.result()]
            elapsed = perf_counter() - started
        finally:
            start.set()
            stop.set()
            writer.join(timeout=15)
            require(not writer.is_alive() and not writer_faults, "Competition writer failed during the round")
    return completed, elapsed, writer_result


def assess_round(stream, store, case, mode, settings, completed, elapsed, churn):
    snapshots = {}
    counts = Counter()
    latencies = []

    def snapshot(rev):
        if rev not in snapshots:
            _, snapshots[rev] = store.snapshot(rev)
        return snapshots[rev]

    for trial in completed:
        measured = trial["e2e_ns"] / 1e6
        latencies.append(measured)
        req = trial["request"]
        for trial_attempt in trial["attempts"]:
            wire = trial_attempt["wire"]
            if wire is None:
                counts["rejected_before_cas"] += 1
                continue
            cas = trial_attempt["CAS"]
            commit_rev = trial_attempt["commit_rev"]
            T = snapshot(commit_rev - int(cas))
            S = trial_attempt.pop("S")
            rev = trial_attempt["read_rev"]
            expected = p.expected(case, mode, S, T, rev, req)
            compare, branches, valid = unpack_wire(wire, store.namespace)
            require(eval_wire_cmp(compare, p.pack_state(T)) == cas, "Historical etcd readback disagrees with CAS")
            final = snapshot(commit_rev)
            delta = {key: item["value"] for key, item in final.items() if item != T.get(key)}
            flags = invariants(case.contract, expected, p.pack_state(T), cas,
                               branches["success"], branches["failure"], valid, delta)
            stale = "I2_strict" in flags
            good = cas and not flags
            spurious = not cas and expected["allows_commit"] and (
                p.expected(case, mode, S, S, rev, req)["ledger_value"] == expected["ledger_value"])
            counts.update(cas_attempts=1, failed_CAS=not cas, successful_CAS=cas,
                          safe_valid=good, stale_export_commits=stale, spurious_abort=spurious)
            if good:
                counts["retries_valid"] += len(trial["attempts"]) - 1
            counts.update(flags)
            trial_attempt.update({"authorizes_T": expected["allows_commit"], "planned_then": branches["success"],
                                  "expected_ledger": expected["ledger_value"], "readback_delta": delta,
                                  "violations": flags, "spurious_abort": spurious})
        emit(stream, "e3_request", **settings, **trial)
    result = settings | {"requests": len(completed), "seconds": elapsed, "background_writes": churn["updates"],
                         "counts": counts, "safe_goodput": counts["safe_valid"] / elapsed,
                         "spurious_abort_rate": counts["spurious_abort"] / max(1, counts["cas_attempts"]),
                         "mean_retries_per_valid_commit": counts["retries_valid"] / max(1, counts["safe_valid"]),
                         "e2e_p50_ms": percentile(latencies, .50), "e2e_p95_ms": percentile(latencies, .95)}
    emit(stream, "e3_round", **result)
    return result


def aggregate(rounds):
    grouped = defaultdict(list)
    for row in rounds:
        grouped[row["mode"], row["arm"], row["concurrency"], row["pressure"]].append(row)
    stats = []
    metrics = ("safe_goodput", "spurious_abort_rate", "mean_retries_per_valid_commit", "e2e_p50_ms", "e2e_p95_ms")
    for (mode, arm, concurrency, pressure), rows in sorted(grouped.items()):
        require(len(rows) == ROUNDS, "Round count differs from preregistration")
        cell = {"mode": mode, "arm": arm, "concurrency": concurrency, "pressure": pressure, "rounds": len(rows)}
        totals = Counter()
        for row in rows:
            totals.update(row["counts"])
        cell["counts"] = totals
        for metric in metrics:
            values = [row[metric] for row in rows]
            rng = Random(SEED)
            means = [mean(rng.choices(values, k=ROUNDS)) for _ in range(4000)]
            cell[metric] = {"mean": mean(values), "median": median(values),
                            "ci95": [percentile(means, .025), percentile(means, .975)]}
        stats.append(cell)
    return stats


def run(stream, run_id, platform):
    stats = frequency()
    emit(stream, "e3_shared_key_frequency", **stats)
    rounds = []
    configured = [(load, mode, arm, n, i) for load in configurations(platform) for mode in load.modes
                  for arm in LOAD_ARMS for n in THREADS for i in range(ROUNDS)]
    Random(SEED).shuffle(configured)
    for index, (load, mode, arm, n, i) in enumerate(configured, 1):
        store = p.Live(e1.namespace(run_id, "e3", index))
        store.seed(load.case.values)
        order = list(range(1, REQUESTS + 1))
        Random(SEED + i).shuffle(order)
        completed, elapsed, churn = load_round(store, mode, load, arm, n, order)
        settings = {"mode": mode, "arm": arm, "concurrency": n, "round": i + 1,
                    "pressure": load.label, "origin": load.case.origin, "case": load.case.id,
                    "background_pause_seconds": load.interval}
        rounds.append(assess_round(stream, store, load.case, mode, settings, completed, elapsed, churn))
        if index % 60 == 0:
            stream.flush()
            print(f"E3 {index}/{len(configured)} independent rounds", flush=True)
    result = {"shared_key_frequency": stats, "configs": aggregate(rounds), "rounds": len(rounds),
              "requests": sum(row["requests"] for row in rounds)}
    emit(stream, "e3_summary", **result)
    return result
