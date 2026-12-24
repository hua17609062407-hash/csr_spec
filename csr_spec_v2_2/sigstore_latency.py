"""Balanced timing diagnostics over the frozen six-step Sigstore fixture."""

from collections import Counter, defaultdict
from base64 import b64decode
from http.client import HTTPConnection
from itertools import permutations
from random import Random
from statistics import median
from time import perf_counter_ns, sleep
from unittest.mock import patch
from uuid import uuid4
from urllib.request import ProxyHandler, build_opener
import json
import math

import numpy as np

from csr_spec_exp.backends.real_etcd_client import RealEtcd
from csr_spec_v2.week1_common import ENDPOINT, ROOT, emit, require, sha
from csr_spec_v2.week2_kargo.native_capture import now, save
from csr_spec_v2.week3_sigstore.pass1 import nested_declaration, nested_fixture
from csr_spec_v2.week4_duel import bench
from csr_spec_v2_1 import latency, metrics

from . import archive

RAW = archive.STORE / "v2_capture.jsonl"
LOCK = archive.STORE / "v2_design.lock.json"
SEAL = archive.STORE / "v2_capture.lock.json"
ARMS, STEPS = bench.ARMS, bench.STEPS
SEED, DRAWS = 20270310, 10000
GROUPS = {"V2-A": (4, 0), "V2-B": (2, .120)}
DEFAULT_SOURCE = "https://github.com/etcd-io/etcd/blob/v3.5.5/server/mvcc/backend/backend.go#L31-L34"


def server_metrics():
    opener = build_opener(ProxyHandler({}))
    with opener.open(ENDPOINT + "/metrics", timeout=4) as source:
        return {line.split()[0]: float(line.split()[1])
                for line in source.read().decode().splitlines()
                if line.startswith(("etcd_disk_backend_commit_duration_seconds_count ",
                                    "etcd_disk_backend_commit_duration_seconds_sum ",
                                    "etcd_disk_wal_fsync_duration_seconds_count ",
                                    "etcd_disk_wal_fsync_duration_seconds_sum "))}


def schedules():
    rng = Random(SEED)
    result = {}
    for name, (n, gap) in GROUPS.items():
        orders = list(permutations(ARMS)) * n
        rng.shuffle(orders)
        result[name] = {"orders": orders, "gap_seconds": gap}
    return result


class Observer:
    """Count actual socket connects and tag each gateway request."""

    def __init__(self, stream):
        self.stream = stream
        self.calls = []
        self.connects = 0
        self.mark = 0

    def request(self, instance, path, body=None):
        prior = self.connects
        start = perf_counter_ns()
        response = self.original_request(instance, path, body)
        end = perf_counter_ns()
        body = body or {}
        operations = body.get("success", [])
        self.calls.append({"path": path, "start_ns": start, "elapsed_ns": end-start,
                           "connects": self.connects-prior,
                           "ranges": sum("request_range" in op for op in operations),
                           "puts": sum("request_put" in op for op in operations),
                           "put_value_bytes": sum(len(b64decode(op["request_put"]["value"])) for op in operations
                                                  if "request_put" in op),
                           "compare_count": len(body.get("compare", [])),
                           "server_revision": response.get("header", {}).get("revision")})
        return response

    def connect(self, instance):
        self.connects += 1
        return self.original_connect(instance)

    def write(self, s):
        if not s.strip():
            return
        row = json.loads(s)
        calls = self.calls[self.mark:]
        self.mark = len(self.calls)
        step = STEPS.index(row["step"]) + 1
        tx = [item for item in calls if item["compare_count"] and item["puts"]]
        # The first step includes fixture seeding; the publication is always the last write.
        published = tx[-1] if row["evidence"]["txn_if"] is not None else None
        ledger = row["evidence"]["committed_ledger"]
        byte_count = len(json.dumps(ledger, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()) if ledger else 0
        if published:
            require(published["compare_count"] == len(row["evidence"]["wire_compares"])
                    and published["put_value_bytes"] == byte_count, "Timing wire does not match sampled publication")
        row.update(record="v2_trial", group=self.group, round=self.round, arm_position=self.position,
                   prev_arm=self.prev, prev_global_arm=self.prev_global, step_index=step,
                   wire_compare_count=len(row["evidence"]["wire_compares"] or ()), ledger_bytes=byte_count,
                   release_start_ns=published["start_ns"] if published else None,
                   non_txn_ms=row["elapsed_ms"]-(row["evidence"]["txn_ms"] or 0), gateway_calls=calls)
        emit(self.stream, row)

    def flush(self):
        self.stream.flush()

    def experiment(self, plan):
        self.original_request, self.original_connect = RealEtcd._request, HTTPConnection.connect
        put = self.request
        dial = self.connect
        previous = None
        model = nested_fixture("latency")
        declaration = nested_declaration(model)
        with patch.object(RealEtcd, "_request", lambda client, path, body=None: put(client, path, body)), \
             patch.object(HTTPConnection, "connect", lambda client: dial(client)), \
             patch.object(bench, "timings", latency.observe_timings):
            for name, group in plan.items():
                before = server_metrics()
                self.group = name
                for self.round, order in enumerate(group["orders"], 1):
                    for self.position, arm in enumerate(order, 1):
                        self.prev = order[self.position - 2] if self.position > 1 else None
                        self.prev_global = previous
                        self.calls, self.mark = [], 0
                        bench.local_bench(self, "Sigstore", model, declaration, "/sigstore/a_i0_p0_a0",
                                          "/sigstore/a_i0_p1_a0", self.round - 1, arm)
                        require(self.mark == len(self.calls), "Unlogged backend calls")
                        previous = arm
                        if group["gap_seconds"]:
                            sleep(group["gap_seconds"])
                after = server_metrics()
                emit(self.stream, {"record": "v2_server_metrics", "group": name,
                                   "before": before, "after": after,
                                   "delta": {k: after[k]-v for k,v in before.items() if k in after}})
                print(f"{name} collected {len(group['orders'])*18} attempts", flush=True)


def execute():
    require(not any(p.exists() for p in (RAW, LOCK, SEAL)), "Sigstore diagnosis already captured")
    start = perf_counter_ns()
    baseline = archive.baseline()
    plan = schedules()
    save(LOCK, {"at_utc": now(), "run_id": uuid4().hex, "baseline": baseline,
                "spec_sha256": sha(archive.SPEC), "source_sha256": sha(__import__("pathlib").Path(__file__)),
                "schedule": plan, "seed": SEED, "draws": DRAWS,
                "backend_interval_reference": DEFAULT_SOURCE})
    with RAW.open("x", encoding="utf-8") as stream:
        Observer(stream).experiment(plan)
    require(archive.baseline() == baseline, "Baseline changed during V2")
    save(SEAL, {"plan_sha256": sha(LOCK), "raw_sha256": sha(RAW), "elapsed_s": (perf_counter_ns()-start)/1e9})


def nearest(values):
    ordered = sorted(values)
    return {"p50": median(ordered), "p95": ordered[math.ceil(.95*len(ordered))-1]}


def summarize(data):
    actual = [row for row in data if row["record"] == "v2_trial"]
    rng = np.random.default_rng(SEED)
    result = {}
    for group, (factor, gap) in GROUPS.items():
        group_rows = [r for r in actual if r["group"] == group]
        count = 6*factor
        require(len(group_rows) == count*18, "Wrong V2 sample count")
        lookup = {(r["round"], r["arm"], r["step_index"]): r for r in group_rows}
        require(len(lookup) == len(group_rows), "Duplicate V2 row")
        observed = Counter(tuple(sorted(ARMS, key=lambda arm: lookup[i,arm,1]["arm_position"])) for i in range(1,count+1))
        require(set(observed.values()) == {factor} and len(observed) == 6, "Unbalanced schedule")
        drawn = rng.integers(0, count, size=(DRAWS, count))
        result[group] = {"rows": len(group_rows), "gap_ms": gap*1000, "order_frequencies": [
            {"order": order, "rounds": n} for order,n in sorted(observed.items())], "arms": {}}
        workload_signatures = {}
        for arm in ARMS:
            blocks = [[lookup[i,arm,s] for s in range(1,7)] for i in range(1,count+1)]
            rows = [r for block in blocks for r in block]
            tx_mass = [[r["evidence"]["txn_ms"] for r in block[:4]] for block in blocks]
            require(all(all(x is not None for x in b) for b in tx_mass)
                    and all(r["evidence"]["txn_ms"] is None for b in blocks for r in b[4:]), "Commit mask changed")
            committed = [r for r in rows if r["evidence"]["txn_ms"] is not None]
            signature = [tuple((x["path"],x["connects"],x["ranges"],x["puts"],x["compare_count"]) for x in r["gateway_calls"])
                         for r in blocks[0]]
            require(all(signature == [tuple((x["path"],x["connects"],x["ranges"],x["puts"],x["compare_count"])
                                                     for x in r["gateway_calls"]) for r in b] for b in blocks),
                    "Transport profile varied across replicates")
            workload_signatures[arm] = signature
            strata = {}
            for field in ("arm_position", "prev_arm"):
                bucket = defaultdict(list)
                for r in committed:
                    bucket[str(r[field] if r[field] is not None else "FIRST")].append(r["evidence"]["txn_ms"])
                strata[field] = {k: {"n": len(v), **nearest(v)} for k,v in sorted(bucket.items())}
            spike = [r for r in committed if r["evidence"]["txn_ms"] > 100]
            phase = [x["release_start_ns"] % 100_000_000 for x in spike]
            coherence = abs(sum(complex(math.cos(2*math.pi*p/100e6),math.sin(2*math.pi*p/100e6)) for p in phase)/len(phase)) if phase else None
            result[group]["arms"][arm] = {
                "e2e": metrics.stats(np.array([[r["elapsed_ms"] for r in block] for block in blocks]), drawn, False),
                "txn": metrics.stats(np.array(tx_mass), drawn, False),
                "non_txn_committed": nearest([r["non_txn_ms"] for r in committed]),
                "non_txn_all": nearest([r["non_txn_ms"] for r in rows]), "spike_gt_100_ms": len(spike),
                "spike_phase_coherence": coherence,
                "ledger_bytes": dict(Counter(r["ledger_bytes"] for r in committed)),
                "wire_compares": dict(Counter(r["wire_compare_count"] for r in committed)), "strata": strata,
                "client_snapshot_read_rpcs": sum(sum(item["ranges"]>0 for item in r["gateway_calls"]) for r in rows),
                "new_connections": sum(sum(item["connects"] for item in r["gateway_calls"]) for r in rows)}
        result[group]["identical_client_profiles"] = all(
            workload_signatures[arm] == workload_signatures[ARMS[0]] for arm in ARMS)
    return result


if __name__ == "__main__":
    execute()
