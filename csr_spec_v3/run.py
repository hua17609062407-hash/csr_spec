"""Reproduce the pre-registered v3 local experiment and seal its evidence."""

from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import uuid4
import argparse
import json
import shutil

from . import cases, e0, e1, e4, native, planning
from .common import OUTPUT, SPEC, anonymous, baseline, emit, jsonl, require, sha


def mixed_kargo(kargo_cases):
    example = next(case for case in kargo_cases if case.id == "K014")
    raw = json.loads(json.dumps(example.model["raw"]))
    raw["case_id"] = "V3K_approval_verified"
    raw["source"] = "supplement"
    raw["freight"]["status"]["approvedFor"] = {raw["stage"]["metadata"]["name"]: {}}
    return raw


def platform_inputs(stream):
    sig, evidence = native.sigstore_cases(stream)
    sig_cases = cases.sigstore(sig, evidence)
    kargo_cases = cases.kargo()
    raw = mixed_kargo(kargo_cases)
    probes = [case.model["raw"] | {"id": case.id} for case in kargo_cases] + [
        raw | {"id": raw["case_id"]}]
    native_results = native.go_probe("Kargo", probes)
    require(all(result["allowed"] for result in native_results.values()), "Kargo native pass replay mismatch")
    for result in native_results.values():
        emit(stream, "e1_native_kargo", origin="native_supplement" if result["id"].startswith("V3") else
             next(case.origin for case in kargo_cases if case.id == result["id"]), observation=result)
    return (sig_cases + kargo_cases, cases.kargo_case(raw, native_results[raw["case_id"]], "native_supplement_v3"), evidence)


def foundation(directory, run, stream):
    with TemporaryDirectory(prefix="csr-v3-oci-") as scratch:
        temporary = Path(scratch)
        platform, mixed, sig_native = platform_inputs(stream)
        with native.conforma(stream, temporary) as (ready, call):
            observation = call("verify", key="trusted")
            conforma = cases.conforma(ready, observation)
            emit(stream, "e1_conforma_ec", origin="native_upstream", observation=anonymous(observation),
                 receipt=conforma.native["receipt"])
            selected = platform + [conforma]
            summary = e1.run(stream, run, selected, call)
        payload = {"summary": summary, "cases": [case.description() | {"model": case.model} for case in selected + [mixed]],
                   "sig_native": sig_native}
        (directory / "foundation.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return summary


def prepare(directory, run):
    require(SPEC.is_file(), "Set CSR_SPEC_SPEC to the original preregistration file before rerunning (see README).")
    before = baseline()
    spec = sha(SPEC)
    (directory / "starting.json").write_text(json.dumps({"run": run, "spec": spec, "before": before}), encoding="utf-8")
    with (directory / "foundation.jsonl").open("x", encoding="utf-8") as stream:
        emit(stream, "v3_start", run=run, specification_sha256=spec, core_engine_diff_loc=0)
        summary = e0.run(stream)
        print(f"E0 {summary['exact']}/{summary['transactions']} exact", flush=True)
        with planning.selected_witnesses():
            study = foundation(directory, run, stream)
        emit(stream, "e1_summary", **study)
        print(f"E1 {sum(item['counts']['trials'] for item in study['rates'])} live trials", flush=True)
        emit(stream, "e4_summary", histories=e4.run(stream, run))
        print("E4 all six history groups complete", flush=True)
    (directory / "foundation_complete").touch(exist_ok=False)


def resume_foundation(directory):
    start = json.loads((directory / "starting.json").read_bytes())
    require(baseline() == start["before"] and sha(SPEC) == start["spec"], "Frozen inputs changed")
    old_path = directory / "foundation.jsonl"
    records = jsonl(old_path)
    counts = Counter(row["case"] for row in records if row["record"] == "e1_trial")
    sig_native = {row["observation"]["id"]: row["observation"] for row in records if row["record"] == "e1_native_sigstore"}
    sig = cases.sigstore(native.specimens(), sig_native)
    kargo = cases.kargo()
    raw = mixed_kargo(kargo)
    observed = next(row["observation"] for row in records if row["record"] == "e1_native_kargo"
                    and row["observation"]["id"] == raw["case_id"])
    mixed = cases.kargo_case(raw, observed, "native_supplement_v3")
    platform = sig + kargo
    candidates = platform + [e1.reverse_s006(sig)]
    complete = set()
    with planning.selected_witnesses():
        for case in candidates:
            expected = sum(map(len, e1.interventions(case).values())) * len(e1.output_modes(case)) * 7
            if counts[case.id] == expected:
                complete.add(case.id)
    attempt = start["run"] + "-" + uuid4().hex[:8]
    output = directory / "foundation-recovered.jsonl"
    old_meta = {"e1_native_sigstore", "e1_native_kargo", "e0_summary", "e0_txn_audit", "v3_start"}
    with output.open("w", encoding="utf-8") as stream, TemporaryDirectory(prefix="csr-v3-oci-") as scratch:
        for row in records:
            if row["record"] in old_meta or row.get("case") in complete:
                stream.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
        with planning.selected_witnesses(), native.conforma(stream, Path(scratch)) as (ready, call):
            native_result = call("verify", key="trusted")
            conforma = cases.conforma(ready, native_result)
            emit(stream, "e1_conforma_ec", origin="native_upstream", observation=anonymous(native_result),
                 receipt=conforma.native["receipt"])
            have_to_run = [case for case in candidates if case.id not in complete] + [conforma]
            e1.run(stream, attempt, have_to_run, call, include_reverse=False)
    print(f"Reused {len(complete)} complete E1 case groups", flush=True)
    result = e1.summarize(jsonl(output))
    with output.open("a", encoding="utf-8") as stream:
        emit(stream, "e1_summary", **result)
        emit(stream, "e4_summary", histories=e4.run(stream, attempt))
    payload = {"summary": result, "cases": [case.description() | {"model": case.model} for case in
                                           platform + [conforma, mixed]], "sig_native": sig_native}
    (directory / "foundation.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    old_path.rename(directory / f"foundation-diagnostic-{uuid4().hex}.jsonl")
    output.replace(old_path)
    (directory / "foundation_complete").touch(exist_ok=False)
    print(f"E1 {sum(row['counts']['trials'] for row in result['rates'])} live trials. E4 all six groups complete.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-dir", type=Path, help="Use a dedicated staging directory for resumable runs")
    parser.add_argument("--prepare-only", action="store_true", help="Run E0, native probes, E1 and E4")
    parser.add_argument("--resume-foundation", action="store_true", help="Preserve completed case groups and rerun the remaining cases")
    args = parser.parse_args()
    directory = args.work_dir or OUTPUT / "staging"
    directory.mkdir(parents=True, exist_ok=True)
    if args.resume_foundation and not (directory / "foundation_complete").exists():
        resume_foundation(directory)
    if not (directory / "foundation_complete").exists():
        run_id = uuid4().hex
        previous = [directory / name for name in ("starting.json", "foundation.jsonl", "foundation.json")
                    if (directory / name).exists()]
        if previous:
            preserved = directory / f"previous-{run_id}"
            preserved.mkdir()
            for path in previous:
                path.rename(preserved / path.name)
        prepare(directory, run_id)
    if not args.prepare_only:
        from .finish import finish
        finish(directory)


if __name__ == "__main__":
    main()
