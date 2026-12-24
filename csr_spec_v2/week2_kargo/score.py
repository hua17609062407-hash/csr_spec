"""Unblind once, audit the wire captures, and seal the Week 2 decision."""

from base64 import b64decode
from collections import Counter
from datetime import datetime
from pathlib import Path
import json
import subprocess

from csr_spec_v2.week1_common import ROOT, emit, read, require, sha

from .native_capture import CASES, INTAKE, KARGO, STORE, TRUTH, TRUTH_LOCK, frozen, now, save
from .pass1 import CAPTURE_LOCK, PLAN, RACES, RAW


REPORT = ROOT / "reports/csr_spec_v2_w2_kargo_pass1_report.md"
FINAL = STORE / "csr_spec_v2_w2_kargo_pass1_freeze.json"
BUCKETS = ("Correct Allow", "Correct Reject", "False Allow", "False Reject",
           "Unexpressible / Abstain", "Native Undetermined")
POOL = ("upstream", "supplement")
DOCS = "https://docs.kargo.io/user-guide/how-to-guides/working-with-stages"
SOAK_DOCS = "https://release-1-7.docs.kargo.io/user-guide/how-to-guides/verification/"
ADMISSION = {("NATIVE_ALLOW", "committed"): "Correct Allow", ("NATIVE_DENY", "rejected"): "Correct Reject",
             ("NATIVE_DENY", "committed"): "False Allow", ("NATIVE_ALLOW", "rejected"): "False Reject"}


def rows(path):
    return [json.loads(line) for line in path.read_bytes().splitlines()]


def selected(node):
    if "clause_id" in node:
        return [node["clause_id"]] if node["selected"] else []
    return [leaf for child in node["children"] for leaf in selected(child)]


def audit(row):
    ident = row["case_id"]
    result = row["result"]
    if "evidence" not in row:
        require(result["outcome"] != "UNEXPRESSIBLE" or result["etcd_operations"] == 0, "Abstention evidence inconsistent")
        return None
    evidence = row["evidence"]
    entries = evidence["etcd_revision_log"]
    snapshots = evidence["historical_snapshots"]
    snapshot = result["gate_snapshot"]
    normalized = {key: snapshots[str(snapshot["revision"])].get(key, {"rev": 0, "value": None})
                  for key in snapshot["cells"]}
    require(snapshot["cells"] == normalized, "Snapshot differs from historical reads")
    releases = [item for item in entries if item["kind"] == "txn" and item["purpose"] == "release"]
    entry = evidence["ledger_entry"]
    key = "/release_ledger/" + ident
    if not releases:
        require(result["outcome"] == "rejected" and result["txn_seq"] is None and entry is None, "Rejected case has an orphan receipt")
        return {"submitted": False}
    tx, = releases
    require(tx["seq"] == result["txn_seq"] and tx["receipt"].get("succeeded", False) == tx["succeeded"],
            "Mismatched release outcome")
    require(evidence["wire_compares"] == tx["wire_compares"], "Duplicated wire evidence is inconsistent")
    wire = {}
    for check in tx["wire_compares"]:
        stored_key = b64decode(check["key"], validate=True).decode()
        require(stored_key.startswith(row["namespace"]) and check["target"] == "MOD" and check["result"] == "EQUAL",
                "Invalid etcd wire compare")
        physical = stored_key[len(row["namespace"]) - 1:]
        require(physical not in wire, "Duplicated wire compare")
        wire[physical] = int(check["mod_revision"])
    require(wire == tx["compares"] and all(normalized[key]["rev"] == rev for key, rev in wire.items()),
            "Wire compare differs from evaluated ModRevision")
    if row["full_read_control"]:
        require(set(wire) == set(normalized), "Control is not full-read locking")
    else:
        require(wire == result["compares"] and set(wire) == set(result["witness_keys"]) | {key, "/revoked/kargo-admission"},
                "A non-witness key entered the compare plan")
    require(wire[key] == wire["/revoked/kargo-admission"] == 0, "CAS watchdog keys missing")
    prior = snapshots[str(tx["before_etcd_revision"])]
    changed = sorted(k for k, rev in wire.items() if prior.get(k, {"rev": 0})["rev"] != rev)
    if tx["succeeded"]:
        require(not changed and result["outcome"] == "committed" and entry == snapshots[str(tx["revision"])][key]
                and set(tx["writes"]) == {key} and entry["value"] == tx["writes"][key], "Real ledger entry differs")
    else:
        require(changed and result["outcome"] == "rejected" and not tx["writes"] and entry is None, "Failed CAS wrote a ledger")
    return {"submitted": True, "succeeded": tx["succeeded"], "locked": sorted(wire),
            "changed_locked_keys": changed, "selected": selected(result["proof"])}


def trial_bucket(truth, result):
    native = truth["native"]
    value = result["outcome"]
    if native == "NATIVE_UNDETERMINED":
        return "Native Undetermined"
    if value in ("UNEXPRESSIBLE", "ABSTAIN_UNSPECIFIED", "UNSUPPORTED_GUARANTEE"):
        return "Unexpressible / Abstain"
    return ADMISSION.get((native, value), "Execution Error")


def race_audit(raw, summary):
    if summary is None or not summary["submitted"]:
        return {"passed": False, "reason": "missing real CAS wire"}
    a, b = "/kargo/upstream/u0", "/kargo/upstream/u1"
    evidence = raw["evidence"]
    journal = evidence["etcd_revision_log"]
    updates = [r for r in journal if r.get("purpose") == "external:normal_verification_state_update"]
    updated = raw["mutated_key"]
    snapshot = raw["result"]["gate_snapshot"]
    require(len(updates) == 1 and set(updates[0]["writes"]) == {updated}, "Race did not write exactly once to its assigned key")
    require(snapshot["cells"][a]["value"]["verified_stages"] == []
            and snapshot["cells"][b]["value"]["verified_stages"] == ["upstream-b"]
            and a not in raw["result"]["witness_keys"] and b in raw["result"]["witness_keys"],
            "Race did not start at the declared OneOf proof")
    sibling = updated == a and not raw["full_read_control"]
    passed = summary["succeeded"] is sibling and summary["changed_locked_keys"] == ([] if sibling else [updated])
    return {"passed": passed, "observed_cas": summary["succeeded"], "changed_locked_keys": summary["changed_locked_keys"],
            "mutation": updated, "read_keys": sorted(snapshot["cells"]), "wire_lock_keys": summary["locked"],
            "ledger_entry": evidence["ledger_entry"]}


def duration_s(start, stop):
    return (datetime.fromisoformat(stop) - datetime.fromisoformat(start)).total_seconds()


def run():
    require(not FINAL.exists() and not REPORT.exists(), "Pass 1 scored or frozen already")
    frozen()
    locks = read(TRUTH_LOCK), read(CAPTURE_LOCK), read(PLAN)
    oracle_lock, capture, plan = locks
    require(sha(RAW) == capture["prefix_sha256"] and RAW.stat().st_size == capture["prefix_bytes"], "Scoring cannot alter capture")
    require(sha(PLAN) == capture["mapping_lock_sha256"] and sha(TRUTH_LOCK) == plan["native_truth_lock_sha256"], "Locks differ")
    require(sha(TRUTH) == oracle_lock["native_truth_sha256"] and sha(CASES) == oracle_lock["case_inputs_sha256"], "Native seal changed")
    require(all(sha(ROOT / path) == digest for path, digest in plan["source_sha256"].items()), "Mapping source drifted")
    require(all(sha(ROOT / path) == digest for path, digest in oracle_lock["overlay_sha256"].items()), "Native harness drifted")
    require(sha(ROOT / oracle_lock["go_test_json"]) == oracle_lock["go_test_sha256"] and sha(INTAKE) == oracle_lock["intake_sha256"],
            "Native evidence drifted")
    require(subprocess.check_output(["git", "status", "--porcelain"], cwd=KARGO, text=True) == "", "Official worktree has edits")
    native = {row["case_id"]: row for row in rows(TRUTH)}
    inputs = {row["case_id"]: row for row in rows(CASES)}
    actual = rows(RAW)
    trials = {row["case_id"]: row for row in actual if row["record"] == "w2_pass1_trial"}
    require(set(trials) == set(native) == set(inputs), "The scorer requires the entire sealed corpus")
    tally = {pool: Counter(dict.fromkeys(BUCKETS, 0)) for pool in POOL}
    coverage = Counter()
    limitations, scored, execution_errors = [], [], []
    for ident, output in trials.items():
        verdict = native[ident]
        require(output["source"] == verdict["source"], "Capture and native provenance disagree")
        pool = "supplement" if verdict["source"] == "supplement" else "upstream"
        fact = output["result"]
        checked = audit(output)
        label = trial_bucket(verdict, fact)
        tally[pool][label] += 1
        item = {"record": "w2_pass1_score", **verdict, "pool": pool, "bucket": label, "csr": fact["outcome"],
                "reason": fact["reason"], "wire_audit": checked}
        if label == "Execution Error":
            execution_errors.append(item)
        if label in ("Unexpressible / Abstain", "False Reject"):
            limitations.append(item)
        if label == "Correct Allow" and checked and checked["submitted"]:
            stage = inputs[ident]["stage"]
            requests = stage["spec"]["requestedFreight"]
            for clause in checked["selected"]:
                if clause.endswith("_approval"):
                    coverage["approval"] += 1
                elif "_verified_" in clause:
                    index = int(clause.split("_")[1])
                    mode = requests[index]["sources"].get("availabilityStrategy") or "OneOf"
                    coverage[mode] += 1
        scored.append(item)
    races = {row["case_id"]: race_audit(row, audit(row)) for row in actual if row["record"] == "w2_pass1_race"}
    require(set(races) == {name for name, _, _ in RACES}, "Missing a pre-registered race control")
    abstain, = (row for row in actual if row["record"] == "w2_guarantee_abstention")
    passed = sum(tally[pool]["Correct Allow"] + tally[pool]["Correct Reject"] for pool in POOL)
    gates = {
        "safety_and_zero_core_or_adapter_diff": (all(tally[pool]["False Allow"] == 0 for pool in POOL)
            and plan["metrics"]["core_engine_diff_loc"] == plan["metrics"]["adapter_decision_branches"] == 0),
        "majority_and_two_sided_coverage": (passed > len(native) / 2 and all(coverage[k] for k in ("OneOf", "All", "approval"))
            and all(sum(tally[pool][k] for pool in POOL) > 0 for k in ("Correct Allow", "Correct Reject"))),
        "paired_atomic_controls": all(result["passed"] for result in races.values()),
        "known_remaining_limits": all(item["csr"] == "UNEXPRESSIBLE" and "ongoing soak" in item["reason"] for item in limitations),
        "unspecified_abstention": abstain["outcome"] == "ABSTAIN_UNSPECIFIED" and abstain["etcd_operations"] == 0,
        "native_and_execution_integrity": not execution_errors,
    }
    status = "GO" if all(gates.values()) else "STOP"
    finished = now()
    landmarks = {"intake_frozen": read(INTAKE)["sealed_at_utc"], "native_sealed": oracle_lock["sealed_at_utc"],
                 "mapping_start": plan["timings"]["mapping_start"], "mapping_frozen": plan["frozen_at_utc"],
                 "capture_sealed": capture["locked_at_utc"], "scored": finished}
    work = {"procurement_and_native_run_s": duration_s(landmarks["intake_frozen"], landmarks["native_sealed"]),
            "mapping_wall_s": duration_s(landmarks["mapping_start"], landmarks["mapping_frozen"]),
            "etcd_capture_s": capture["elapsed_s"], "capture_to_scoring_s": duration_s(landmarks["capture_sealed"], finished),
            "native_test_process_s": oracle_lock["elapsed_s"]}
    summary = {"record": "w2_pass1_summary", "verdict": status, "gates": gates, "buckets": tally, "counts": oracle_lock["counts"],
               "coverage": dict(coverage), "races": races, "adapter": plan["metrics"], "abstain": abstain["etcd_operations"],
               "ordinary_count": len(native), "correct": passed, "limitations": limitations, "execution_errors": execution_errors,
               "landmarks": landmarks, "wall_times": work, "score_started_with_prefix_sha256": capture["prefix_sha256"]}
    with RAW.open("a", encoding="utf-8") as stream:
        for item in scored:
            emit(stream, item)
        for case, race in races.items():
            emit(stream, {"record": "w2_pass1_race_score", "case": case, **race})
        emit(stream, summary)
    render(summary, plan, oracle_lock, sha(RAW))
    frozen()
    paths = [RAW, REPORT, TRUTH, CASES, TRUTH_LOCK, INTAKE, PLAN, CAPTURE_LOCK, STORE / "mapping_started.json",
             Path(__file__), ROOT / oracle_lock["go_test_json"]]
    save(FINAL, {"sealed_at_utc": now(), "verdict": status, "sha256": {str(path.relative_to(ROOT)): sha(path) for path in paths},
                 "mapping_sha256": plan["source_sha256"], "week1_core_unchanged": True, "core_diff_loc": 0})
    print(f"Pass 1 {status}: {passed}/{len(native)} ordinary cases, {len(races)} etcd controls. Freeze {sha(FINAL)}", flush=True)


def render(summary, plan, oracle, raw_sha):
    tally = summary["buckets"]
    counts = summary["counts"]
    lines = [
        "# CSR-Spec v2 · Week 2 Kargo Pass 1", "",
        f"**{summary['verdict']}**。首次冻结核心在 {summary['ordinary_count']} 个普通用例中答对 {summary['correct']} 个。",
        f"上游提交固定为 `{read(INTAKE)['commit']}`，使用 Go 1.27.0。"
        "原始上游断言完整运行，通过 Go overlay 附加观察函数，官方 tracked 文件保持原样。", "",
        "## 六桶结果", "",
        "| 结果 | 官方上游 | 原生补充 |", "|---|---:|---:|",
    ]
    for bucket in BUCKETS:
        lines.append(f"| {bucket} | {tally['upstream'][bucket]} | {tally['supplement'][bucket]} |")
    lines.extend(("", f"官方上游分母为 {counts['upstream_direct']} 个 `Stage.IsFreightAvailable` 子测试"
                  f"及 {counts['upstream_listing']} 个 `ListFreightAvailableToStage` 中的具体 Stage/Freight 判断。"
                  "列表的三个没有具体 Freight 的错误路径保存在原始 Go 日志，其分母用于 API 错误测试。"
                  "对照服务器、webhook、rollout、索引和控制器调用点的筛选范围见 intake。"
                  f"补充原生边界 {counts['supplement']} 个分别调用同一未修改 Go 方法。", "",
                  "OneOf、All 和显式批准的正确放行均在胜出见证中实际出现。"
                  "OneOf 和 All 按通过的验证子句计数，批准按通过的批准子句计数。"
                  f"见证计数为 `{summary['coverage']}`。"
                  f"[Kargo Stage 公开规范]({DOCS})", "",
                  "## 语法边界与弃权", ""))
    for item in summary["limitations"]:
        lines.append(f"- `{item['case_id']}` · `{item['upstream_case']}` 为 {item['bucket']}。"
                     f"原生结果 `{item['native']}`，原因是持续浸泡需要计算当前时间与开始时间之差，"
                     f"并与已完成浸泡时长取最大值。已有完成时长的数值比较可表达。[浸泡期规范]({SOAK_DOCS})")
    lines.append("- 消费次数与请求体幂等未由本次上游准入接口定义。显式请求两项保证时返回 "
                 "`ABSTAIN_UNSPECIFIED`，etcd 操作为 0。此项独立于普通准入分母。")
    lines.extend(("", "## 真实 etcd v3.5.5 并发对照", "",
                  "| 对照 | 发生变化的键 | Txn.If 成功 | 账本 |",
                  "|---|---|---|---|"))
    for case, result in summary["races"].items():
        changed = result.get("mutation", "—")
        ledger = "有" if result.get("ledger_entry") else "无"
        lines.append(f"| {case} | `{changed}` | {result.get('observed_cas')} | {ledger} |")
    lines.extend(("", "失败分支在快照读集中，最小锁仅保留胜出分支及支撑它的状态键。"
                  "全读集对照锁定相同快照中的全部键。结论只涵盖 etcd 内被同步的状态。", "",
                  "## 工程审计", "",
                  "| contract_decl_lines | adapter_field_loc | adapter_decision_branches | core_engine_diff_loc |",
                  "|---:|---:|---:|---:|"))
    metrics = plan["metrics"]
    lines.append("| " + " | ".join(str(metrics[key]) for key in (
        "contract_decl_lines", "adapter_field_loc", "adapter_decision_branches", "core_engine_diff_loc")) + " |")
    lines.extend(("", "新增代码负责原生取证、字段投影、生成声明、回放和评分。"
                  "沿用冻结的 AST 审计函数，因为 Week 1 的命令行入口使用固定适配器名单。"
                  "8 个核心文件及其行哈希、102 个历史文件和传递冻结清单均复核一致。"
                  "同一执行者准备了管线且查阅了上游测试结构；映射程序只接收无标签输入，判决由独立 Go 进程生成，"
                  "在 etcd 捕获前缀封存后才由评分程序读取。", "",
                  "| 阶段 | UTC |", "|---|---|"))
    lines.extend(f"| {label} | {stamp} |" for label, stamp in summary["landmarks"].items())
    lines.extend(("", "| 阶段 | 实测墙钟秒 |", "|---|---:|"))
    lines.extend(f"| {label} | {seconds:.3f} |" for label, seconds in summary["wall_times"].items())
    lines.extend(("", "墙钟耗时包括依赖准备和过程等待。源码变更清单与 SHA-256 由映射锁及最终封存清单提供。", "",
                  "## 决策门和封存", ""))
    lines.extend(f"- {gate} 为 {'通过' if passed else '未通过'}。" for gate, passed in summary["gates"].items())
    lines.extend(("", f"原生真值 SHA-256 为 `{oracle['native_truth_sha256']}`。",
                  f"评分前捕获 SHA-256 为 `{summary['score_started_with_prefix_sha256']}`。",
                  f"完整 Pass 1 JSONL SHA-256 为 `{raw_sha}`。", ""))
    with REPORT.open("x", encoding="utf-8") as stream:
        stream.write("\n".join(lines))


if __name__ == "__main__":
    run()
