"""Run the zero-inference Exp 3 gate and retain its outcome and evidence."""

from collections import Counter, defaultdict
from fractions import Fraction
from hashlib import sha256
import json
from ..contracts.schemas import canonical
from ..contracts.transcript_auditor import planner_input
from .exp3_benchmark_builder import BENCHMARK
from .exp3_offline import file_digest, gate, load_benchmark
from .stage2_probe_tree import ROOT
from .stage4_metrics import DRAWS, SEED, cluster_mean
from .stage4_paired_eval import freeze


BASENAME = "exp3_diagnostic_generalization"
EXP2_PINS = {
    "csr_spec_exp/experiments/exp2_oracle.py": "54b83cf4c949a8283f582dc5c1c407510c55a6fdf7a062ab30add74ca2a52fce",
    "csr_spec_exp/experiments/exp2_oracle_test.py": "d683f83ea2192e0bc088c188c9d55a2a0aa7270397eb0e6839998f09d3a99cf4",
    "csr_spec_exp/experiments/exp2_orthogonal_contracts.py": "b86f0e7f1ab9cc6cb4bc5143ec9617ed50981c639d5c3856576f789a22c5f266",
    "csr_spec_exp/experiments/exp2_systems.py": "44cc1fdd0571b10e2d439ec9d96a625094e772c50901149594394e60d66e67f3",
    "reports/exp2_orthogonal_contracts_raw.jsonl": "8e9527f71508c6aefe2646c1e3f1d7773d0308a8920b52a58402ef77176b7eed",
    "reports/exp2_orthogonal_contracts_report.md": "a0dd98e200ecc5459d3c00ee7b731602cdef7a64dd372777a980a1d503ebb686",
}
ERRORS = ("E1_collision", "E2a_wrong_action", "E2b_parse_error", "E3_missed_probe")


def verify_history():
    locks, tasks = freeze()
    with (ROOT / "reports/exp2_orthogonal_contracts_raw.jsonl").open(encoding="utf-8") as source:
        design = json.loads(next(source))
    if locks != design["archive_locks"] or len(tasks) != 48:
        raise ValueError("Frozen prior interface or task design changed")
    expected = design["frozen_artifacts_sha256"] | EXP2_PINS
    for name, value in expected.items():
        if file_digest(ROOT / name) != value:
            raise ValueError(f"Frozen source or archive changed: {name}")
    oracle_lock = ROOT / "jianghua/exp2_orthogonal_contracts/oracle.sha256"
    if oracle_lock.read_text(encoding="ascii").split()[0] != EXP2_PINS["csr_spec_exp/experiments/exp2_oracle.py"]:
        raise ValueError("Exp 2 oracle lock changed")
    return locks, len(expected)


def classify(row, states):
    if row["success"]:
        return None
    if row["failure"]:
        return "E2b_parse_error"
    state = states[row["id"]]
    peers = [other for other in states.values() if other.context == state.context and other.initial == state.initial]
    if row["subset"] == "A" and row["action"] in {other.data["repair"] for other in peers}:
        return "E1_collision"
    if row["subset"] == "B2":
        for step in row["active_path"]:
            peers = [other for other in peers if other.responses[step["probe"]] == state.responses[step["probe"]]]
        if len({other.data["repair"] for other in peers}) > 1:
            return "E3_missed_probe"
    # This includes choosing an action that is incorrect for every member of
    # a collision pair; ambiguity does not excuse that decision.
    return "E2a_wrong_action"


def wire(row):
    return canonical({"K_0": row["K_0"], "T": row["actual_T"]})


def summarize(rows, dev):
    result = {}
    for system in ("Opt_DP", "Rule_Static"):
        trial = [row for row in rows if row["system"] == system]
        by_wire = defaultdict(set)
        for row in trial:
            by_wire[wire(row)].add(row["mechanism"])
        for state in dev:
            by_wire[planner_input(state.context, state.initial)].add(state.data["mechanism"])
        result[system] = {}
        for subset in ("A", "B1", "B2", "All"):
            chosen = [row for row in trial if subset == "All" or row["subset"] == subset]
            accuracy = defaultdict(list)
            count = Counter(dict.fromkeys(ERRORS, 0))
            for row in chosen:
                key = wire(row)
                accuracy[key].append(int(row["success"]))
                if row["error_class"]:
                    count[row["error_class"]] += 1
            cluster = cluster_mean([(row["mechanism"], int(row["success"])) for row in chosen])
            n = len(chosen)
            successes = sum(row["success"] for row in chosen)
            if sum(count.values()) + successes != n:
                raise ValueError("Error classes did not partition the errors")
            unseen = sum(not (by_wire[wire(row)] - {row["mechanism"]}) for row in chosen)
            distribution = Counter(str(Fraction(sum(matches), len(matches))) for matches in accuracy.values())
            result[system][subset] = {
                "n": n, "successes": successes, "rate": successes / n, "cluster_95_ci": cluster["ci95"],
                "mechanism_clusters": cluster["families"], "errors": dict(count),
                "actual_distinct_T": len({canonical(row["actual_T"]) for row in chosen}),
                "actual_distinct_K0_T": len(accuracy),
                "unseen_against_other_mechanisms": {"count": unseen, "total": n, "rate": unseen / n},
                "per_transcript_accuracy_distribution": dict(distribution),
            }
    return result


def report(path, metadata, offline, summary, states):
    sizes = offline["class_sizes"]
    groups = offline["mechanism_clusters_by_subset"]
    total = sum(sizes.values())
    optimum = offline["optimal_successes"]
    pool_optimum = sum(optimum.values())
    depth_rows = "，".join(f"{count} 题用 {depth} 个" for depth, count in sorted(offline["B2_optimal_path_depths"].items()))
    evidence = offline["causal_non_ok_observations_annotated"]
    lines = [
        "# Exp 3 冻结词表下的故障机制诊断泛化 · Phase 3.1 复审", "",
        f"**{summary['status']}**。只完成 Phase 3.1，等待人工复审。DeepSeek API 调用与本地 Qwen 生成均为 0。", "",
        f"冻结基准 SHA-256 为 `{metadata['benchmark_sha256']}`。"
        f"使用 {total} 个独立编写的合成故障夹具和 {offline['development_cases']} 个独立机制开发夹具。"
        "接口保持 83 个符号、8 个只读探针、31 个修复动作和 B=5。"
        "Stage 1–4 与 Exp 2 的源码、归档及摘要通过前后核验。", "",
        "## Phase 3.1 门控", "",
        "| 门控 | 结果 |", "|---|---|",
        f"| 题数 / 独立机制簇 | A {sizes['A']}/{groups['A']}，B1 {sizes['B1']}/{groups['B1']}，B2 {sizes['B2']}/{groups['B2']} |",
        f"| 等权精确 DP 上限 | A {optimum['A']}/{sizes['A']}（50.0%），B1 {optimum['B1']}/{sizes['B1']}（100%），"
        f"B2 {optimum['B2']}/{sizes['B2']}（100%），整体 {pool_optimum}/{total}（{pool_optimum / total:.2%}） |",
        f"| Opt_DP 实际可达的不同终止 T | 整体 {offline['actual_distinct_T']}，A/B1/B2 分别为 "
        f"{offline['distinct_T_by_subset']['A']}/{offline['distinct_T_by_subset']['B1']}/{offline['distinct_T_by_subset']['B2']} |",
        f"| B2 主动探针 | {depth_rows}。初始信号另占 1 个符号。含初始信号共有 {offline['distinct_B2_paths']} 条完整诊断路径，"
        f"仅追加探针序列共有 {offline['distinct_B2_probe_suffixes']} 种 |",
        f"| B1 末尾观测消融 | 全部以 checks=DENY 结束。{offline['B1_early_only_distinct']} 个较早前缀可区分，"
        "单独使用同阶段的末尾符号时仍有多个真值修复 |",
        f"| 留一机制模板 | 跨子集机制重叠 {offline['cross_subset_mechanism_overlaps']}，终止 T 跨机制重叠 "
        f"{offline['phase_blind_shared_T_count']}，完整 (K₀,T) 跨机制重叠 {offline['leave_one_mechanism_canonical_hits']}，"
        f"全探针签名跨机制重叠 {offline['leave_one_mechanism_full_probe_template_hits']} |",
        "", "跨机制终止转录检查覆盖 Opt_DP、Rule_Static 的完整重放及开发夹具。B2 在探测之前共享初始信号，"
        "逐步候选集和因果证书记录了信号如何被区分。", "",
        "## 因果证据", "",
        f"B1 的 {evidence['B1']} 个、B2 的 {evidence['B2']} 个非 OK 观测全部附有逐探针说明。"
        "基准中的 `causal_rationale` 说明修复如何解除故障，`causal_probe_evidence` 说明每个失败观测的来源及作用。"
        "离线检查验证注释覆盖和冻结编码合法性，合成夹具的运维因果合理性提交人工复审。", "",
        "| 夹具 | 机制 | 非 OK 观测 | 修复因果链 |", "|---|---|---|---|",
    ]
    for state in states:
        row = state.data
        if row["subset"] == "A":
            continue
        affected = ", ".join(
            f"{probe}={fact['code']}" + (f" ({fact['changed_fields'][0]})" if fact["changed_fields"] else "")
            for probe, fact in row["facts"].items() if fact["code"] != "OK"
        )
        lines.append(f"| {row['id']} | {row['mechanism']} | {affected} | {row['causal_rationale']} |")
    for overlap in offline["cross_mechanism_transcript_overlaps"]:
        lines.extend(["", f"跨机制模板 SHA-256 为 `{overlap['transcript_sha256']}`。"])
        lines.extend(["", "| 夹具 | 机制组 | 已知阶段 | 真值修复 |", "|---|---|---|---|"])
        for item in overlap["members"]:
            lines.append(f"| {item['case']} | {item['group']} | {item['phase']} | {item['repair']} |")
        lines.append("")
    lines.extend([
        "", "## 离线对照", "",
        f"95% 区间按机制簇进行 {DRAWS:,} 次 bootstrap。区间描述本合成集合的簇重采样。"
        "完整输入未见率以其他机制与开发组为参照，单独的 T 模板重叠见门控。"
        "E1 计入选择碰撞对另一合法真值导致的错误。E2a 也包含对碰撞两端均错误的动作。", "",
        "| 方法 | 子集 | 成功 | 95% CI | 不同 T / 不同 (K₀,T) | E1 | E2a | E2b | E3 |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ])
    for system, subsets in summary["offline_metrics"].items():
        for subset, m in subsets.items():
            low, high = m["cluster_95_ci"]
            err = " | ".join(str(m["errors"][key]) for key in ERRORS)
            lines.append(
                f"| {system} | {subset} | {m['successes']}/{m['n']} | [{low:.1%}, {high:.1%}] | "
                f"{m['actual_distinct_T']} / {m['actual_distinct_K0_T']} | {err} |"
            )
    lines.extend([
        "",
        "各子集的未见完整输入比例、逐转录准确率分布、10 份碰撞证书、B2 因果路径证书与预算审计均保存在 JSONL。"
        "LLM 成功率、错误分解、模型 Token 和模型延迟待测。", "",
        f"[原始记录]({BASENAME}_raw.jsonl) · [冻结基准](../jianghua/{BASENAME}/{BENCHMARK.name})"
        f" · [v1 阻塞卷宗](../jianghua/{BASENAME}/v1_blocked/{BASENAME}_report.md)", "",
    ])
    with path.open("x", encoding="utf-8") as out:
        out.write("\n".join(lines))


def run(output):
    locks, archived = verify_history()
    benchmark_hash, interface, states, dev = load_benchmark()
    metadata = {
        "record": "exp3_design", "phase": "3.1", "benchmark_sha256": benchmark_hash,
        "benchmark_file": BENCHMARK.relative_to(ROOT).as_posix(), "frozen_archives": archived,
        "locks": locks, "interface": interface["version"], "budget": interface["budget"],
        "probes": len(interface["probes"]), "repairs": len(interface["repairs"]),
        "alphabet_size": interface["alphabet_size"], "bootstrap_draws": DRAWS, "bootstrap_seed": SEED,
    }
    offline, certs, exact, static = gate(states, dev, interface)
    state_map = {state.data["id"]: state for state in states}
    rows = [row | {"error_class": classify(row, state_map)} for row in (*exact, *static)]
    summary = {
        "record": "exp3_summary", "status": "OFFLINE_PASSED" if offline["passed"] else "BLOCKED_OFFLINE_GATE",
        "benchmark_sha256": benchmark_hash, "stage3_2_started": False, "live_model_trials": 0,
        "api_calls": 0, "local_generation_calls": 0, "model_usage": None, "model_latency": None,
        "offline_metrics": summarize(rows, dev),
    }
    if verify_history() != (locks, archived) or file_digest(BENCHMARK) != benchmark_hash:
        raise ValueError("Frozen evidence changed")
    raw_path = output / f"{BASENAME}_raw.jsonl"
    report_path = output / f"{BASENAME}_report.md"
    if report_path.exists():
        raise FileExistsError(report_path)
    with raw_path.open("x", encoding="utf-8") as raw:
        cases = [{"record": "exp3_fixture", **state.data} for state in (*states, *dev)]
        for record in (metadata, *cases, *certs, offline, *rows, summary):
            print(json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False), file=raw)
    report(report_path, metadata, offline, summary, states)
    return summary


def main():
    summary = run(ROOT / "reports")
    print(summary["status"], "live_model_trials =", summary["live_model_trials"])
    return 0 if summary["status"] == "OFFLINE_PASSED" else 2


if __name__ == "__main__":
    raise SystemExit(main())
