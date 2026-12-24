"""Finish the v3 experiments and publish the sealed deliverables."""

from pathlib import Path
from uuid import uuid4
import json
import os
import platform
import re
import shutil

from . import cases, e1, e2, e3, finite, planning, report
from .common import ARCHIVE_NAME, DESTINATION, FILES, OUTPUT, ROOT, SPEC, SPEC_LABEL, baseline, jsonl, require, sha


def load_case(row):
    return cases.Case(row["platform"], row["case"], row["origin"], row["model"], row["contract"], row["exports"],
                      row["cohort"], row["native"], row["public_fixture_key"].encode() if row["public_fixture_key"] else None)


def computed_gates(e0, trials, track, ablation, goodput):
    bad_control = {r["platform"] for r in trials if r["race"] == e1.R3 and r["commitment"] == planning.O2
                   and r["strategy"] == planning.MIN and r["arm"] == planning.AUTH and r["CAS"]
                   and "I2_strict" in r["violations"]}
    protected = [r for r in trials if r["arm"] != planning.AUTH]
    roots = ablation["roots"]
    return {
        "G0_frozen_integrity": True,
        "G1_historical_coverage": (e0["transactions"], e0["w1a_state_changes"], e0["w1a_spend_races"]) == (118, 18, 4),
        "G2_authorization_export_separation": bad_control == {"Conforma", "Kargo", "Sigstore"}
        and all(not r["violations"] for r in protected)
        and all(not r[name] for r in track["legacy"] + track["platforms"]
                for name in ("I1", "I2_strict", "I2_all", "I3", "I4", "initial_status_mismatch")),
        "G3_validator_native_boundaries": len(roots) == 22 and all(
            r["native_detected"] and all(not a["detected"] for a in r["arms"].values()) if r["layer"] == "L1"
            else all(not a["detected"] for a in r["arms"].values()) if r["layer"] == "L4"
            else True for r in roots),
        "G4_safe_goodput_accounting": all(r["rounds"] == e3.ROUNDS and r["counts"].get("safe_valid", 0) +
                                         r["counts"].get("stale_export_commits", 0) <= r["counts"].get("successful_CAS", 0)
                                         for r in goodput["configs"]),
    }


def write_new_file(source, destination):
    if destination.exists():
        require(sha(source) == sha(destination), f"A different archived file already exists: {destination.name}")
        return
    scratch = destination.with_name(f".{destination.name}.{uuid4().hex}.staging")
    with source.open("rb") as reader, scratch.open("xb") as writer:
        shutil.copyfileobj(reader, writer)
        writer.flush()
        os.fsync(writer.fileno())
    require(sha(source) == sha(scratch), f"Archive copy mismatch: {destination.name}")
    scratch.replace(destination)


def finish(directory, *, publish=True):
    start = json.loads((directory / "starting.json").read_bytes())
    root_records = jsonl(directory / "foundation.jsonl")
    summaries = {r["record"]: r for r in root_records if r["record"].endswith("_summary")}
    source = json.loads((directory / "foundation.json").read_bytes())
    platform_cases = [load_case(data) for data in source["cases"]]
    footsteps = ("V3C01", "K014", "K017", "V3K_approval_verified", "V3S05", "V3S03", "V3S02", "V3S04")
    available = {case.id: case for case in platform_cases}
    require(baseline() == start["before"] and sha(SPEC) == start["spec"], "Design or frozen input changed")

    def complete(name, function):
        trace = directory / f"{name}.jsonl"
        summary = directory / f"{name}.json"
        if summary.exists():
            return json.loads(summary.read_bytes()), trace
        attempt = uuid4().hex
        if trace.exists():
            trace.rename(directory / f"{name}-diagnostic-{attempt}.jsonl")
        with trace.open("x", encoding="utf-8") as out, planning.selected_witnesses():
            result = function(out, f"{start['run']}-{attempt[:8]}")
        temporary = summary.with_suffix(".tmp")
        temporary.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        temporary.replace(summary)
        return result, trace

    checked, finite_trace = complete("e1d", lambda out, run: finite.run(out, run, [available[name] for name in footsteps]))
    print(f"Track D {len(checked['live'])} real cross-checks", flush=True)
    ablation, ablation_trace = complete("e2", lambda out, run: e2.run(out, run, platform_cases, source["sig_native"]))
    print(f"E2 {len(ablation['roots'])} root causes and controls", flush=True)
    goodput, load_trace = complete("e3", lambda out, run: e3.run(out, run, platform_cases))
    results = {"e1d": checked, "e2": ablation, "e3": goodput}

    frozen = baseline()
    require(frozen == start["before"] and sha(SPEC) == start["spec"], "Post-run integrity failure")
    trials = [row for row in root_records if row["record"] == "e1_trial"]
    gates = computed_gates(summaries["e0_summary"], trials, results["e1d"], results["e2"], results["e3"])
    runtime = {"python": platform.python_version(), "workers": os.cpu_count(), "etcd": "3.5.5",
               "cloud_api_calls": 0, "llm_calls": 0}
    raw, formatted, freeze = (directory / name for name in FILES)
    with raw.open("wb") as target:
        for split in (directory / "foundation.jsonl", finite_trace, ablation_trace, load_trace):
            with split.open("rb") as stream:
                shutil.copyfileobj(stream, target)
        target.write(json.dumps({"record": "v3_finish", "run": start["run"], "gates": gates, "environment": runtime,
                                 "historical_paths_verified": len(frozen)}, ensure_ascii=False).encode() + b"\n")
    summary = {"run": start["run"], "spec": start["spec"], "historical_count": len(frozen), "environment": runtime,
               "gates": gates, "sig_native": source["sig_native"], "e0": summaries["e0_summary"], "e1": source["summary"],
               "e4": summaries["e4_summary"]["histories"], **results}
    report.render(summary, trials, formatted)
    archived_prefix = f"{ARCHIVE_NAME}/"
    historical = {"repository": {path: digest for path, digest in frozen.items() if not path.startswith(archived_prefix)},
                  "archived_data": {path.removeprefix(archived_prefix): digest for path, digest in frozen.items()
                                    if path.startswith(archived_prefix)}}
    sources = {str(path.relative_to(ROOT)): sha(path) for path in sorted(Path(__file__).parent.iterdir())
               if path.is_file() and path.suffix in (".py", ".txt", ".json")}
    seal = {"record": "csr_spec_v3_freeze", "run": start["run"], "gates": gates, "environment": runtime,
            "core_engine_diff_loc": 0, "historical_pre_and_post_equal": True, "historical_sha256": historical,
            "specification": {"path": SPEC_LABEL, "sha256": start["spec"]},
            "sources_sha256": sources, "deliverables_sha256": {path.name: sha(path) for path in (raw, formatted)}}
    freeze.write_text(json.dumps(seal, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    for path in (formatted, freeze):
        text = path.read_text()
        private_location = re.search(r"(?i)(?:/mnt/[a-z]/|/data[0-9]+/|[a-z]:\\)", text)
        require(str(Path.home()) not in text and not private_location, f"Host path found in {path.name}")
    if not publish:
        return gates
    for root in dict.fromkeys((OUTPUT, DESTINATION)):
        root.mkdir(parents=True, exist_ok=True)
        for path in (raw, formatted, freeze):
            write_new_file(path, root / path.name)
        require(all(sha(path) == sha(root / path.name) for path in (raw, formatted, freeze)), "Archive verification failed")
    print("Archived three verified deliverables", json.dumps(gates, sort_keys=True), flush=True)
    return gates
