"""Post-hoc projection correction. The entire Pass 1 archive is read-only."""

from collections import Counter
from pathlib import Path
from uuid import uuid4
import json

from csr_spec_v2.week1_common import ROOT, emit, read, require, sha

from .mapping import declaration, duration, limits, normalized, race_model, upstream_key
from .native_capture import CASES, STORE, TRUTH, frozen, now, save
from .pass1 import CONTRACTS, PLAN, RACES, RAW, checked_inputs, run_case
from .score import BUCKETS, FINAL, audit, race_audit, rows, trial_bucket


RAW2 = ROOT / "reports/csr_spec_v2_w2_kargo_posthoc_raw.jsonl"
REPORT2 = ROOT / "reports/csr_spec_v2_w2_kargo_posthoc_report.md"
LOCK2 = STORE / "csr_spec_v2_w2_kargo_posthoc_freeze.json"


def verify_pass1():
    frozen()
    final = read(FINAL)
    for group in ("sha256", "mapping_sha256"):
        for path, expected in final[group].items():
            require(sha(ROOT / path) == expected, f"Frozen Pass 1 path differs: {path}")
    require(final["verdict"] == "STOP", "Unexpected first-pass verdict")
    return sha(FINAL)


def corrected(entry):
    model = normalized(entry)
    observed = (((entry["freight"] or {}).get("status") or {}).get("verifiedIn") or {})
    for index, name in enumerate(model["upstreams"]):
        source = observed.get(name) or {}
        model["snapshot"][upstream_key(index)]["longest_completed_ns"] = duration(source.get("longestSoak"))
    return model


def explain():
    history = rows(RAW)
    main = history[-1]
    raw = {row["case_id"]: row for row in history if row["record"] == "w2_pass1_trial"}
    differences = {}
    ids = {r["case_id"]: r for r in checked_inputs()}
    for error in main["limitations"]:
        if error["bucket"] != "False Reject":
            continue
        ident = error["case_id"]
        input_row = ids[ident]
        original = raw[ident]["result"]["gate_snapshot"]["cells"]
        fixed = corrected(input_row)["snapshot"]
        changed = {key: {"observed_ns": cell["value"]["longest_completed_ns"],
                         "correct_ns": fixed[key]["longest_completed_ns"]}
                   for key, cell in original.items() if key.startswith("/kargo/upstream/")
                   and cell["value"]["longest_completed_ns"] != fixed[key]["longest_completed_ns"]}
        require(changed and all(value["observed_ns"] == 0 and value["correct_ns"] > 0 for value in changed.values()),
                "The diagnosed projection error does not explain the input difference")
        differences[ident] = changed
    return differences


def run():
    frozen_pass1 = verify_pass1()
    require(not any(path.exists() for path in (RAW2, REPORT2, LOCK2)), "Post-hoc outputs already exist")
    plan = read(PLAN)
    paths = {Path(file).stem: ROOT / file for file in plan["source_sha256"] if file.endswith(".json")}
    require(set(paths.values()) == set(CONTRACTS.glob("kargo_*.json")), "Contract hashes differ")
    differences = explain()
    pre = rows(RAW)[-1]
    units, controls = [], []
    run_id = uuid4().hex
    with RAW2.open("x", encoding="utf-8") as stream:
        emit(stream, {"record": "w2_posthoc_design", "at_utc": now(), "run_id": run_id,
                      "pass1_freeze_sha256": frozen_pass1, "source_sha256": sha(Path(__file__)),
                      "field_delta": "status.verifiedIn.<stage>.longestSoak -> longest_completed_ns",
                      "contract_bytes_changed": 0, "core_engine_diff_loc": 0, "diagnosed_false_rejections": differences})
        for entry in checked_inputs():
            model = corrected(entry)
            unsupported = limits(model, entry["source"] == "upstream_listing")
            row = {"record": "w2_posthoc_trial", "case_id": entry["case_id"], "source": entry["source"]}
            if unsupported:
                row["result"] = {"outcome": "UNEXPRESSIBLE", "reason": unsupported, "etcd_operations": 0}
            else:
                row.update(run_case(run_id, model, paths))
            units.append(row)
            emit(stream, row)
        for name, key, full in RACES:
            row = {"record": "w2_posthoc_race", "case_id": name, "mutated_key": upstream_key(key),
                   **run_case(run_id, race_model(name), paths, key, full)}
            controls.append(row)
            emit(stream, row)
        capture = sha(RAW2)
        emit(stream, {"record": "w2_posthoc_capture_lock", "prefix_sha256": capture, "prefix_bytes": RAW2.stat().st_size})
        native = {row["case_id"]: row for row in rows(TRUTH)}
        require(set(native) == {row["case_id"] for row in units}, "Post-hoc mismatched corpus")
        counts = {pool: Counter(dict.fromkeys(BUCKETS, 0)) for pool in ("upstream", "supplement")}
        affected = {}
        for row in units:
            identical = native[row["case_id"]]
            observed = row["result"]
            checked = audit(row)
            bucket = trial_bucket(identical, observed)
            pool = "supplement" if row["source"] == "supplement" else "upstream"
            counts[pool][bucket] += 1
            if row["case_id"] in differences:
                affected[row["case_id"]] = bucket
            emit(stream, {"record": "w2_posthoc_score", "case_id": row["case_id"], "native": identical["native"],
                          "bucket": bucket, "reason": observed["reason"], "wire_audit": checked})
        races = {row["case_id"]: race_audit(row, audit(row)) for row in controls}
        correct = sum(value["Correct Allow"] + value["Correct Reject"] for value in counts.values())
        summary = {"record": "w2_posthoc_summary", "previous_first_pass_verdict": pre["verdict"],
                   "buckets": counts, "correct": correct, "races": races, "diagnosed_outcomes": affected,
                   "all_projection_corrections_confirmed": all(x == "Correct Allow" for x in affected.values()),
                   "first_pass_unmodified": verify_pass1() == frozen_pass1, "ordinary_count": len(units)}
        emit(stream, summary)
    lines = ["# Week 2 Kargo · 事后字段诊断", "",
             "**Pass 1 仍为 STOP，首次成绩和证据保持封存。** 事后回放使用同一原生真值、同一核心和同一份契约。",
             "唯一改动是从上游 JSON 的 `status.verifiedIn.<stage>.longestSoak` 读取已完成的浸泡时长。", "",
             "Pass 1 报告把三次误拒和两条持续浸泡用例合并描述。逐键复核表明，三次误拒的实际原因是字段名读取错误。"
             "它与冻结 DSL 缺少持续浸泡的时间差及 max 运算是两件事。", "",
             "| 用例 | 原始投影 | 修正后的时长（ns） | 修正后判决 |",
             "|---|---|---|---|"]
    for ident, detail in differences.items():
        expected = "、".join(str(value["correct_ns"]) for value in detail.values())
        lines.append(f"| {ident} | 0 | {expected} | {affected[ident]} |")
    lines.extend(("", "| 六桶 | Pass 1 官方 | Pass 1 补充 | 事后官方 | 事后补充 |",
                  "|---|---:|---:|---:|---:|"))
    for key in BUCKETS:
        lines.append(f"| {key} | {pre['buckets']['upstream'][key]} | {pre['buckets']['supplement'][key]} | "
                     f"{counts['upstream'][key]} | {counts['supplement'][key]} |")
    passed = sum(value["passed"] for value in races.values())
    source = "https://github.com/akuity/kargo/blob/0928db6df1cff61f25b50ccf76fac530a67f3d9f/api/v1alpha1/freight_types.go#L302-L311"
    lines.extend(("", f"事后回放正确 {correct}/{len(units)}，真实 etcd 竞态及全读集对照通过 {passed}/3。"
                  "两个持续浸泡用例依旧弃权。新结果仅作诊断，不替换首次盲测决策。", "",
                  "Pass 1 生成了 11 个独立 JSON 契约，物理行数为 11，因为采用紧凑序列化。"
                  f"同一内容统一以两空格展开为 {sum(len(json.dumps(read(path), indent=2).splitlines()) for path in paths.values())} 行，"
                  "两种行数均提供以免将压缩格式误作工程复杂度。", "",
                  f"原生字段定义见[固定提交的 Go 结构体]({source})。",
                  f"事后 JSONL SHA-256 为 `{sha(RAW2)}`。", ""))
    with REPORT2.open("x", encoding="utf-8") as stream:
        stream.write("\n".join(lines))
    require(verify_pass1() == frozen_pass1, "Pass 1 changed during diagnostics")
    save(LOCK2, {"sealed_at_utc": now(), "pass1_freeze_sha256": frozen_pass1,
                 "sha256": {str(path.relative_to(ROOT)): sha(path) for path in (RAW2, REPORT2, Path(__file__))}})
    print(f"Post-hoc verification confirmed {correct}/{len(units)}, {passed}/3 controls", flush=True)


if __name__ == "__main__":
    run()
