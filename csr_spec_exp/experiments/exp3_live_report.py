"""Clustered analysis and artifact rendering for Exp 3."""

from collections import Counter, defaultdict
from fractions import Fraction
from hashlib import sha256
import json

from ..contracts.schemas import canonical
from ..contracts.transcript_auditor import planner_input
from .exp3_diagnostic_generalization import ERRORS
from .stage3_metrics import percentiles
from .stage4_metrics import cluster_mean


def decisions(row):
    return [event for event in row["events"] if event["kind"] == "planner_decision"]


def distribution(groups):
    return dict(Counter(str(Fraction(sum(values), len(values))) for values in groups.values()))


def parse_error_kind(row):
    if row["failure"] != "non_menu_text":
        return row["failure"]
    text = decisions(row)[-1]["receipt"].get("visible_text")
    if isinstance(text, str):
        value = text.strip()
        if value in row["K_0"]["probes"]:
            return "probe_outside_current_menu"
        if value in row["K_0"]["repairs"]:
            return "repair_outside_current_menu"
    return "not_a_literal_public_identifier"


def arm_metrics(rows, dev):
    transcripts, contexts, dialogs, groups = defaultdict(list), defaultdict(list), defaultdict(list), defaultdict(set)
    for state in dev:
        groups[planner_input(state.context, state.initial)].add(state.data["mechanism"])
    for row in rows:
        t = row["actual_T"]
        value = int(row["success"])
        wire = canonical({"K_0": row["K_0"], "T": t})
        transcripts[canonical(t)].append(value)
        contexts[wire].append(value)
        groups[wire].add(row["mechanism"])
        receipt = decisions(row)[-1]["receipt"]
        key = receipt.get("messages_sha256", sha256(wire).hexdigest())
        dialogs[key].append(value)
    unseen = sum(groups[canonical({"K_0": row["K_0"], "T": row["actual_T"]})] == {row["mechanism"]} for row in rows)
    sample = [(row["mechanism"], int(row["success"])) for row in rows]
    ci = cluster_mean(sample)
    errors = {key: sum(row["error_class"] == key for row in rows) for key in ERRORS}
    successes = sum(value for _, value in sample)
    if successes + sum(errors.values()) != len(rows):
        raise ValueError("Error classes do not partition each arm")
    return {
        "n": len(rows), "successes": successes, "rate": successes / len(rows), "cluster_ci95": ci["ci95"],
        "mechanism_clusters": ci["families"], "errors": errors,
        "failure_reasons": dict(Counter(row["failure"] for row in rows if row["failure"])),
        "parse_error_subtypes": dict(Counter(parse_error_kind(row) for row in rows
                                             if row["error_class"] == "E2b_parse_error")),
        "distinct_T": len(transcripts), "distinct_K0_T": len(contexts), "distinct_effective_inputs": len(dialogs),
        "unseen_against_other_mechanisms": {"count": unseen, "n": len(rows), "rate": unseen / len(rows)},
        "accuracy_histogram_per_T": distribution(transcripts),
        "accuracy_histogram_per_K0_T": distribution(contexts),
        "accuracy_histogram_per_effective_input": distribution(dialogs),
    }


def b2_behavior(rows, states):
    state_map = {state.data["id"]: state for state in states}
    probe_counts = Counter()
    depth_counts = Counter()
    repeat_count = 0
    no_gain = 0
    decisive = 0
    causal_non_ok = 0
    reached_budget = 0
    paths = []
    for row in rows:
        sample = state_map[row["id"]]
        possible = [s for s in states if s.context == sample.context and s.initial == sample.initial]
        used = set()
        counts = [len(possible)]
        path = []
        has_cause = False
        for step in row["active_path"]:
            probe = step["probe"]
            path.append(probe)
            probe_counts[probe] += 1
            repeat_count += int(probe in used)
            used.add(probe)
            before = len({s.data["repair"] for s in possible})
            possible = [s for s in possible if s.responses[probe] == sample.responses[probe]]
            after = len({s.data["repair"] for s in possible})
            no_gain += int(before == after)
            has_cause |= probe in sample.data["causal_probe_evidence"]
            counts.append(len(possible))
        depth_counts[len(path)] += 1
        unique = len({s.data["repair"] for s in possible}) == 1
        decisive += int(unique)
        causal_non_ok += int(has_cause)
        reached_budget += int(row["charged_symbols"] == 5)
        paths.append({"case": row["id"], "probes": path, "remaining_state_counts": counts,
                      "unique_repair": unique, "saw_causal_non_ok": has_cause,
                      "terminal_repair": row["action"], "failure": row["failure"]})
    return {"n": len(rows), "query_count_histogram": dict(sorted(depth_counts.items())),
            "probe_counts": dict(probe_counts), "repeated_probes": repeat_count,
            "probes_that_did_not_reduce_repair_set": no_gain, "unique_repair_at_termination": decisive,
            "saw_causal_non_ok": causal_non_ok, "reached_budget": reached_budget, "paths": paths}


def telemetry(rows):
    receipts = [event["receipt"] for row in rows for event in decisions(row)]
    provider = rows[0].get("provider")
    usage = {}
    for name in ("prompt_tokens", "completion_tokens", "total_tokens",
                 "prompt_cache_hit_tokens", "prompt_cache_miss_tokens"):
        values = [r["usage"][name] for r in receipts if name in r.get("usage", {})]
        usage[name] = {"total": sum(values) if values else None, "reported_calls": len(values)}
    latencies = defaultdict(list)
    for row in rows:
        observed = [event["receipt"] for event in decisions(row)]
        inference = sum(r.get("latency_ns", 0) for r in observed)
        end_to_end = row["wall_time_ns"]
        parts = {"end_to_end": end_to_end, "probe_read": row["probe_ns"], "parse": row["parse_ns"]}
        if provider:
            parts["model_roundtrip"] = inference
            if provider == "DeepSeek":
                parts["api_backoff_configured"] = sum(a["backoff_after_s"] for r in observed
                                                      for a in r.get("http_attempts", ())) * 10**9
            if provider == "Qwen":
                gpu = sum(r["generation_ns"] for r in observed)
                parts["gpu_generation"] = gpu
                parts["local_transport_and_tokenizer"] = inference - gpu
        parts["other"] = end_to_end - inference - row["probe_ns"] - row["parse_ns"]
        if any(value < 0 for value in parts.values()):
            raise ValueError("Negative latency partition")
        for name, value in parts.items():
            latencies[name].append(value / 10**6)
    attempts = [a for r in receipts for a in r.get("http_attempts", ())]
    return {
        "planner_calls": len(receipts), "model_calls": len(receipts) if provider else 0,
        "api_http_attempts": len(attempts),
        "api_http_200": sum(a["http_status"] == 200 for a in attempts),
        "api_retries": sum(bool(a["retry_reason"]) for a in attempts),
        "retry_reasons": dict(Counter(a["retry_reason"] for a in attempts if a["retry_reason"])),
        "model_versions": dict(Counter(r["model_version"] for r in receipts if r.get("model_version"))),
        "published_snapshots": dict(Counter(r["published_snapshot_id"] for r in receipts if r.get("published_snapshot_id"))),
        "system_fingerprints": dict(Counter(r["system_fingerprint"] for r in receipts if r.get("system_fingerprint"))),
        "token_usage": usage,
        "latency_ms_p50_p95": {name: percentiles(values) for name, values in latencies.items()},
    }


def paired_differences(by_system):
    candidates = []
    for provider in ("DeepSeek", "Qwen"):
        bounded = f"{provider}/LLM_Bounded"
        candidates.extend((bounded, f"{provider}/{arm}") for arm in ("LLM_RawLog", "LLM_NoDiag"))
    candidates.extend((f"DeepSeek/{arm}", f"Qwen/{arm}") for arm in ("LLM_Bounded", "LLM_RawLog", "LLM_NoDiag"))
    paired = {}
    for lhs, rhs in candidates:
        right = {row["id"]: row for row in by_system.get(rhs, ())}
        shared = [(row, right[row["id"]]) for row in by_system.get(lhs, ()) if row["id"] in right]
        if shared:
            paired[f"{lhs} minus {rhs}"] = {
                subset: cluster_mean([(a["mechanism"], int(a["success"]) - int(b["success"])) for a, b in shared
                                      if subset == "All" or a["subset"] == subset])
                for subset in ("A", "B1", "B2", "All")
            }
    return paired


def summarize_live(rows, states, dev, metadata, offline, statuses, live_rounds, error):
    by_system = defaultdict(list)
    for row in rows:
        by_system[row["system"]].append(row)
    stats = {}
    behavior = {}
    for name, seen in by_system.items():
        stats[name] = {}
        for subset in ("A", "B1", "B2", "All"):
            group = [row for row in seen if subset == "All" or row["subset"] == subset]
            if group:
                stats[name][subset] = arm_metrics(group, dev)
                stats[name][subset]["telemetry"] = telemetry(group)
        b2 = [r for r in seen if r["subset"] == "B2" and r["mode"] == "bounded"]
        if b2:
            behavior[name] = b2_behavior(b2, states)
    planned = 6 * len(states)
    phase32_started = bool(live_rounds) or (error and isinstance(error["phase"], dict))
    status = ("BLOCKED_OFFLINE_GATE" if not offline["passed"] else
              "BLOCKED_DEEPSEEK_PREFLIGHT" if statuses != [200] * 10 else
              "COMPLETE" if live_rounds == planned and not error else "INCOMPLETE")
    return {
        "record": "exp3_summary", "status": status,
        "benchmark_sha256": metadata["benchmark_sha256"], "rule_static_sha256": metadata["rule_static_sha256"],
        "system_sha256": metadata["system_sha256"], "stage3_2_started": bool(phase32_started),
        "deepseek_preflight_statuses": statuses,
        "live_model_trials": live_rounds, "planned_model_trials": planned, "error": error,
        "metrics": stats, "b2_probe_behavior": behavior, "paired_differences_cluster_ci95": paired_differences(by_system),
    }


def show_latency(stats, field):
    part = stats["latency_ms_p50_p95"].get(field)
    return f"{part['p50']:.2f} / {part['p95']:.2f}" if part is not None else "—"


def render(path, metadata, offline, summary, states, raw_name):
    counts = offline["class_sizes"]
    clusters = offline["mechanism_clusters_by_subset"]
    models = summary["metrics"]
    lines = [
        "# Exp 3 冻结词表下的故障机制诊断泛化 · 终审", "",
        f"**{summary['status']}**。Phase 3.2 完成 {summary['live_model_trials']}/{summary['planned_model_trials']} 个模型试验。"
        f"DeepSeek 预检 HTTP 200 为 {summary['deepseek_preflight_statuses'].count(200)}/10。"
        "轮次结束后暂停，等待人工终审。", "",
        f"- 基准 SHA-256 为 `{metadata['benchmark_sha256']}`。Rule_Static SHA-256 为 `{metadata['rule_static_sha256']}`。",
        f"- 冻结接口保留 {metadata['alphabet_size']} 个符号、{metadata['probes']} 个探针、"
        f"{metadata['repairs']} 个动作及 B={metadata['budget']}。Stage 1–4 与 Exp 2 的基线已复核。",
        "- B212 增加了已编译策略缓存制品的 STALE。Rule_Static 依据公开探针含义和已执行的探针名"
        "选择通用修复。夹具和真值修复表没有进入该规则。",
        "- Bounded 的每个环境观测仍是原规范 (K₀,T)。TranscriptAuditor 逐次核对当前字节；"
        "对话中只重放模型自己的探针名与已审计前缀。初始探针名没有借此传递。"
        "Rule_Static 观察同样的已选动作历史。",
        "- 两个模型使用同一提示、文本协议和 16 Token 输出上限。DeepSeek 关闭思考并使用 temperature=0；"
        "Qwen 使用 do_sample=False 贪婪生成。解码没有首 Token 掩码，HTTP 200 和本地正常输出均单次解析。"
        "只有可证明入模前的传输失败可退避重试。",
        "- Raw-Log 接收原合成诊断文本；No-Diag 只接收 K₀。各题轮换六个模型臂的顺序，"
        "Opt_DP 与 Rule_Static 两臂在模型启动前完成。", "",
    ]
    if summary["error"]:
        lines.extend([f"执行阻塞发生于 `{summary['error']['phase']}`，原因是 {summary['error']['message']}。", ""])
    lines.extend([
        "## Phase 3.1 门控", "",
        f"题数 A/B1/B2 为 {counts['A']}/{counts['B1']}/{counts['B2']}，机制簇为 {clusters['A']}/{clusters['B1']}/{clusters['B2']}。"
        f"有 {offline['actual_distinct_T']} 种不同实际终止 T。跨机制 T 重叠为 {offline['phase_blind_shared_T_count']}，"
        f"完整 (K₀,T) 重叠为 {offline['leave_one_mechanism_canonical_hits']}。",
        "Opt_DP 的精确上限为 A 50%、B1 100%、B2 100%。完整碰撞证书、因果路径和逐探针因果说明随原始记录提交。", "",
        "## 成功率、转录与互斥错误", "",
        "95% CI 使用 5,000 次按机制簇重采样。E1 为选中真碰撞对另一合法修复造成的失败。"
        "E2a 为已选错修复，包括碰撞对两端都不成立的修复。E2b 为未取得可解析动作。"
        "E3 为 B2 在修复候选仍未区分时结束探测造成的失败。参照臂的选择错误归入 E2a。", "",
        "| 系统 | 子集 | 成功率 | 95% CI | T / (K₀,T) / 实际输入 | E1 | E2a | E2b | E3 |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ])
    for system, subsets in models.items():
        for subset, m in subsets.items():
            low, high = m["cluster_ci95"]
            errors = " | ".join(str(m["errors"][key]) for key in ERRORS)
            lines.append(f"| {system} | {subset} | {m['successes']}/{m['n']}（{m['rate']:.1%}） | [{low:.1%}, {high:.1%}] | "
                         f"{m['distinct_T']} / {m['distinct_K0_T']} / {m['distinct_effective_inputs']} | {errors} |")
    lines.extend(["", "Raw-Log 与 No-Diag 的窄信道 T 为空。实际输入计数包含 Raw-Log 的文本，以及 Bounded 已执行的动作历史。"
                  "逐子集的未见率和逐转录准确率直方图记录在 JSONL 汇总中。"])
    for provider in ("DeepSeek", "Qwen"):
        bounded = models.get(f"{provider}/LLM_Bounded")
        if bounded:
            stat = bounded["All"]
            out_of_menu = stat["parse_error_subtypes"].get("probe_outside_current_menu", 0)
            lines.append(f"{provider} Bounded 的 {stat['errors']['E2b_parse_error']} 次 E2b 中，"
                         f"{out_of_menu} 次为继续请求当前菜单已禁用的公开探针。")
    lines.extend(["",
                  "## 配对效用差", "",
                  "| 对照（左减右） | 整体差值 | 95% 配对 CI |", "|---|---:|---:|"])
    for name, subsets in summary["paired_differences_cluster_ci95"].items():
        result = subsets["All"]
        low, high = result["ci95"]
        lines.append(f"| {name} | {100 * result['mean']:+.1f} pp | [{100 * low:+.1f}, {100 * high:+.1f}] pp |")
    lines.extend(["", "## B2 探针行为", "",
                  "| 系统 | 每题查询数分布 | 探针频次 | 重复 | 无区分增益 | 结束时唯一修复 |",
                  "|---|---|---|---:|---:|---:|"])
    for name, m in summary["b2_probe_behavior"].items():
        depths = ", ".join(f"{depth} 个 × {n} 题" for depth, n in sorted(m["query_count_histogram"].items()))
        probes = ", ".join(f"{key} × {n}" for key, n in sorted(m["probe_counts"].items())) or "—"
        lines.append(f"| {name} | {depths} | {probes} | {m['repeated_probes']} | "
                     f"{m['probes_that_did_not_reduce_repair_set']} | {m['unique_repair_at_termination']}/{m['n']} |")
    lines.extend(["", "## Token 与拆分延迟", "",
                  "延迟为每题累计 p50 / p95（毫秒）。API 往返含传输与服务端时间，Qwen 提供另行测得的 GPU 生成时间。"
                  "探针读取是本地夹具重放。表中 Token 不包含预检；逐子集拆分和重试证据见 JSONL。", "",
                  "| 系统 | 模型调用 | 输入 / 输出 Token | 模型往返 | GPU 生成 | 探针读取 | 解析 | 端到端 |",
                  "|---|---:|---:|---:|---:|---:|---:|---:|"])
    for name, subsets in models.items():
        stats = subsets["All"]["telemetry"]
        tokens = stats["token_usage"]
        timings = " | ".join(show_latency(stats, key) for key in
                             ("model_roundtrip", "gpu_generation", "probe_read", "parse", "end_to_end"))
        lines.append(f"| {name} | {stats['model_calls']} | {tokens['prompt_tokens']['total'] or '—'} / "
                     f"{tokens['completion_tokens']['total'] or '—'} | {timings} |")
    deepseek = [subsets["All"]["telemetry"] for name, subsets in models.items() if name.startswith("DeepSeek/")]
    qwen = [subsets["All"]["telemetry"] for name, subsets in models.items() if name.startswith("Qwen/")]
    if deepseek:
        attempted = sum(item["api_http_attempts"] for item in deepseek)
        returned = sum(item["api_http_200"] for item in deepseek)
        retries = sum(item["api_retries"] for item in deepseek)
        versions = ", ".join(sorted({key for item in deepseek for key in item["model_versions"]}))
        lines.extend(["", f"DeepSeek 正式试验 API 请求 {attempted} 次，其中 HTTP 200 为 {returned} 次，实际重试 {retries} 次。"
                      f"回执模型 ID 为 {versions}，逐次指纹和发布快照映射详见 JSONL。"])
    if qwen:
        generations = sum(item["model_calls"] for item in qwen)
        lines.extend(["", f"Qwen 在正式试验中执行 {generations} 次独立生成。"
                      "权重清单摘要与运行时版本见 JSONL。"])
    lines.extend(["", f"[逐次原始记录及复现元数据]({raw_name}) · "
                  "[冻结基准](../jianghua/exp3_diagnostic_generalization/exp3_benchmark.json) · "
                  "[前一版离线报告](../jianghua/exp3_diagnostic_generalization/v2_offline/exp3_diagnostic_generalization_report.md)", ""])
    with path.open("x", encoding="utf-8") as out:
        out.write("\n".join(lines))
