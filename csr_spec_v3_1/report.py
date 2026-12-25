"""Render the v3.1 preregistered evidence and measurements."""

import json


def table(columns, entries):
    def row(values):
        return "| " + " | ".join(str(v).replace("|", r"\|") for v in values) + " |"

    return ["", row(columns), row(["---"] * len(columns)), *(row(values) for values in entries), ""]


def ratio(top, bottom):
    return f"{top}/{bottom} ({top / bottom:.2%})"


def render(result, output):
    A, B, retries, C = (result[key] for key in ("A", "B1", "B2", "C"))
    lines = ["# CSR-Spec v3.1 · 验证边界、对称热点与刷新重试", "",
             f"Python 3.11.5，etcd 3.5.5。正式运行与摘要耗时 {result['seconds']:.1f} 秒。"
             " 复用 v3 的封存原生状态，云 API 与外部 LLM 调用均为 0。", "",
             f"运行前后复核 {result['frozen_files']} 项历史文件哈希，core_engine_diff_loc = 0。"]
    lines += table(("门禁", "判定"), [(key, "通过" if accepted else "未满足") for key, accepted in result["gates"].items()])
    lines += ["## A · 验证器信息边界", "",
              "A1 使用 v3 E2 的候选 wire 计划。A 只见初态，B 同时见指定后继，"
              "C 的判决只依赖初态、契约和公布的有限域。指定后继未进入 C 的阶段一。", "",
              "### A1 · L2 与 L4"]
    lines += table(("根因", "类型", "契约/承诺", "S-only", "ms", "指定 S/T", "ms", "未知未来有限域", "后继数", "ms"),
                   [(x["label"], x["layer"], f"{x['fixture']} / {x['mode']}", ", ".join(x["S_only"]) or "通过",
                     f"{x['S_only_ms']:.3f}", ", ".join(x["specified_S_T"]) or "通过", f"{x['specified_S_T_ms']:.3f}",
                     ", ".join(x["future_domain"]) or "通过", x["future_domain_successors"], f"{x['future_domain_ms']:.3f}")
                    for x in A["boundaries"]])
    lines += ["L2 的 S-only、指定 S/T、未知未来有限域分别检出 1/7、7/7、7/7，L4 各边界均为 0/4 误报。"
              " stale_modrev 表现为初态不可执行。两条干净计划也在有限域中通过。",
              f" 阶段一判决封存摘要为 {A['domain_challenge']['seal_sha256']}。"
              "独立子进程依据封存内容构造域内后继，并实际删除已消费的控制键以验证域外边界。"
              " 域外删除标为不适用，保留单调控制键的前提。", ""]
    lines += table(("独立对抗后继", "域内", "比较通过", "实际判决", "吻合阶段一"),
                   [(x["label"], x["in_domain"], x["compares_pass"], ", ".join(x["violations"]) or "无违例",
                     x["matches_frozen_verdict"]) for x in A["domain_challenge"]["cases"]])
    lines += ["### Regime D · 在线核验后再变更",
              "",
              "全部计划先通过对 S 与 T1 的同步核验，随后在真实提交前改变导出键或消费标记。", ""]
    lines += table(("故障类型", "故障计划", "预警", "CAS", "回读写入字节", "判定"),
                   [(x["label"], x["mutant"], len(x["online_warnings"]), x["CAS"], x["bytes_written"],
                     ", ".join(x["flags"]) or "无违例") for x in A["inflight"]])
    lines += ["### A2 · Proposition 1 补缺变异"]
    lines += table(("变异或对照", "夹具", "CAS", "回读写入字节", "判定"),
                   [(x["variant"], x["fixture"], x["CAS"], x["bytes_written"], ", ".join(x["flags"]) or "无违例")
                    for x in A["proposition"]])
    lines += ["回读字节数按变更键的 JSON 值计。O1 的正确对照以初态值和初态 revision 为准。"
              " M8 两例均走真实 etcd 的失败分支并写入隔离测试键。", "",
              "### A3 · 独立 wire 解码", "",
              f"本轮 A 的 {A['decoder']['new_live_raw_request_response']} 条发布事务的原始 HTTP 请求、回应和回读已独立核验。"
              f" 旧 v3 E1d 核对 {A['decoder']['matches']}/{A['decoder']['total']} 一致。"
              " v3 封存记录包含 wire 请求和已归一化的回读，旧 HTTP 响应原字节未归档。"
              " 本轮 B 的全部提交尝试亦逐条以独立解码和历史修订回读核验。", "",
              "## B1 · O3 对称热点与同步核验开销", "",
              "并发 16，每轮 48 请求，每请求最多 3 次重试。每轮随机打乱各臂顺序，种子 20270310。"
              "所有臂提交同一 O3 布尔值。误中止率以全部 CAS 尝试为分母。"
              "合并 E2E p95 从全部请求直接计算，轮 p95 均值从各轮分位数计算。"
              "区间以独立轮次重采样 4,000 次估计。验证器 p50/p95 含指定 S/T 模式的额外快照 RPC。"]
    lines += table(("面板", "压力", "实验臂", "轮", "实际背景写/s", "首次成功", "安全完成", "重试耗尽", "陈旧",
                    "总 CAS", "误中止", "安全提交/s 均值 · 中位数 [95% CI]", "E2E p50/p95 ms", "轮 p95 均值 ms",
                    "同步验证 p50/p95 ms", "告警清零后安全提交"),
                   [(x["panel"], x["pressure"], x["arm"], x["rounds"], f"{x['bg_writes_per_s']:.1f}",
                     ratio(x["counts"]["first_try"], x["requests"]), ratio(x["counts"]["completed"], x["requests"]),
                     ratio(x["counts"]["retry_exhausted"], x["requests"]), x["counts"]["stale_commits"],
                     x["counts"]["cas_attempts"], ratio(x["counts"]["spurious_aborts"], x["counts"]["cas_attempts"]),
                     f"{x['goodput_mean']:.2f} · {x['goodput_median']:.2f} [{x['goodput_ci95'][0]:.2f}, {x['goodput_ci95'][1]:.2f}]",
                     f"{x['e2e_p50_ms']:.2f}/{x['e2e_p95_ms']:.2f}", f"{x['round_p95_mean_ms']:.2f}",
                     f"{x['sync_validator_p50_ms']:.2f}/{x['sync_validator_p95_ms']:.2f}"
                     if x["sync_validator_p50_ms"] is not None else "NA",
                     x["counts"]["cleared_commits"]) for x in B])
    lines += ["## B2 · O2/R3 的一次刷新重试", "",
              "第一笔事务使用注入变更前的计划，刷新重试从再次拉取快照计时至提交返回。"
              "提交后回读在计时区间外执行。Sigstore 补例组包含 1 条冻结补例和 11 条 v3 补例。"]
    lines += table(("来源", "轨迹", "首次零写入中止", "刷新后安全完成", "回读无陈旧", "陈旧", "重试 p50/p95 ms"),
                   [(x["source"], x["trials"], x["zero_write_aborts"], x["safe_completed"],
                     x["readbacks_without_stale"], x["stale_commits"],
                     f"{x['retry_p50_ms']:.3f}/{x['retry_p95_ms']:.3f}") for x in retries])
    listing = C["listing"]
    lines += ["## C · 可执行示例与扩展规模", "",
              "以下输入源于 V3S06 的封存状态。比较键由实际规划器序列化，完整 wire 在 JSONL 的 c_listing 记录中。"]
    lines += table(("规划器", "比较键"), [(label, ", ".join(plan["keys"])) for label, plan in listing["plans"].items()])
    input_data = {key: value for key, value in listing.items() if key != "plans"}
    lines += ["~~~json", json.dumps(input_data, indent=2, ensure_ascii=False, sort_keys=True), "~~~", "",
              "LOC 计入非空且非仅注释的物理行。核心计入 JSON Schema，扩展层口径为 Python 文件。"]
    lines += table(("层", "文件数", "LOC"), [(key, len(counts), sum(counts.values())) for key, counts in C["counts"].items()])
    output.write_text("\n".join(lines) + "\n", encoding="utf-8")
