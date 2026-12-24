"""Join both roles' archived observations only after they complete."""

import json

from .exp6_fixtures import DATA, ROOT, STORE, emit, fingerprint, read, require
from .exp6_integrity import LOCK, verify


BASENAME = "exp6_kyverno"
ALLOWED_STEPS = 11


def load_role(name, initial, summary, lock_hash):
    path = STORE / f"{name}_raw.jsonl"
    rows = [json.loads(line) for line in path.read_bytes().splitlines()]
    require(rows[0]["record"] == initial and rows[0]["freeze_sha256"] == lock_hash, "Role input lock differs")
    require(rows[-1]["record"] == summary and rows[-1]["frozen_reverified"], "Role did not finish integrity check")
    return rows, fingerprint(path)


def compare(native, mapping):
    answers = {row["step"]: row for row in native if row["record"] == "exp6_native_trial"}
    comparisons = []
    for result in (row for row in mapping if row["record"] == "exp6_etcd_decision"):
        paired = answers.get(result["native_pair"], {})
        effective = {"committed": "allow", "rejected": "deny"}.get(result["outcome"], "INVALID")
        race = result["atomic_race_aborted"]
        comparisons.append({"record": "exp6_comparison", "case": result["case"], "step": result["step"],
                            "native_step": result["native_pair"], "native_admission": paired.get("admission"),
                            "native_report": paired.get("native_report"), "etcd_outcome": result["outcome"],
                            "atomic_race_aborted": race, "matches": effective == paired.get("admission") and race is not False})
    return answers, comparisons


def render(pin, status, results, native, mapping, raw_sha, freeze):
    summary = native[-1]
    lines = ["# Exp 6 · 冻结绑定规则在 Kyverno CLI 上的留出验证", "",
             f"**{status['status']}**。Kyverno v1.18.2 的文档预期命中 {summary['matched']}/13。"
             f"真实 etcd v3.5.5 的普通判决与原生结果一致 {status['ordinary_matches']}/11，"
             f"补充竞态原子中止 {status['atomic_aborts']}/2。K06 按 R6 保留为 AMBIGUOUS。", "",
             "## 明确拒绝推断 K06 的消费次数", "",
             "Kyverno 文档描述了每次 admission 请求的策略求值及 PolicyException 的适用条件。"
             "缺失的条款包括可跨请求追踪的持久授权标识、执行成功时是否原子消费该授权，以及同 token "
             "重试时是否按规范请求体冲突或返回旧回执。K06 的两次 CLI 调用只测同一资源每次能否进入，"
             "在本实验中对该消费条款没有发放、提交或消费 etcd 授权。"
             "[工作机制](https://release-1-18-0.kyverno.io/docs/introduction/how-kyverno-works/) · "
             "[策略例外](https://release-1-18-0.kyverno.io/docs/guides/exceptions/)", "",
             "## 文档判据与实测", "",
             "| 步骤 | Kyverno JSON 判决 | etcd 结果 | 一致 |",
             "|---|---|---|---|"]
    for row in results:
        a = f"`{row['native_report']}` / {row['native_admission']}"
        if row["atomic_race_aborted"] is not None:
            a += "（并发变更后的原生对照）"
        lines.append(f"| {row['step']} | {a} | `{row['etcd_outcome']}` | {'是' if row['matches'] else '否'} |")
    for row in native:
        if row["record"] == "exp6_native_trial" and row["step"].startswith("K06"):
            lines.append(f"| {row['step']} | `{row['native_report']}` / {row['admission']} | R6，消费判决留空 | — |")
    lines.extend(("", "`skip` 在本表表示命中明确的 PolicyException，或条件为假的拒绝规则没有执行。"
                      "原始 CLI 退出码、完整 JSON 和适用规则消息保留在证据中。"))
    for row in native:
        if row["record"] == "exp6_native_trial" and not row["matches_expectation"]:
            lines.append(f"- 原生预期偏差 `{row['step']}`。预期 {row['expected']['report']}，"
                         f"观察到 {row['native_report']}，退出码 {row['exit_code']}。")
    lines.extend(("", "## 规则映射与提交锁", "",
                  "| 案例 | 规则与绑定类 | 键 |",
                  "|---|---|---|"))
    for name, item in mapping[0]["rule_assignments"].items():
        for field, binding in item["bindings"].items():
            lines.append(f"| {name} · {field} | {binding['rule']} `{binding['class']}` | "
                         f"{'、'.join(f'`{key}`' for key in binding['keys']) or '—'} |")
    lines.extend(("", "冻结的 Exp 5 引擎及比较器源码变更为 0，新增引擎内 Kyverno 特例为 0。"
                  "具体适配增量是 `ConfiguredReadSet.acquire` 将声明的执行期谓词键加入共享快照读集，"
                  "以及夹具把 OCI digest、公钥变化、副本范围和 ConfigMap 状态投影到既有键。"
                  "因此运行仍需要一个新桥接层，不能宣称完全零适配。"
                  "普通回放每个单元至多成功一次，K05 的关闭和重新开放共用同一签发记录。"
                  "见证消费只用于试验隔离，未计为 Kyverno 的 R5 证据。", ""))
    for row in (r for r in mapping if r["record"] == "exp6_etcd_decision"):
        if row["step"] == "K01_restored" and row["wire_evidence"]:
            facts = row["gate_facts"]
            current = row["wire_evidence"]["compares"]["/artifact/app"]
            lines.append(f"- K01 恢复 D0 时，签发期制品版本为 {facts['artifact_modrev_issued']}，"
                         f"回滚后事务锁定版本 {current}。")
        if row["atomic_race_aborted"] is not None:
            wire = row["wire_evidence"] or {}
            lines.append(f"- {row['step']} 的变更键为 `{', '.join(wire.get('changed_compare_keys', []))}`，"
                         f"`succeeded={wire.get('succeeded')}`，账本写入为 {'无' if row['ledger_entry'] is None else '有'}。")
    lines.extend(("", "## 复核材料", "",
                  "角色 A 和 B 分别读取冻结输入并写独立原始流。两路完成后才合并，"
                  "这是输入与执行的隔离，由同一实现者准备，不能计作独立人员复现。",
                  "Kyverno 运行于环回隔离网络，没有集群调用。K05 使用 CLI Values 注入 ConfigMap 状态。",
                  f"规则书 SHA-256 为 `{pin['rulebook_sha256']}`。",
                  f"冻结清单 SHA-256 为 `{freeze}`。",
                  f"Kyverno 二进制 SHA-256 为 `{next(digest for label, digest in pin['tool_sha256'].items() if label.endswith('/exp6/toolchain/kyverno'))}`。",
                  f"合并 JSONL SHA-256 为 `{raw_sha}`。[完整 JSONL]({BASENAME}_raw.jsonl)", "",
                  "[镜像签名与 digest](https://release-1-18-0.kyverno.io/docs/policy-types/cluster-policy/verify-images/overview/) · "
                  "[条件行为](https://release-1-18-0.kyverno.io/docs/policy-types/cluster-policy/preconditions/) · "
                  "[CLI](https://release-1-18-0.kyverno.io/docs/subprojects/kyverno-cli/) · "
                  "[v1.18.2 发布版本](https://github.com/kyverno/kyverno/releases/tag/v1.18.2)", ""))
    for issue in status["execution_errors"]:
        lines.append(f"- 执行错误 `{issue}`。")
    return "\n".join(lines)


def run():
    freeze = verify("comparison")
    pin = read(LOCK)
    native, a_hash = load_role("native", "exp6_native_design", "exp6_native_summary", freeze)
    mapped, b_hash = load_role("etcd", "exp6_mapping_design", "exp6_etcd_summary", freeze)
    answers, results = compare(native, mapped)
    abstained, = (r for r in mapped if r["record"] == "exp6_mapping_abstain")
    valid_r6 = abstained["outcome"] == "AMBIGUOUS" and abstained["etcd_operations"] == 0
    ordinary = [r for r in results if r["atomic_race_aborted"] is None]
    races = [r for r in results if r["atomic_race_aborted"] is not None]
    errors = native[-1]["errors"] + mapped[-1]["errors"]
    ok = (native[-1]["matched"] == len(answers) == 13 and len(ordinary) == ALLOWED_STEPS and len(races) == 2
          and all(r["matches"] for r in results) and valid_r6 and not errors)
    summary = {"record": "exp6_summary", "status": "COMPLETE_AWAITING_REVIEW" if ok else "RESULTS_WITH_DISCREPANCIES",
               "freeze_sha256": freeze, "rulebook_sha256": pin["rulebook_sha256"],
               "ordinary_matches": sum(r["matches"] for r in ordinary), "ordinary_observed": len(ordinary),
               "atomic_aborts": sum(r["atomic_race_aborted"] is True for r in races), "race_observed": len(races),
               "native_matched": native[-1]["matched"], "native_attempted": native[-1]["attempted"],
               "R6_ambiguous_cases": [abstained["case"]] if valid_r6 else [], "native_evidence_sha256": a_hash,
               "mapper_evidence_sha256": b_hash, "execution_errors": errors, "model_api_calls": 0, "cluster_api_calls": 0}
    raw = ROOT / "reports" / f"{BASENAME}_raw.jsonl"
    report = ROOT / "reports" / f"{BASENAME}_report.md"
    require(not report.exists(), "Exp 6 report already exists")
    with raw.open("x", encoding="utf-8") as stream:
        emit(stream, {"record": "exp6_experiment_design", "freeze_sha256": freeze, "upstream_clauses": read(DATA / "upstream.json")})
        for row in native + mapped + results + [summary]:
            emit(stream, row)
    with report.open("x", encoding="utf-8") as stream:
        stream.write(render(pin, summary, results, native, mapped, fingerprint(raw), freeze))
    print(summary, flush=True)


if __name__ == "__main__":
    run()
