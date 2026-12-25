"""Symmetric contention load, synchronous validation costs, and R3 retry replay."""

from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from random import Random
from statistics import mean, median
from threading import Event, Thread
from time import perf_counter_ns

from csr_spec_v3 import e4, planning as p

from . import independent_wire_decode as wire
from . import transport as io
from . import validator as v
from .common import accumulated, emit, pack, percentile, require

SEED = 20270310
WORKERS = 16
REQUESTS = 48
RETRIES = 3
CHURN_SECONDS = .002
PRESSURES = ("P1_b_hot", "P2_a_hot", "P3_alternating_with_clear")
ARMS = ("O3_Static", "O3_First", "O3_WarnFirst", "O3_BoundedMin", "O3_Handwritten_FixedFail")
SYNC = ("O3_WarnFirst", "O3_WarnFirst_SyncValidator_S_T", "O3_WarnFirst_SyncValidator_FiniteDomain")


class FixedFail:
    """For V3S06, select the first failed group in declaration order."""

    def __init__(self, case):
        self.case = case
        self.capture = p.Capture()

    def plan(self, S, revision, request):
        revs = {key: cell["rev"] for key, cell in S.items()}
        ledger = f"/release_ledger/{request['request_id']}"
        revoke = "/revoked/" + self.case.grant
        layout = "/sigstore/layout"
        required = {ledger, revoke, layout}
        if ledger in S or revoke in S or S[layout]["value"] != request["layout"]:
            return None
        failed = []
        all_authorities = set()
        for image in request["layout"]["images"]:
            key = "/sigstore/" + image["alias"]
            required.add(key)
            image_state = S[key]["value"]
            if not image_state["reference_valid"] or image_state["matching_error"]:
                return None
            for group in image["groups"]:
                require(group["mode"] == "warn", "FixedFail is specific to the V3S06 warning topology")
                authors = {"/sigstore/" + name for name in group["authorities"]}
                all_authorities |= authors
                if not any(S[name]["value"]["verified"] for name in authors):
                    failed.append(authors)
        guard = required | (failed[0] if failed else all_authorities)
        value = {"action": request["action"], "grant": self.case.grant, "has_any_warning": bool(failed)}
        self.capture.begin(S, revision)
        self.capture.txn({name: revs.get(name, 0) for name in guard}, {ledger: value}, purpose="release")
        return self.capture.body


def planner(case, arm):
    if arm == "O3_Handwritten_FixedFail":
        return FixedFail(case).plan
    strategy = {"O3_Static": p.MIN, "O3_First": p.FIRST, "O3_WarnFirst": p.WARN, "O3_BoundedMin": p.BOUNDED}.get(arm, p.WARN)
    engine = p.Engine(case, p.O3_STATIC if arm == "O3_Static" else p.O3_WITNESS, p.CSR, strategy)
    return lambda cells, rev, req: engine.plan(cells, rev, req)[1]


def warning_keys(case):
    rules = tuple(case.exports["warn_flags"].values())
    require(len(rules) == 2 and all(rule["op"] == "any_verified" and len(rule["keys"]) == 1 for rule in rules),
            "Expected two single-authority warning groups")
    a, b = (rule["keys"][0] for rule in rules)
    require(not case.values[a]["verified"] and not case.values[b]["verified"], "Expected initially failed warning groups")
    return a, b


def writer_values(case, pressure, n):
    a, b = warning_keys(case)
    if pressure in PRESSURES[:2]:
        key = b if pressure == PRESSURES[0] else a
        flags = {key: bool(n % 2)}
    else:
        states = ({a: False, b: False}, {a: True}, {a: False},
                  {b: True}, {b: False}, {a: True, b: True}, {a: False, b: False})
        flags = states[n % len(states)]
    return {key: case.values[key] | {"verified": passed} for key, passed in flags.items()}


@dataclass
class Attempt:
    S: dict
    rev: int
    receipt: io.Receipt
    validator_ns: int


def worker(store, case, arm, numbers, begin):
    do_plan = planner(case, arm)
    completed = []
    begin.wait()
    for number in numbers:
        req = e4.with_id(case.request, f"r{number}")
        ref = v.Reference(case.id, case, p.O3_WITNESS, req)
        started = perf_counter_ns()
        attempts = []
        for _ in range(RETRIES + 1):
            rev, S, _ = store.snapshot()
            model = do_plan(S, rev, req)
            require(model is not None, "A V3S06 request produced no plan")
            check_ns = 0
            if "_SyncValidator" in arm:
                begin_check = perf_counter_ns()
                plan = wire.transaction(pack(model), p.MODELED)
                if arm.endswith("_S_T"):
                    _, T, _ = store.snapshot()
                    flags = v.specified_pair(plan, ref, S, T, rev)
                else:
                    axes = v.warning_axes(ref, S, rev)
                    flags, _, _ = v.future_domain(plan, ref, S, axes, rev)
                require(not flags, "A legitimate O3 plan failed synchronous validation")
                check_ns = perf_counter_ns() - begin_check
            receipt = store.submit(model)
            attempts.append(Attempt(S, rev, receipt, check_ns))
            if receipt.passed:
                break
        completed.append((ref, perf_counter_ns() - started, attempts))
    return completed


def run_round(store, case, arm, pressure, order):
    begin, stop, ready = Event(), Event(), Event()
    bg_revisions = []
    bg_problems = []

    def churn():
        try:
            n = 0
            while not stop.is_set():
                observation = store.change(writer_values(case, pressure, n))
                bg_revisions.append((perf_counter_ns(), observation))
                ready.set()
                stop.wait(CHURN_SECONDS)
                n += 1
        except Exception as exc:
            bg_problems.append(exc)
            ready.set()

    background = Thread(target=churn)
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        pending = [pool.submit(worker, store, case, arm, order[i::WORKERS], begin) for i in range(WORKERS)]
        background.start()
        try:
            require(ready.wait(15) and not bg_problems, "Background writer failed during startup")
            start = perf_counter_ns()
            begin.set()
            completed = [row for result in pending for row in result.result()]
            end = perf_counter_ns()
        finally:
            begin.set()
            stop.set()
            background.join(timeout=20)
    require(not background.is_alive() and not bg_problems, "Background writer failed")
    active = [event for instant, event in bg_revisions if start <= instant <= end]
    return completed, (end - start) / 1e9, active


def audit_round(stream, store, case, marks, completed, elapsed, background):
    cache = {}
    count = Counter()
    latencies = []
    checks = []
    a, b = warning_keys(case)

    def at(rev):
        if rev not in cache:
            cache[rev] = store.snapshot(rev)[1]
        return cache[rev]

    for ref, elapsed_ns, attempts in completed:
        latencies.append(elapsed_ns / 1e6)
        accepted = False
        details = []
        for index, attempt in enumerate(attempts):
            receipt = attempt.receipt
            T = at(receipt.before_revision)
            actual = store.observe(receipt, T, at(receipt.revision))
            expected = ref.at(attempt.S, T, attempt.rev)
            flags = v.flags(receipt.plan, expected, T, ref.commitment)
            fresh = receipt.passed and not flags
            stale = "I2_strict" in flags
            ledger = expected["controls"]["ledger"]
            same_value = receipt.plan.then.get(ledger) == expected["ledger_value"]
            spurious = not receipt.passed and expected["allows_commit"] and same_value
            cleared = all(T[key]["value"]["verified"] for key in (a, b))
            count.update(cas_attempts=1, safe_commits=int(fresh), stale_commits=int(stale),
                         spurious_aborts=int(spurious), first_try=int(index == 0 and fresh),
                         other_bad_commits=int(receipt.passed and bool(flags) and not stale),
                         cleared_attempts=int(cleared), cleared_commits=int(cleared and fresh))
            accepted |= fresh
            if attempt.validator_ns:
                checks.append(attempt.validator_ns / 1e6)
            details.append({"attempt": index + 1, "S_rev": attempt.rev, "T_rev": receipt.before_revision,
                            "flags": flags, "observed_writes": actual, "expected": expected["ledger_value"],
                            "readback_verified": True, "validator_ns": attempt.validator_ns,
                            "spurious_abort": spurious, "warnings_cleared": cleared, **receipt.record()})
        count["completed"] += int(accepted)
        count["retry_exhausted"] += int(len(attempts) == RETRIES + 1 and not attempts[-1].receipt.passed)
        emit(stream, "b1_request", **marks, request=ref.request["request_id"],
             e2e_ms=latencies[-1], safe_completed=accepted, attempts=details)
    row = marks | {"counts": dict(count), "requests": len(completed), "seconds": elapsed,
                   "safe_goodput": count["safe_commits"] / elapsed, "background_count": len(background),
                   "bg_writes_per_s": len(background) / elapsed,
                   "p95_ms": percentile(latencies, .95),
                   "background_revisions": [receipt.revision for receipt in background]}
    emit(stream, "b1_round", **row)
    return row, latencies, checks


def summarize(samples):
    groups = defaultdict(list)
    for row, samples_ms, checks in samples:
        groups[row["panel"], row["pressure"], row["arm"]].append((row, samples_ms, checks))
    result = []
    for (panel, pressure, arm), entries in sorted(groups.items()):
        rows, samples_ms, checks_ms = zip(*entries)
        totals = accumulated(row["counts"] for row in rows)
        rates = [row["safe_goodput"] for row in rows]
        latencies = [latency for group in samples_ms for latency in group]
        validators = [elapsed for group in checks_ms for elapsed in group]
        rng = Random(SEED)
        resampled = [mean(rng.choices(rates, k=len(rows))) for _ in range(4000)]
        result.append({
            "panel": panel, "pressure": pressure, "arm": arm, "rounds": len(rows),
            "requests": len(latencies), "counts": totals,
            "bg_writes_per_s": sum(r["background_count"] for r in rows) / sum(r["seconds"] for r in rows),
            "goodput_mean": mean(rates), "goodput_median": median(rates),
            "goodput_ci95": [percentile(resampled, .025), percentile(resampled, .975)],
            "e2e_p50_ms": percentile(latencies, .5), "e2e_p95_ms": percentile(latencies, .95),
            "round_p95_mean_ms": mean(row["p95_ms"] for row in rows),
            "sync_validator_p50_ms": percentile(validators, .5) if validators else None,
            "sync_validator_p95_ms": percentile(validators, .95) if validators else None,
        })
    return result


def throughput(stream, data, run):
    case = data.cases["V3S06"]
    trials = []
    sequence = 0
    rng = Random(SEED)
    for panel, pressures, rounds, arms in (("symmetric", PRESSURES, 10, ARMS),
                                          ("synchronous", PRESSURES[:1], 5, SYNC)):
        for pressure in pressures:
            for round_no in range(1, rounds + 1):
                order = list(range(1, REQUESTS + 1))
                Random(SEED + round_no).shuffle(order)
                traversal = list(arms)
                rng.shuffle(traversal)
                for position, arm in enumerate(traversal, 1):
                    sequence += 1
                    marks = {"panel": panel, "pressure": pressure, "arm": arm,
                             "round": round_no, "position": position}
                    store = io.Store(io.namespace(run, "b1", sequence))
                    store.change(case.values)
                    completed, elapsed, bg = run_round(store, case, arm, pressure, order)
                    trials.append(audit_round(stream, store, case, marks, completed, elapsed, bg))
                if round_no % 5 == 0:
                    stream.flush()
                    print(f"B1 {panel}/{pressure} {round_no}/{rounds}", flush=True)
    return summarize(trials)


def source(row):
    if row["case"] == "S006_reverse":
        return "Sigstore_S006_reverse"
    if row["platform"] == "Sigstore":
        return "Sigstore_frozen_upstream" if row["origin"] == "native_upstream" else "Sigstore_supplement"
    if row["platform"] == "Kargo":
        return "Kargo_K014_promotion_basis" if row["intervention"] == "native_promotion_basis" else "Kargo_external"
    return "Conforma_external"


def retry(stream, data, run):
    grouped = defaultdict(list)
    for i, item in enumerate(data.retries, 1):
        name = source(item)
        case = data.cases[item["case"]]
        store = io.Store(io.namespace(run, "b2", i))
        store.change(case.values)
        engine = p.Engine(case, p.O2, p.CSR, p.BOUNDED)
        reference = v.Reference(case.id, case, p.O2, case.request)
        initial_rev, initial, _ = store.snapshot()
        baseline = engine.plan(initial, initial_rev)[1]
        require(baseline is not None, "The original R3 input had no first plan")
        for update in item["mutations"]:
            store.change(update)
        t_rev, T, _ = store.snapshot()
        first = store.submit(baseline)
        _, first_after, _ = store.snapshot(first.revision)
        zero = not first.passed and not store.observe(first, T, first_after)
        before_retry = perf_counter_ns()
        rev, reread, _ = store.snapshot()
        new_plan = engine.plan(reread, rev)[1]
        require(new_plan is not None, "The refreshed R3 state rejected before CAS")
        second = store.submit(new_plan)
        rebuild_ms = (perf_counter_ns() - before_retry) / 1e6
        require(second.before_revision == rev and t_rev == rev, "Unexpected R3 revision advancement")
        _, final, readback_raw = store.snapshot(second.revision)
        actual = store.observe(second, reread, final)
        expected = reference.at(reread, reread, rev)
        flags = v.flags(second.plan, expected, reread, p.O2)
        fresh = second.passed and not flags and actual == expected["writes"]
        evidence = {"fixture": case.id, "source": name, "intervention": item["intervention"],
                    "first": first.record(), "second": second.record(), "first_zero_write_abort": zero,
                    "safe_completed": fresh, "refresh_ms": rebuild_ms,
                    "stale": "I2_strict" in flags, "flags": flags, "readback": readback_raw.decode(),
                    "expected": expected["writes"], "observed": actual}
        emit(stream, "b2_retry", **evidence)
        grouped[name].append(evidence)
    return [{"source": name, "trials": len(rows),
             "zero_write_aborts": sum(row["first_zero_write_abort"] for row in rows),
             "safe_completed": sum(row["safe_completed"] for row in rows),
             "readbacks_without_stale": sum(row["second"]["CAS"] and not row["stale"] for row in rows),
             "stale_commits": sum(row["stale"] for row in rows),
             "retry_p50_ms": percentile([row["refresh_ms"] for row in rows], .50),
             "retry_p95_ms": percentile([row["refresh_ms"] for row in rows], .95)}
            for name, rows in sorted(grouped.items())]
