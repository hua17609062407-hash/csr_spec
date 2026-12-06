"""Read and audit paired timing evidence, then compute fixed-seed bootstrap intervals."""

from collections import Counter, defaultdict
from itertools import combinations
from math import ceil
from urllib.request import ProxyHandler, Request, build_opener
import json

import numpy as np

from csr_spec_exp.backends.real_etcd_client import decode_cell, decode_key, encoded
from csr_spec_v2.week1_common import ENDPOINT, require
from csr_spec_v2.week4_duel.bench import STEPS

from .latency import ARMS, COUNTERS, DRAWS, REPLICATES, SEED

MEASURES = ("verdict", "read_set", "lock_set", "cas", "ledger")


def real_ledgers(rows):
    """Read each namespace's persisted ledger after all timing windows close."""
    by_space = defaultdict(list)
    for row in rows:
        by_space[row["evidence"]["namespace"]].append(row)
    gateway = build_opener(ProxyHandler({}))
    for space, trials in by_space.items():
        require(len(trials) == len(STEPS), "Timing namespaces must have one complete replicate")
        prefix = (space + "release_ledger/").encode()
        start, end = encoded(prefix), encoded(prefix[:-1] + bytes([prefix[-1] + 1]))
        payload = json.dumps({"key": start, "range_end": end}).encode()
        req = Request(ENDPOINT + "/v3/kv/range", data=payload, headers={"Content-Type": "application/json"})
        with gateway.open(req, timeout=5) as response:
            result = json.load(response)
        entries = {decode_key(cell)[len(space):]: decode_cell(cell) for cell in result.get("kvs", [])}
        for row in trials:
            e = row["evidence"]
            ledger = entries.pop(f"release_ledger/r{row['step_index'] - 1}", None)
            require(e["version"] == "3.5.5" and e["committed_ledger"] == (ledger["value"] if ledger else None),
                    f"Unexpected persisted timing ledger {space}")
            require((row["outcome"] == "committed") == bool(ledger) == (e["txn_if"] is True),
                    "Timing verdict, CAS and real ledger disagree")
            if ledger:
                require(ledger["rev"] > e["snapshot_revision"], "Ledger predates the commit snapshot")
            row["actual_ledger_entry"] = ledger
        require(not entries, "Unknown real ledger keys in timing fixture")


def identity(row):
    e = row["evidence"]
    ledger = (row["actual_ledger_entry"] or {}).get("value")
    if ledger and row["project"] == "Conforma":
        receipt = row["receipt"]
        fields = ("resolved_digest", "immutable_image", "raw_ec_json_sha256", "policy_sha256", "public_key_sha256")
        require(all(ledger[field] == receipt[field] for field in fields), "Conforma ledger is detached from its receipt")
        # Exact hashes differ across independent ec invocations. All other ledger contents and the hash binding are checked.
        ledger = {key: ("bound_to_this_run_ec_output" if key == "raw_ec_json_sha256" else val)
                  for key, val in ledger.items()}
    return dict(zip(MEASURES, (row["outcome"], sorted(e["snapshot_revisions"]), e["locked_keys"], e["txn_if"], ledger),
                    strict=True))


def parity(rows):
    cells = {(r["project"], r["replicate"], r["step"], r["arm"]): r for r in rows}
    expected = {(p, i, s, arm) for p, reps in REPLICATES.items() for i in range(reps) for s in STEPS for arm in ARMS}
    require(len(rows) == len(cells) == len(expected) and set(cells) == expected, "Incomplete or duplicate paired timing cells")
    deviations = []
    for project, reps in REPLICATES.items():
        for idx in range(reps):
            for step in STEPS:
                group = {arm: identity(cells[project, idx, step, arm]) for arm in ARMS}
                for a, b in combinations(ARMS, 2):
                    delta = {key: [group[a][key], group[b][key]] for key in MEASURES if group[a][key] != group[b][key]}
                    if delta:
                        deviations.append({"project": project, "replicate": idx, "step": step, "arms": [a, b], "delta": delta})
    return deviations


def cold_cycles(rows):
    cells = defaultdict(list)
    for row in rows:
        cells[row["project"], row["arm"], row["cycle"]].append(row)
    observed = {}
    for (project, arm, cycle), records in cells.items():
        actual = [sum(r[key] for r in records) for key in COUNTERS[:3]]
        expected = ([24, 24, 32] if arm == ARMS[2] else [8, 8, 0]) if project == "Conforma" else [0, 0, 0]
        require(len(records) == 24 and actual == expected, "Week 4 cold/hot ratio changed")
        observed.setdefault(project, {}).setdefault(arm, {})[cycle] = dict(zip(COUNTERS[:3], actual, strict=True))
    return observed


def stats(data, draws, include_p99):
    """Rows are whole six-step replicates with a fixed mask for committed CAS calls."""
    flat = data.flatten()
    boot = data[draws].reshape(len(draws), -1)
    pct = [("p50", .5), ("p95", .95)] + ([("p99", .99)] if include_p99 else [])
    output = {"n": len(flat)}
    for name, q in pct:
        if q == .5:
            observed, simulated = np.median(flat), np.median(boot, axis=1)
        else:
            rank = ceil(q * len(flat)) - 1
            observed, simulated = np.partition(flat, rank)[rank], np.partition(boot, rank, axis=1)[:, rank]
        output[name] = {"ms": float(observed), "ci95": np.quantile(simulated, [.025, .975]).tolist()}
    return output


def paired(data, other, draws):
    differences = data - other
    values = np.median(differences[draws].reshape(len(draws), -1), axis=1)
    return {"n": int(differences.size), "ms": float(np.median(differences)),
            "ci95": np.quantile(values, [.025, .975]).tolist()}


def summarize(rows):
    rng = np.random.default_rng(SEED)
    cells = {(r["project"], r["arm"], r["replicate"], r["step"]): r for r in rows}
    output = {}
    for project, reps in REPLICATES.items():
        samples = {}
        sums = {}
        draws = rng.integers(0, reps, size=(DRAWS, reps))
        for arm in ARMS:
            blocks = [[cells[project, arm, i, step] for step in STEPS] for i in range(reps)]
            mask = [[r["evidence"]["txn_ms"] is not None for r in block] for block in blocks]
            require(all(m == mask[0] for m in mask) and mask[0] == [True] * 4 + [False] * 2,
                    "Timing fixture CAS selection changed")
            samples[arm] = {"end_to_end": np.array([[r["elapsed_ms"] for r in block] for block in blocks]),
                            "txn_if": np.array([[r["evidence"]["txn_ms"] for r in block if r["evidence"]["txn_ms"] is not None]
                                                for block in blocks])}
            sums[arm] = {key: sum(r[key] for block in blocks for r in block) for key in COUNTERS}
        output[project] = {"arms": {arm: {"counts": sums[arm]} | {
            metric: stats(values, draws, include_p99=reps == 20) for metric, values in series.items()}
            for arm, series in samples.items()}, "paired": {
            arm: {metric: paired(values, samples[arm][metric], draws) for metric, values in samples[ARMS[0]].items()}
            for arm in ARMS[1:]}}
    return output
