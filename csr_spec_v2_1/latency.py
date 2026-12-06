"""Extend the exact Week 4 timing harness with more paired runs."""

from base64 import b64decode
from pathlib import Path
from time import perf_counter
from unittest.mock import patch
from uuid import uuid4
import json
import os
import platform
import subprocess
import sys
from urllib.request import ProxyHandler, Request, build_opener

import numpy as np

from csr_spec_exp.backends.real_etcd_client import decode_cell, decode_key, encoded
from csr_spec_v2.week1_common import ENDPOINT, ROOT, emit, require, sha
from csr_spec_v2.week2_kargo.mapping import upstream_key
from csr_spec_v2.week2_kargo.native_capture import save, now
from csr_spec_v2.week3_sigstore.pass1 import nested_declaration, nested_fixture
from csr_spec_v2.week4_duel import bench

from . import archive

STORE = archive.STORE
RAW = STORE / "p3_capture.jsonl"
LOCK = STORE / "p3_design.lock.json"
CAPTURE = STORE / "p3_capture.lock.json"
ARMS = bench.ARMS
REPLICATES = {"Conforma": 16, "Kargo": 20, "Sigstore": 20}
SEED = 20270310
DRAWS = 10_000
COUNTERS = ("ec_calls", "bandit_calls", "tool_repeats", "predicate_evaluations", "predicate_repeats")


def environment():
    version = subprocess.check_output([sys.executable, "-m", "bandit", "--version"], text=True,
        env=os.environ | {"PYTHONPATH": str(bench.STORE / "tools"), "PYTHONDONTWRITEBYTECODE": "1"}).splitlines()[0]
    require(version.split()[-1] == "1.9.2", f"Unexpected Bandit version: {version}")
    return {"python": sys.version.split()[0], "numpy": np.__version__, "platform": platform.platform(),
            "bandit": "1.9.2", "pid_affinity_count": len(os.sched_getaffinity(0)),
            "cpu": next((line.split(":", 1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
                         if line.startswith("model name")), None)}


def observe_timings(store, result):
    """Capture read and CAS identities after the unchanged timing region."""
    evidence = bench_timings(store, result)
    wire = evidence["wire_compares"] or []
    if wire:
        keys = {}
        for item in wire:
            key = b64decode(item["key"], validate=True).decode()
            require(item["target"] == "MOD" and item["result"] == "EQUAL" and key.startswith(store.namespace),
                    "Unexpected timing-arm wire compare")
            keys[key[len(store.namespace) - 1:]] = int(item["mod_revision"])
        require(len(keys) == len(wire) and keys == result["compares"] and
                all(evidence["snapshot_revisions"][key] == rev for key, rev in keys.items()),
                "Timing-arm compare does not match the snapshot")
    return evidence | {"namespace": store.namespace, "version": store.server_version,
                       "snapshot_revision": result["gate_snapshot"]["revision"], "txn_seq": result["txn_seq"]}


bench_timings = bench.timings


class CaptureRows:
    """Record metadata around unchanged Week 4 timing calls."""

    def __init__(self, stream):
        self.stream = stream
        self.order = ()

    def write(self, data):
        if not data.strip():
            return
        row = json.loads(data)
        require(row["record"] == "w4_latency", "Unexpected producer row")
        row.update(record="p3_latency", round=row["replicate"] + 1,
                   cycle=row["replicate"] // 4 + 1, cycle_position=row["replicate"] % 4 + 1,
                   arm_order=list(self.order), arm_position=self.order.index(row["arm"]) + 1,
                   step_index=bench.STEPS.index(row["step"]) + 1)
        emit(self.stream, row)

    def flush(self):
        self.stream.flush()


def execute():
    require(not any(path.exists() for path in (RAW, LOCK, CAPTURE)), "P3 already has a capture")
    baseline = archive.baseline()
    env = environment()
    model_k, model_s = bench.kargo_fixture("latency"), nested_fixture("latency")
    STORE.mkdir(exist_ok=True)
    save(LOCK, {"at_utc": now(), "specification_sha256": sha(archive.SPEC), "baseline": baseline,
                "sources": archive.source_pins(sys.modules[__name__], archive),
                "replicates_per_arm": REPLICATES, "steps": bench.STEPS, "arms": ARMS,
                "bootstrap": {"seed": SEED, "draws": DRAWS, "unit": "paired six-step replicate block"},
                "environment": env, "run_id": uuid4().hex,
                "timing_window": "unchanged Week 4 bench.local_bench and bench.conforma_bench"})
    start = perf_counter()
    project_times = {name: 0.0 for name in REPLICATES}
    with RAW.open("x", encoding="utf-8") as stream, bench.native_worker(STORE) as (ready, call):
        emit(stream, {"record": "p3_toolchain", "toolchain": ready, "environment": env})
        sink = CaptureRows(stream)
        with patch.object(bench, "timings", observe_timings):
            for replicate in range(max(REPLICATES.values())):
                offset = replicate % len(ARMS)
                sink.order = ARMS[offset:] + ARMS[:offset]
                for arm in sink.order:
                    mark = perf_counter()
                    bench.local_bench(sink, "Kargo", model_k, bench.kargo_decl(model_k), upstream_key(0), upstream_key(1),
                                      replicate, arm)
                    project_times["Kargo"] += perf_counter() - mark
                    mark = perf_counter()
                    bench.local_bench(sink, "Sigstore", model_s, nested_declaration(model_s), "/sigstore/a_i0_p0_a0",
                                      "/sigstore/a_i0_p1_a0", replicate, arm)
                    project_times["Sigstore"] += perf_counter() - mark
                    if replicate < REPLICATES["Conforma"]:
                        mark = perf_counter()
                        bench.conforma_bench(sink, ready, call, replicate, arm)
                        project_times["Conforma"] += perf_counter() - mark
                if (replicate + 1) % 4 == 0:
                    print(f"P3 completed round {replicate + 1}/20", flush=True)
    require(archive.baseline() == baseline, "Historical evidence changed during P3")
    save(CAPTURE, {"at_utc": now(), "raw_sha256": sha(RAW), "plan_sha256": sha(LOCK),
                   "elapsed_s": perf_counter() - start, "project_elapsed_s": project_times})
    print("Sealed P3", sha(RAW), flush=True)


if __name__ == "__main__":
    execute()
