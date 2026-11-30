"""Two-arm zero-information menu projection comparison against frozen Exp 3."""

import argparse
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess

from ..contracts.schemas import canonical
from .exp3_diagnostic_generalization import ERRORS, verify_history
from .exp3_live import verify_rule, adjudicate
from .exp3_live_report import arm_metrics, b2_behavior, telemetry, show_latency
from .exp3_models import DeepSeekText, KEY_FILE, MAX_TOKENS, MODEL_PYTHON, QwenText, STORAGE, SYSTEM, messages_for, wire_hash
from .exp3_offline import attach_identity, bounded, load_benchmark, read_input
from .stage2_probe_tree import ROOT, planner_menus, require
from .stage4_metrics import DRAWS, SEED, cluster_mean


BASENAME = "exp3b_explicit_menu"
ARM = "LLM_Bounded_ExplicitMenu"
STORE = ROOT / "jianghua" / BASENAME
BENCHMARK_SHA = "e49f42ede0b7b7f16b7b5e42c78d450cf0326c443357b672555233a8b7c9b52c"
BASELINE_SHA = {
    "exp3_diagnostic_generalization_report.md": "dd43fda9c849b49a5da7b0be7fe2d38581ec2f7eeaf6482644a91f4af4db28fa",
    "exp3_diagnostic_generalization_raw.jsonl": "be3e32969a89750348a6dd64d216fe46ea86f7102a6d5f9c0922a1c026441e53",
}
SYSTEM_MENU = SYSTEM.replace(
    "Respond with exactly one literal identifier from K_0.repairs or, where allowed, K_0.probes.",
    "Respond with exactly one literal identifier from allowed_menus.repairs "
    "or, when nonempty, allowed_menus.probes. If allowed_menus.probes is empty, "
    "select only from allowed_menus.repairs.",
).replace(
    "When T has reached the budget, choose a repair.",
    "allowed_menus.remaining_budget is the number of observation symbols still available. "
    "Use only the current allowed_menus, never the full menus in K_0.",
)


def project(wire):
    context, transcript = read_input(wire)
    menus = planner_menus(context, transcript)
    return {**menus, "remaining_budget": context["budget"] - len(transcript.symbols)}


def explicit_messages_for(wire, history=()):
    messages = messages_for(wire, history)
    messages[0]["content"] = SYSTEM_MENU
    for message in messages:
        if message["role"] == "user":
            source = message["content"].encode("ascii")
            data = json.loads(source)
            data["allowed_menus"] = project(source)
            message["content"] = canonical(data).decode("ascii")
    return messages


def policy(adapter, wire, history):
    # `bounded` calls this callback only after TranscriptAuditor.invoke has
    # accepted the original canonical bytes. Previous user turns reconstruct
    # the already audited prefixes and previous assistant turns are own actions.
    messages = explicit_messages_for(wire, history)
    receipt = adapter.complete(messages)
    require(receipt["messages_sha256"] == wire_hash(canonical(messages)), "Provider conversation digest does not match")
    return receipt | {
        "wire_sha256": wire_hash(wire),
        "allowed_menus": project(wire),
        "projected_user_sha256": wire_hash(messages[-1]["content"].encode("ascii")),
    }


class QwenMenuText(QwenText):
    """Use the frozen text worker and keep its auxiliary log with Exp 3b."""

    def __init__(self, gpu):
        self.log = (STORE / "qwen_text_worker.log").open("a", encoding="utf-8")
        env = dict(os.environ, CUDA_VISIBLE_DEVICES=str(gpu), PYTHONDONTWRITEBYTECODE="1")
        self.process = subprocess.Popen(
            [MODEL_PYTHON, "-u", "-m", "csr_spec_exp.experiments.exp3_qwen_worker",
             str(STORAGE / "model-qwen2.5-7b"), str(MAX_TOKENS)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log, env=env,
        )
        try:
            self.ready = self.read()
        except Exception:
            self.close()
            raise


def prior_evidence():
    directory = ROOT / "reports"
    for name, expected in BASELINE_SHA.items():
        require(sha256((directory / name).read_bytes()).hexdigest() == expected, f"Frozen Exp 3 artifact changed: {name}")
    with (directory / "exp3_diagnostic_generalization_raw.jsonl").open(encoding="utf-8") as stream:
        evidence = [json.loads(line) for line in stream]
    design, summary = evidence[0], evidence[-1]
    require(summary["status"] == "COMPLETE" and summary["benchmark_sha256"] == BENCHMARK_SHA,
            "Frozen Exp 3 reference does not match approved benchmark")
    rows = [row for row in evidence if row["record"] == "exp3_trial"]
    require(len(rows) == 352, "Frozen Exp 3 reference has incomplete arms")
    return design, summary, rows


def summarize(rows, states, dev, archived_summary, archived_rows, error):
    systems = {}
    behavior = {}
    pairs = {}
    for provider in ("DeepSeek", "Qwen"):
        name = f"{provider}/{ARM}"
        trials = [row for row in rows if row["system"] == name]
        if not trials:
            continue
        systems[name] = {}
        for subset in ("A", "B1", "B2", "All"):
            sample = [row for row in trials if subset == "All" or row["subset"] == subset]
            if sample:
                systems[name][subset] = arm_metrics(sample, dev) | {"telemetry": telemetry(sample)}
        b2 = [row for row in trials if row["subset"] == "B2"]
        if b2:
            behavior[name] = b2_behavior(b2, states)
        for baseline in ("LLM_Bounded", "LLM_RawLog", "LLM_NoDiag"):
            old = {row["id"]: row for row in archived_rows if row["system"] == f"{provider}/{baseline}"}
            contrast = {}
            for subset in ("A", "B1", "B2", "All"):
                paired = [(row["mechanism"], int(row["success"]) - int(old[row["id"]]["success"]))
                          for row in trials if subset == "All" or row["subset"] == subset]
                if paired:
                    contrast[subset] = cluster_mean(paired)
            pairs[f"{name} minus {provider}/{baseline}"] = contrast
    return {
        "record": "exp3b_summary", "status": "COMPLETE" if len(rows) == 88 and error is None else "INCOMPLETE",
        "benchmark_sha256": BENCHMARK_SHA, "completed_trials": len(rows), "planned_trials": 88, "error": error,
        "metrics": systems, "b2_probe_behavior": behavior, "paired_differences_cluster_ci95": pairs,
        "archived_exp3": {"source_sha256": BASELINE_SHA, "metrics": archived_summary["metrics"],
                          "b2_probe_behavior": archived_summary["b2_probe_behavior"]},
    }


def render(report, summary):
    before = summary["archived_exp3"]["metrics"]
    after = summary["metrics"]
    lines = [
        "# Exp 3b 显式菜单对照 · 终审", "",
        f"**{summary['status']}**。完成 {summary['completed_trials']}/{summary['planned_trials']} 个新增试验。等待人工终审。", "",
        f"冻结基准 SHA-256 为 `{BENCHMARK_SHA}`。原 Exp 3 的八个臂从校验通过的归档读取。"
        "两个新臂沿用原冻结接口、题目、模型适配器、16 Token 上限与单次严格文本解析。"
        "TranscriptAuditor 先校验原始 (K₀,T) 字节，再将由其计算的 allowed_menus 附到消息。"
        "历史仍只有已审计观测前缀和模型自己选择的探针。", "",
    ]
    if summary["error"]:
        lines.extend([f"运行中止于 {summary['error']}。", ""])
    lines.extend([
        "## 与原 Exp 3 并列比较", "",
        "95% CI 由 5,000 次机制簇 bootstrap 得出。E1 为选到真碰撞对另一端的正确动作。"
        "E2a 为选错修复，E2b 为无可解析的合法动作，E3 为 B2 在候选修复未被区分时终止探测。", "",
        "| 系统 | A | B1 | B2 | 整体（95% CI） | E1 | E2a | E2b | E3 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ])
    for name, subsets in (before | after).items():
        overall = subsets["All"]
        lo, hi = overall["cluster_ci95"]

        def score(subset):
            item = subsets.get(subset)
            return f"{item['successes']}/{item['n']}" if item else "—"

        errors = " | ".join(str(overall["errors"][kind]) for kind in ERRORS)
        lines.append(f"| {name} | {score('A')} | {score('B1')} | {score('B2')} | "
                     f"{score('All')}（{overall['rate']:.1%}, [{lo:.1%}, {hi:.1%}]） | {errors} |")
    lines.extend(["", "## 新臂分子集审计", "",
                  "| 系统 | 子集 | 95% CI | E1 | E2a | E2b | E3 |",
                  "|---|---|---:|---:|---:|---:|---:|"])
    for name, subsets in after.items():
        for subset in ("A", "B1", "B2"):
            if subset not in subsets:
                continue
            item = subsets[subset]
            lo, hi = item["cluster_ci95"]
            errors = " | ".join(str(item["errors"][kind]) for kind in ERRORS)
            lines.append(f"| {name} | {subset} | [{lo:.1%}, {hi:.1%}] | {errors} |")
    lines.extend(["", "## 同题配对效用差", "",
                  "| 显式菜单减原臂 | 整体差 | 95% CI |", "|---|---:|---:|"])
    for name, subsets in summary["paired_differences_cluster_ci95"].items():
        total = subsets["All"]
        lo, hi = total["ci95"]
        lines.append(f"| {name} | {100 * total['mean']:+.1f} pp | [{100 * lo:+.1f}, {100 * hi:+.1f}] pp |")
    lines.extend(["", "## B2 探针行为", "",
                  "| 系统 | 查询数分布 | 探针频次 | 重复 | 无区分增益 | 结束时唯一修复 |",
                  "|---|---|---|---:|---:|---:|"])
    for name, item in (summary["archived_exp3"]["b2_probe_behavior"] | summary["b2_probe_behavior"]).items():
        depths = ", ".join(f"{depth} 个 × {n} 题" for depth, n in sorted(item["query_count_histogram"].items()))
        counts = ", ".join(f"{name} × {n}" for name, n in sorted(item["probe_counts"].items())) or "—"
        lines.append(f"| {name} | {depths} | {counts} | {item['repeated_probes']} | "
                     f"{item['probes_that_did_not_reduce_repair_set']} | {item['unique_repair_at_termination']}/{item['n']} |")
    lines.extend(["", "## Token 与延迟", "",
                  "延迟为每题累计 p50 / p95（毫秒）。模型往返时间包含 API 传输或本地模型往返。"
                  "Qwen 的 GPU 生成时间独立计量。", "",
                  "| 系统 | 模型调用 | 输入 / 输出 Token | 模型往返 | GPU 生成 | 探针读取 | 解析 | 端到端 |",
                  "|---|---:|---:|---:|---:|---:|---:|---:|"])
    for name in (before | after):
        if "LLM_Bounded" not in name:
            continue
        subsets = (before | after)[name]
        stats = subsets["All"]["telemetry"]
        token = stats["token_usage"]
        elapsed = " | ".join(show_latency(stats, key) for key in
                             ("model_roundtrip", "gpu_generation", "probe_read", "parse", "end_to_end"))
        lines.append(f"| {name} | {stats['model_calls']} | {token['prompt_tokens']['total']} / "
                     f"{token['completion_tokens']['total']} | {elapsed} |")
    for name, subsets in after.items():
        result = subsets["All"]
        stats = result["telemetry"]
        failure_kinds = ", ".join(f"{kind} × {count}" for kind, count in result["parse_error_subtypes"].items()) or "0 次"
        api_detail = (f"HTTP 200 回执 {stats['api_http_200']}/{stats['api_http_attempts']}，传输重试 {stats['api_retries']} 次。"
                      if stats["api_http_attempts"] else f"本地单次生成 {stats['model_calls']} 次。")
        lines.extend(["", f"{name}。{api_detail}E2b 分类为 {failure_kinds}。"])
    lines.extend(["", f"[新增原始记录]({BASENAME}_raw.jsonl) · [原 Exp 3 报告](exp3_diagnostic_generalization_report.md)"
                  " · [原 Exp 3 日志](exp3_diagnostic_generalization_raw.jsonl)", ""])
    with report.open("x", encoding="utf-8") as out:
        out.write("\n".join(lines))


def run(gpu):
    history_before = verify_history()
    rule_hash = verify_rule()
    benchmark, interface, states, dev = load_benchmark()
    require(benchmark == BENCHMARK_SHA and len(states) == 44, "Unapproved Exp 3b benchmark")
    prior_design, prior_summary, prior_rows = prior_evidence()
    require(prior_design["rule_static_sha256"] == rule_hash, "Static arm lock differs from Exp 3")
    state_map = {state.data["id"]: state for state in states}
    STORE.mkdir(parents=True, exist_ok=True)
    report_dir = ROOT / "reports"
    report_path = report_dir / f"{BASENAME}_report.md"
    require(not report_path.exists(), "An Exp 3b report already exists")
    rows = []
    qwen = None
    error = None
    with (report_dir / f"{BASENAME}_raw.jsonl").open("x", encoding="utf-8") as raw:
        def emit(row):
            print(json.dumps(row, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False),
                  file=raw, flush=True)

        emit({"record": "exp3b_design", "benchmark_sha256": benchmark, "reference_sha256": BASELINE_SHA,
              "rule_static_sha256": rule_hash, "locks": history_before[0], "frozen_archive_count": history_before[1],
              "planned_model_trials": 88, "arms": [f"DeepSeek/{ARM}", f"Qwen/{ARM}"],
              "decoder": prior_design["decoder"], "prior_system_sha256": prior_design["system_sha256"],
              "system_prompt": SYSTEM_MENU, "system_sha256": wire_hash(SYSTEM_MENU.encode()),
              "bootstrap_draws": DRAWS, "bootstrap_seed": SEED, "alphabet_size": interface["alphabet_size"],
              "budget": interface["budget"], "deepseek_requested_model": prior_design["deepseek_requested_model"],
              "qwen_weight_manifest_sha256": prior_design["qwen_weight_manifest_sha256"],
              "change": "deterministic current-menu projection from audited K_0 and T"})
        stage = "startup"
        try:
            deepseek = DeepSeekText(KEY_FILE)
            qwen = QwenMenuText(gpu)
            require(qwen.ready.get("ready") is True, "Qwen worker did not initialize")
            emit({"record": "qwen_model_ready", **qwen.ready})
            models = (("DeepSeek", deepseek), ("Qwen", qwen))
            for ordinal, state in enumerate(states):
                ordering = models if ordinal % 2 == 0 else models[::-1]
                for provider, adapter in ordering:
                    stage = {"case": state.data["id"], "provider": provider}
                    result = bounded(state, lambda wire, past: policy(adapter, wire, past), with_history=True)
                    row = attach_identity(state, result, f"{provider}/{ARM}")
                    row.update(provider=provider, arm=ARM)
                    row = adjudicate(row, state_map)
                    rows.append(row)
                    emit(row)
                if (ordinal + 1) % 4 == 0:
                    print(f"Exp 3b {ordinal + 1}/{len(states)} cases", flush=True)
        except (OSError, RuntimeError, ValueError, KeyError) as exc:
            error = {"phase": stage, "message": str(exc)}
            emit({"record": "exp3b_execution_error", **error})
        finally:
            if qwen is not None:
                qwen.close()

        require(verify_history() == history_before and verify_rule() == rule_hash and load_benchmark()[0] == benchmark,
                "Frozen evidence changed")
        prior_evidence()
        summary = summarize(rows, states, dev, prior_summary, prior_rows, error)
        emit(summary)
    render(report_path, summary)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gpu", type=int, default=1)
    result = run(parser.parse_args().gpu)
    print(result["status"], result["completed_trials"], flush=True)
    return 0 if result["status"] == "COMPLETE" else 2


if __name__ == "__main__":
    raise SystemExit(main())
