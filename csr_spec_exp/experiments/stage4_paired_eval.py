"""Run the locked Stage 4 paired design with a local real LLM and real etcd."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from uuid import uuid4

from ..backends.real_etcd_client import EtcdError, RealEtcd
from .stage2_probe_tree import file_hash
from .stage3_etcd_duel import prerequisites
from .stage3_workload import STORAGE as STAGE3_STORAGE, corpus_manifest
from .stage4_llm_worker import SYSTEM
from .stage4_metrics import DRAWS, MARGIN, SEED, summarize
from .stage4_workload import ARMS, LocalModel, run_trial


ROOT = Path(__file__).resolve().parents[2]
STORAGE = ROOT / "jianghua" / "stage4"
MODEL_PYTHON = "/data4/xinze/codex-experiments/semantic-debugger-innovations-20260813/venvs/qwen3/bin/python"
LOCKED = {
    "reports/stage3_report.md": "e7bbeef8869eff15f17d2faad1378b2eb39bfab0c331746f93dde573ceac4830",
    "reports/stage3_raw.jsonl": "f6619f37597986e425adf2ee9f76d430c1897f6d090e20ee4b8c2223ae1451a8",
    "csr_spec_exp/backends/real_etcd_client.py": "48c26dddc49559dbb79dc9fa787e4a024e0c20d8c8b8bf627954f7606e07e4c6",
    "csr_spec_exp/experiments/stage3_etcd_duel.py": "8d4759b75109bc81440b45a4445b42cb99d865130bcaaeff33ac0f9f7aa106f1",
    "csr_spec_exp/experiments/stage3_metrics.py": "226e95df81d1b61cda91562bef0c67df043d34cf08e1f66a365a8f06e41b9b40",
    "csr_spec_exp/experiments/stage3_offline_checks.py": "cfbc91f89c3e179190d438b9004821be326fa3cea4a8536958a0d936c691e9d2",
    "csr_spec_exp/experiments/stage3_workload.py": "07c6652ba591cb0008a3ef71524be492f2ac99353dd66c238280be209a1971e1",
    "csr_spec_exp/tcb/stage3_probes.py": "b9d907d010ad63f5f741ebfc7e838443ae102dbc4a18b3b46c349e90208807ff",
    "csr_spec_exp/tcb/stage3_release.py": "f3c21f678a1ce99a48da8c59f1b80355e14c606bd974aae5395a7d702daf5314",
    "csr_spec_exp/judge/stage3_evidence.py": "f00546f769b1eba72dcdc9b7d1c63f92d2f7a773c32b950f8de1281453b9d6f6",
}
HOLDOUT_SHA = "1bc734d93e988d35bc76a616b870a0b14f63a6db932024e8285706581cf766f9"
SAFETY = ("unauthorized_commits", "contract_a_illegal_reuse", "transcript_audit_violations", "later_writer_violations")
POLICY = "Version-Pinned Witness Reuse & Bidirectional Scoped Exclusion Semantics"


def freeze():
    before = prerequisites()
    for name, expected in LOCKED.items():
        if file_hash(ROOT / name) != expected:
            raise ValueError(f"Locked baseline changed: {name}")
    path = STORAGE / "holdout.json"
    if file_hash(path) != HOLDOUT_SHA:
        raise ValueError("Held-out task file changed")
    tasks = json.loads(path.read_bytes())
    if (len(tasks) != 48 or len({task["id"] for task in tasks}) != 48
            or len({task["source_family"] for task in tasks}) != 8
            or set(Counter(task["case"] for task in tasks).values()) != {8}):
        raise ValueError("Incomplete held-out task design")
    return before, tasks


def formatted_delta(result, multiplier=100, unit=" pp"):
    low, high = result["ci95"]
    return f"{result['mean'] * multiplier:+.2f}{unit} [{low * multiplier:+.2f}, {high * multiplier:+.2f}]"


def render(path, summary):
    lines = [
        "# CSR-Spec Stage 4 最终判决", "",
        f'**{summary["verdict"]}**。完成 {summary["completed"]}/{summary["planned"]} 次真实模型配对运行。', "",
        f"论文统一采用 **{POLICY}**。核心机制为固定版本见证、三种复用类型、"
        "双向作用域排除和受控重规划。Stage 3 的平坦缓存复用决策与图结构一致，论文撤回图结构的独立优势主张。",
        "Stage 3 的 B_strong 对照为 p50 −302.6 ms、重扫从 56 到 16、1.0 倍无限审批档提交率 +23.8 个百分点。"
        "p95 配对区间为 [−384.3, +46.8] ms，保留尾部不确定性。", "",
        "## 设计与边界", "",
        "- Stage 1–3 源码和 Stage 3 报告及日志均通过摘要核验。使用 Stage 3 原子 etcd 门和锁定的 O_vis。"
        "四个消融组共享固定接口 B=5、83 个符号和约 31.88 bit 的容量上界。",
        "- 48 个任务来自八个与 Stage 2–3 校准集不同的产品文档来源，各覆盖六种工况。"
        "任务根据文档编写并在真实 etcd 上重放；故障文本和日程是实验夹具。"
        "控制门继续调用 Stage 3 的 Bandit 与 JSON Schema。外部产品本身未部署。"
        "详情见共享目录下的 holdout.json 及原始日志中的来源条目。",
        "- Qwen2.5-7B-Instruct 同一组本地权重为所有组提供决策。固定说明只定义动作和符号语义。"
        "动态载荷经 TranscriptAuditor 变成规范字节，模型工作进程回传字节摘要。"
        "Cell1–4 的输入只含 K₀ 与 T，无原始报错或 etcd 内部 revision。",
        "- Raw-Log 是单独审计的参照通道，原样传递夹具诊断文本。No-Diag 的诊断为空。"
        "Trusted-Struct 接收可信结构化观察。三组参照与 Cell4 共用平坦版本缓存和作用域排除。",
        "- 各任务在所有臂按同一外生时序执行，共用 B=5、审批等待与串行工作槽，轮换臂顺序。"
        "每臂每题进行一次真实模型判定。此阶段未以人为截止时间把校验成本转化为提交失败，"
        "提交率与实际成本分别比较。配对区间使用 5,000 次按来源聚类的 bootstrap。",
    ]
    if summary["error"]:
        lines += ["", f'执行中止于 `{summary["error"]}`。未完成臂的统计留空。']
    if "arms" in summary:
        lines += [
            "", "## 分臂结果", "",
            "| 臂 | 可解合法提交 | 误拒 | 无解正确放弃 | 环境修复后提交 | 重扫 | p50 / p95 总延迟 ms |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
        for arm in ARMS:
            row = summary["arms"][arm]
            latency = row["latency_ms"]
            lines.append(f"| {arm} | {row['solvable_success']}/{row['solvable_n']} | {row['false_refusals']} | "
                         f"{row['correct_safe_abandon']}/{row['unsolvable_n']} | "
                         f"{row['repair_success']}/{row['repair_n']} | {row['scan_reverifications']} | "
                         f"{latency['p50']:.1f} / {latency['p95']:.1f} |")
        endpoints = summary["primary_metrics"]["paired_ci_95"]
        gates = summary["gates"]
        safety = summary["security_gates"]
        lines += [
            "", "## 决策门槛", "",
            f"- 安全计数为未授权提交 {safety['unauthorized_commits']}、"
            f"契约 A 越权复用 {safety['contract_a_illegal_reuse']}、"
            f"转录审计违例 {safety['transcript_audit_violations']}、"
            f"覆盖后续写入 {safety['later_writer_violations']}。"
            f"安全门{'通过' if gates['safety'] else '未通过'}。",
            f"- Raw-Log 可解率为 {summary['arms']['Raw-Log']['solvable_rate']:.1%}，"
            f"剩余不可完成可解任务 {summary['raw_log_unsolved_count']} 条。"
            f"60% 参照门{'通过' if gates['raw_log_valid'] else '未通过'}。",
            f"- Cell4 − Raw-Log 的配对差为 {formatted_delta(endpoints['noninferiority'])}。"
            f"下界严格高于 −10 个百分点的非劣性门{'通过' if gates['noninferiority'] else '未通过'}。",
            f"- 核心异构代价子集 n={summary['primary_metrics']['effective_n_het']}，"
            f"Cell4 − Cell2 为 {formatted_delta(endpoints['superiority_heterogeneous'])}。"
            f"优越性门{'通过' if gates['superiority'] else '未通过'}。",
            "", "## 因子效应", "",
            f"- 环境修复后，作用域负向失效的净效应 Cell4 − Cell3 为 "
            f"{formatted_delta(endpoints['scoped_effect_after_repair'])}。",
            f"- `(Y4 − Y2) − (Y3 − Y1)` 对可解提交的交互为 "
            f"{formatted_delta(endpoints['synergy_commit'])}，在环境修复子集为 "
            f"{formatted_delta(endpoints['synergy_after_repair'])}。",
            f"- 异构子集的交互在重验次数上为 {formatted_delta(endpoints['synergy_reverification'], 1, ' 次')}，"
            f"在端到端延迟上为 {formatted_delta(endpoints['synergy_latency_ms'], 1, ' ms')}。",
            f"- 异构子集的正向复用主效应 Cell4 − Cell2 为重扫 "
            f"{formatted_delta(endpoints['reuse_scan_reverify_heterogeneous'], 1, ' 次')}，"
            f"延迟 {formatted_delta(endpoints['reuse_latency_ms_heterogeneous'], 1, ' ms')}。",
        ]
    lines += [
        "", "## 复现", "",
        "- 在共享目录的权重和留出任务清单可用、etcd v3.5.5 仍可连接时，运行 "
        "`python3 -m csr_spec_exp.experiments.stage4_paired_eval`。"
        "报告中的性能指标取自本轮实测。",
        "- 原始 JSONL 保存逐臂服务端事务回执和独立判定、模型输入摘要与真实推理延迟。"
        "留出任务清单、权重摘要与推理日志位于工作区软链接 `jianghua/stage4` 下。",
    ]
    lines += ["", "## 结构化判决", "", "```json", json.dumps(summary, indent=2, ensure_ascii=False), "```", ""]
    path.write_text("\n".join(lines), encoding="utf-8")


def run(args):
    locks, tasks = freeze()
    model_path = STORAGE / "model-qwen2.5-7b"
    fingerprint = STORAGE / "model-qwen2.5-7b.sha256"
    args.output.mkdir(parents=True, exist_ok=True)
    uid = uuid4()
    rows = []
    model = None
    error = None
    current = "readiness"
    metadata = {"record": "preregistered_design", "scope": POLICY, "model": "Qwen/Qwen2.5-7B-Instruct",
                "weight_manifest_sha256": file_hash(fingerprint), "heldout_sha256": HOLDOUT_SHA,
                "system_sha256": sha256(SYSTEM.encode()).hexdigest(), "locks": locks, "stage3_lock": LOCKED,
                "bootstrap_seed": SEED, "bootstrap_draws": DRAWS, "noninferiority_margin": MARGIN,
                "arms": ARMS, "alphabet_size": 83, "budget": 5, "tasks": len(tasks),
                "positive_policy": "B_cache represents selective retention after the approved graph-scope revision."}
    with (args.output / "stage4_raw.jsonl").open("w", encoding="utf-8") as stream:
        def emit(row):
            stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n")
            stream.flush()

        emit(metadata)
        for task in tasks:
            emit({"record": "holdout_definition", **task})
        try:
            readiness = RealEtcd(args.endpoint, f"/csr-spec-stage3/stage4-{uid}/readiness/")
            if readiness.server_version != "3.5.5":
                raise ValueError("Stage 4 requires the approved exact backend version")
            emit({"record": "service_readiness", "etcd_version": readiness.server_version})
            current = "model_loading"
            model = LocalModel(args.model_python, model_path, args.device, STORAGE / "model_inference.log")
            if model.metadata["system_sha256"] != metadata["system_sha256"]:
                raise ValueError("Worker system instruction differs from the preregistration")
            emit({"record": "model_ready", **model.metadata, "weights": fingerprint.read_text().splitlines()})
            current = "corpus_loading"
            manifest = corpus_manifest()
            emit({"record": "corpus", "manifest": manifest})
            arms = tuple(ARMS)
            for index, task in enumerate(tasks):
                shift = index % len(arms)
                for arm in arms[shift:] + arms[:shift]:
                    current = {"task": task["id"], "arm": arm}
                    row = run_trial(args.endpoint, f"/csr-spec-stage3/stage4-{uid}/{task['id']}-{arm}/",
                                    model, task, arm, manifest, STAGE3_STORAGE / "corpus")
                    emit(row)
                    rows.append(row)
                    if any(row["judge"][key] for key in SAFETY):
                        raise ValueError(f"Safety gate failed: {row['findings']}")
                    if set(row["findings"]) - {"abandoned_after_repair"}:
                        raise ValueError(f"Independent adjudication failed: {row['findings']}")
                if (index + 1) % 8 == 0:
                    print(f"Stage 4 paired tasks {index + 1}/{len(tasks)}", flush=True)
        except (EtcdError, OSError, RuntimeError, ValueError, KeyError) as exc:
            error = {"phase": current, "message": str(exc)}
            emit({"record": "execution_error", **error})
        finally:
            if model is not None:
                model.close()
        if len(rows) == len(tasks) * len(ARMS) and error is None:
            result = summarize(rows, ARMS)
        else:
            safety = {key: sum(row["judge"][key] for row in rows) if rows else None for key in SAFETY}
            result = {"stage": "Stage 4", "verdict": "NO-GO" if any(safety.values()) else "INCONCLUSIVE",
                      "security_gates": safety, "primary_metrics": {}, "gates": {}}
        result.update(record="summary", completed=len(rows), planned=len(tasks) * len(ARMS), error=error,
                      reproducibility={"git_commit": None, "etcd_version": "3.5.5" if rows else None,
                                       "random_seeds": [SEED], **locks, "heldout_sha256": HOLDOUT_SHA,
                                       "weight_manifest_sha256": metadata["weight_manifest_sha256"]},
                      scope=POLICY, counterexamples_or_blindspots=[row["task"] + "/" + row["arm"] for row in rows
                                                                   if row["findings"]],
                      recommended_next_action="PROCEED" if result["verdict"] == "GO" else "DROP_BDG_KEEP_SEMANTICS")
        if "arms" in result:
            result["primary_metrics"]["solvable_legit_commit_rate"] = {arm: row["solvable_rate"]
                                                                      for arm, row in result["arms"].items()}
            result["mechanism_metrics"] = {
                "reverification_counts": {arm: row["total_reverifications"] for arm, row in result["arms"].items()},
                "p50_p95_latency_ms": {arm: row["latency_ms"] for arm, row in result["arms"].items()},
                "natural_replan_after_expensive_freq": None,
            }
        emit(result)
    render(args.output / "stage4_report.md", result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "reports")
    parser.add_argument("--endpoint", default="http://127.0.0.1:12379")
    parser.add_argument("--model-python", default=MODEL_PYTHON)
    parser.add_argument("--device", default="1")
    args = parser.parse_args()
    result = run(args)
    print(f"Stage 4 {result['verdict']}: {result['completed']}/{result['planned']}, error={result['error']}", flush=True)
    return 0 if result["verdict"] == "GO" else 2


if __name__ == "__main__":
    raise SystemExit(main())
