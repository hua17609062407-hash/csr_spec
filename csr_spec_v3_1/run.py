"""Run and seal the local CSR-Spec v3.1 micro-experiments."""

from argparse import ArgumentParser
from pathlib import Path
from time import perf_counter
from uuid import uuid4
import json
import os
import platform
import re
import shutil

from csr_spec_v3 import planning

from . import module_a, module_b, module_c, report
from .common import DATA, ROOT, V3, check_pins, emit, frozen_paths, load_archive, pack, require, sha
from .transport import ENDPOINT, Store, namespace

NAMES = ("csr_spec_v3_1_raw.jsonl", "csr_spec_v3_1_report.md", "v3_1_freeze.json")


def gates(result):
    A, B, retries = (result[key] for key in ("A", "B1", "B2"))
    l2 = [row for row in A["boundaries"] if row["layer"] == "L2"]
    l4 = [row for row in A["boundaries"] if row["layer"] == "L4"]
    boundaries = len(l2) == 7 and len(l4) == 4 and all(row["future_domain"] for row in l2)
    info = ("S_only", "specified_S_T", "future_domain")
    boundaries &= [sum(bool(row[key]) for row in l2) for key in info] == [1, 7, 7]
    boundaries &= all(not row[key] for row in l4 for key in info)
    boundaries &= all(x["matches_frozen_verdict"] for x in A["domain_challenge"]["cases"])
    boundaries &= not A["domain_challenge"]["outside"]["inside_domain"]
    live = A["inflight"]
    boundaries &= len(live) == 4 and all(not row["online_warnings"] and row["CAS"] == row["mutant"]
                                         and bool(row["flags"]) == row["mutant"] for row in live)
    for row in A["proposition"]:
        name = row["variant"]
        expected = ("I2_O1_violation" if name.startswith("M7") else
                    "I4_fail_branch_write" if name.startswith("M8") else None)
        boundaries &= (expected in row["flags"]) if expected else not row["flags"]
        if name == "empty_failure_control":
            boundaries &= not row["CAS"] and row["bytes_written"] == 0
    boundaries &= A["decoder"]["matches"] == A["decoder"]["total"] == 24
    primary = [x for x in B if x["panel"] == "symmetric"]
    sync = [x for x in B if x["panel"] == "synchronous"]
    performance = len(primary) == 15 and all(row["rounds"] == 10 and row["requests"] == 480 for row in primary)
    performance &= len(sync) == 3 and all(row["rounds"] == 5 and row["requests"] == 240 for row in sync)
    performance &= all(not x["counts"]["stale_commits"] and not x["counts"]["other_bad_commits"] for x in B)
    performance &= all(x["counts"]["cleared_commits"] > 0 for x in primary if x["pressure"] == module_b.PRESSURES[2])
    strata = {"Sigstore_frozen_upstream": 47, "Sigstore_S006_reverse": 2, "Sigstore_supplement": 12,
              "Kargo_K014_promotion_basis": 1, "Kargo_external": 10, "Conforma_external": 1}
    refreshed = {row["source"]: row["trials"] for row in retries} == strata
    refreshed &= all(x["trials"] == x["zero_write_aborts"] == x["safe_completed"] == x["readbacks_without_stale"]
                     and not x["stale_commits"] for x in retries)
    clean_stats = all(x["bg_writes_per_s"] > 0 and x["counts"]["cas_attempts"] >= x["requests"] and
                      0 <= x["counts"]["spurious_aborts"] <= x["counts"]["cas_attempts"] and
                      x["e2e_p95_ms"] > 0 and x["round_p95_mean_ms"] > 0
                      for x in B)
    return {"G0_frozen_and_anonymous": True, "G1_validator_boundaries": boundaries,
            "G2_o3_symmetric_honesty": performance, "G3_r3_retry_completion": refreshed,
            "G4_clean_stats": clean_stats}


def anonymity(paths):
    user = Path.home().name.encode()
    needles = [term.encode() for term in os.environ.get("CSR_SPEC_ANONYMOUS_NAMES", "").split(",") if term]
    needles.append(user)
    absolute = re.compile(rb"(?i)/(?:home|Users)/[^/ ]+/|/mnt/[a-z]/|/data[0-9]+/|[a-z]:\\\\")
    for path in paths:
        with path.open("rb") as stream:
            for n, line in enumerate(stream, 1):
                folded = line.lower()
                if any(term.lower() in folded for term in needles) or absolute.search(line):
                    raise RuntimeError(f"Private path or identity marker in {path.name} at line {n}")


def distribute(source, destination):
    destination.mkdir(parents=True, exist_ok=True)
    for name in NAMES:
        original = source / name
        target = destination / name
        if target.exists():
            require(sha(target) == sha(original), f"A different output already exists: {name}")
            continue
        tmp = destination / f".{name}.{uuid4().hex}.tmp"
        shutil.copyfile(original, tmp)
        require(sha(tmp) == sha(original), f"Copy digest differs: {name}")
        tmp.replace(target)
        require(sha(target) == sha(original), f"Archived digest differs: {name}")


def section(work, name, function):
    raw_path = work / (name + ".jsonl")
    stats = work / (name + ".json")
    if not stats.exists():
        if raw_path.exists():
            raw_path.rename(work / (name + "-partial-" + uuid4().hex + ".jsonl"))
        with raw_path.open("x", encoding="utf-8") as stream:
            result = function(stream)
        stats.write_bytes(pack(result))
    return json.loads(stats.read_bytes()), raw_path


def run(args):
    start = perf_counter()
    require(platform.python_version() == "3.11.5", "Expected Python 3.11.5")
    work = args.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    manifest = work / "starting.json"
    pins = frozen_paths(args.v3_freeze, args.v3_raw)
    current = check_pins(pins)
    specification = sha(args.spec)
    initial = {"spec_sha256": specification, "pins": current}
    if manifest.exists():
        require(initial == json.loads(manifest.read_bytes()), "Previously verified inputs differ")
    else:
        manifest.write_bytes(pack(initial))
    run_id = uuid4().hex.translate(str.maketrans("0123456789", "abcdefghij"))
    status = Store(namespace(run_id, "preflight", 0))
    require(json.loads(status.rpc("/version"))["etcdserver"] == "3.5.5", "Expected etcd 3.5.5")
    data = load_archive(args.v3_raw)
    with planning.selected_witnesses():
        A, a_trace = section(work, "a", lambda stream: module_a.run(stream, data, run_id, work / run_id))
        print(f"A verified {A['decoder']['matches']}/{A['decoder']['total']} sealed v3 crosschecks", flush=True)
        B, b_trace = section(work, "b1", lambda stream: module_b.throughput(stream, data, run_id))
        retries, r_trace = section(work, "b2", lambda stream: module_b.retry(stream, data, run_id))
        print(f"B2 refreshed {sum(row['safe_completed'] for row in retries)}/73 releases", flush=True)
        C, c_trace = section(work, "c", lambda stream: module_c.run(stream, data))
    require(check_pins(pins) == current and sha(args.spec) == specification, "Post-run frozen check failed")
    result = {"A": A, "B1": B, "B2": retries, "C": C, "seconds": perf_counter() - start, "frozen_files": len(current)}
    result["gates"] = gates(result)
    raw, formatted, seal = (work / name for name in NAMES)
    with raw.open("wb") as combined:
        combined.write(pack({"record": "v3_1_start", "specification_sha256": specification,
                             "frozen_files": len(current), "core_engine_diff_loc": 0}) + b"\n")
        for source in (a_trace, b_trace, r_trace, c_trace):
            with source.open("rb") as inp:
                shutil.copyfileobj(inp, combined)
        combined.write(pack({"record": "v3_1_summary", **result}) + b"\n")
    report.render(result, formatted)
    files = sorted((ROOT / "csr_spec_v3_1").glob("*.py"))
    seal_data = {"record": "v3_1_freeze", "specification": {"path": "csr_spec_v3_1_spec.md", "sha256": specification},
                 "core_engine_diff_loc": 0, "historical_pre_and_post_equal": True, "historical_sha256": current,
                 "sources_sha256": {file.relative_to(ROOT).as_posix(): sha(file) for file in files},
                 "deliverables_sha256": {raw.name: sha(raw), formatted.name: sha(formatted)},
                 "environment": {"python": "3.11.5", "etcd": "3.5.5", "cloud_api_calls": 0, "llm_calls": 0},
                 "gates": result["gates"]}
    seal.write_text(json.dumps(seal_data, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    anonymity([*files, raw, formatted, seal])
    distribute(work, args.output.resolve())
    print("Verified three v3.1 artifacts and archived them.", result["gates"], flush=True)
    return result


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--spec", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--work", type=Path, default=DATA / "csr_spec_v3_1")
    parser.add_argument("--v3-raw", type=Path, default=V3 / "csr_spec_v3_raw.jsonl.gz")
    parser.add_argument("--v3-freeze", type=Path, default=V3 / "v3_freeze.json")
    args = parser.parse_args()
    result = run(args)
    raise SystemExit(0 if all(result["gates"].values()) else 1)


if __name__ == "__main__":
    main()
