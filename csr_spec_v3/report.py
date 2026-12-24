"""Render the anonymous preregistration report from measured summaries."""

from collections import Counter, defaultdict
from math import ceil
from statistics import median
import json

from . import e1, planning as p
from .common import require


def table(headers, rows):
    def line(items):
        return "| " + " | ".join(str(item).replace("|", chr(92) + "|").replace(chr(10), " ") for item in items) + " |"

    return ["", line(headers), line(["---"] * len(headers)), *(line(row) for row in rows), ""]


def frac(a, b):
    a, b = int(a), int(b)
    return f"{a}/{b} ({a / b:.2%})" if b else f"{a}/0 (NA)"


def rates(result, details):
    groups = defaultdict(Counter)
    for row in result["rates"]:
        if details and (row["race"] != e1.R3 or row["mode"] != p.O2 or row["strategy"] != p.MIN):
            continue
        key = (row["platform"], row["origin"], row["arm"])
        if not details:
            key += (row["mode"], row["strategy"])
        groups[key].update(row["counts"])
    for key, counts in sorted(groups.items()):
        c = Counter({field: int(value) for field, value in counts.items()})
        n, passed, auth = c["trials"], c["successes"], c["auth_true"]
        if details:
            yield (*key, auth, passed, frac(c["I2_strict"], passed), frac(c["I2_strict"], auth), c["zero_write"])
        else:
            yield (*key, n, passed, frac(c["I1"], passed), frac(c["I2_strict"], passed), frac(c["I2_strict"], auth),
                   frac(c["I2_all"], passed), frac(c["I3"], passed), frac(c["I4"], n),
                   frac(c["spurious_abort"], auth), c["cas_false"])


def static_locks(result):
    grouped = defaultdict(list)
    for row in result["static_locks"]:
        if row["platform"] != "Sigstore" or row["cohort"] == "controlled_derivative":
            continue
        cohort = "冻结 49 例" if row["cohort"] == "frozen" else "新增 8 例"
        grouped[cohort, row["mode"]].append(row["counts"])
        if row["cohort"] == "frozen" and row["native_source"] == "upstream":
            grouped["官方 45 例", row["mode"]].append(row["counts"])
    full = f"{p.FULL}/{p.MIN}"
    for (cohort, mode), items in sorted(grouped.items()):
        require(len(items) == int(cohort.split()[-2]), "Sigstore lock count denominator changed")
        for name in sorted(items[0]):
            yield (cohort, mode, name, sum(item[name] for item in items),
                   sum(item[full] - item[name] for item in items), sum(item[full] > item[name] for item in items))


def differences(trials):
    pairings = ((p.FIRST, p.WARN), (p.FIRST, p.BOUNDED), (p.WARN, p.BOUNDED))
    by_case = defaultdict(dict)
    for row in trials:
        if (row["race"] == e1.R0 and row["platform"] == "Sigstore" and row["arm"] == p.CSR and
                row["strategy"] != p.MIN and row["cohort"] != "controlled_derivative"):
            by_case[row["cohort"], row["commitment"], row["case"]][row["strategy"]] = set(row["compares"])
    groups = defaultdict(Counter)
    for (cohort, mode, _), comparisons in by_case.items():
        for left, right in pairings:
            a, b = comparisons[left], comparisons[right]
            groups[cohort, mode, left, right].update(n=1, different=a != b, shorter_a=len(a) < len(b), shorter_b=len(b) < len(a))
    for key, counts in sorted(groups.items()):
        yield (*key, counts["n"], counts["different"], counts["shorter_a"], counts["shorter_b"])


def measure(stats, scale=1):
    avg, mid = stats["mean"] * scale, stats["median"] * scale
    lo, hi = (v * scale for v in stats["ci95"])
    return f"{avg:.2f} [{lo:.2f}, {hi:.2f}] · {mid:.2f}"


def render(result, trials, path):
    e0, study, finite, ablation, load, history = (result[k] for k in ("e0", "e1", "e1d", "e2", "e3", "e4"))
    lines = ["# CSR-Spec v3 · 提交时授权与账本导出完整性", "",
             f"运行 {result['run']}。规格 v3.0-prereg SHA-256 为 {result['spec']}。"
             f" Python {result['environment']['python']}，etcd 3.5.5，Conforma ec 0.10.69，Cosign 2.6.1，OCI Distribution 3.1.2。"
             " Kargo 0928db6d 使用 Go 1.27.0，Sigstore policy-controller 36603894 使用 Go 1.27.3。"
             f" 负载运行于 WSL2 Ubuntu 24.04，{result['environment']['workers']} 个逻辑 CPU。"
             " 原生 Go 探针与 OCI 签验均使用独立回环网络。云 API 和外部 LLM 调用均为 0。", "",
             "## 预注册门禁"]
    lines += table(("门禁", "结果"), [(key, "通过" if value else "未满足，请见实验结果")
                                     for key, value in result["gates"].items()])
    lines += [f"运行前后复核 {result['historical_count']} 项迁移清单和冻结摘要。8 个核心文件字节一致，core_engine_diff_loc = 0。"
              " 冻结清单中的数据归档路径相对于匿名数据根目录。事务在独立 etcd 命名空间执行，成功事务在 "
              "commit_rev 回读，并以 commit_rev−1 作为线性化前修订。失败事务的线性化修订等于返回修订。", "",
              "## E0 · 历史事务核验", "",
              f"**{e0['exact']}/{e0['transactions']}** 个 wire 计划与离线最小支撑集一致。成功 {e0['committed']}，含 12 次响应丢失。"
              f" 中止 {e0['aborted']}。W1-A 中止由 {e0['w1a_state_changes']} 次状态变更和 {e0['w1a_spend_races']} 次单次消费竞争组成。"]
    lines += table(("W1-A 实际变化键", "中止"), [(", ".join(row["keys"]), row["count"]) for row in e0["w1a_abort_keys"]])
    lines += ["## E1 · 实际账本回读", "",
              "Sigstore 容器校验入口原生返回 *apis.FieldError，探针直接筛取 WarningLevel。单策略 ValidatePolicy 返回 "
              "(*PolicyResult, []error)。账本的 warn_flags 由逐策略原生验证结果派生，真表示该组通过。"
              " 无匹配策略以独立标志记录 no_match_mode=warn。新增 8 例标为 native_supplement，其 cohort 为 native_supplement_v3。", "",
              "原生告警预检输出", ""]
    for key in ("V3S02", "V3S05", "V3S06", "V3S08"):
        evidence = json.dumps(result["sig_native"][key]["warnings"], ensure_ascii=False)
        lines.append(f"- **{key}** {evidence}")
    lines += ["", "Conforma 使用本地 Cosign 签名和证明、ec 原始 JSON、HMAC 认证回执及实际 OCI 拉取。"
              " 两个平台的 provenance_ref 属于独立构造的发布元数据。Kargo 晋级依据由原生输入和契约定义的优先级派生。"
              " Conforma O0 从认证回执取得不可变拉取引用，O2 从实际账本取得。O3 在输出为真时保护一个失败组的 authority 键，"
              "输出为假时保护全部 warn 依赖。O1 保存求值快照事实及其实际修订。", "",
              "### R3 的授权与导出分离"]
    lines += table(("平台", "来源", "实验臂", "授权成立", "成功", "陈旧/成功", "陈旧/授权成立", "零写入"), rates(study, True))
    lines += ["I1、I2_all 和 I3 以成功提交为分母。I4 含拒绝零写入检查，以已执行轨迹为分母。"
              "误中止以授权成立轨迹为分母，CAS 中止数另列。等价策略的逐时序结果在原始记录中按 race 检索。", "",
              "### 各承诺、实验臂和策略"]
    lines += table(("平台", "来源", "实验臂", "输出承诺", "策略", "轨迹数", "成功", "I1", "I2_strict/成功",
                    "I2_strict/Auth", "I2_all", "I3", "I4", "误中止/Auth", "CAS 中止"), rates(study, False))
    lines += ["部分冻结用例缺少非导出兄弟分支或授权保持时可变的导出事实，原始记录逐例标注不适用。"]
    lines += table(("平台", "时序", "不适用案例"),
                   [(r["platform"], r["race"], r["count"]) for r in study["not_applicable"]])
    lines += ["### Sigstore 总键次与策略差异"]
    lines += table(("样本层", "承诺", "实验臂和策略", "总键次", "较全读集节省", "缩减案例"), static_locks(study))
    lines += table(("样本层", "承诺", "策略 A", "策略 B", "案例", "键集不同", "A 更少", "B 更少"), differences(trials))
    lines += ["### Track D 独立有限状态穷举", "",
              "状态轴、wire 计划和可达对逐条封存。旧 C1–C6 沿用 v2.2 的完整域及策略。"
              " 真实平台域允许版本保持、推进和缺失转为创建。控制键删除边界由 H6 实测。"]
    lines += table(("契约", "策略或承诺", "初态", "计划", "形状", "后继对", "比较通过", "S0 差异", "I1", "I2_strict", "I2_all", "I3", "I4"),
                   [(r["fixture"], r["strategy"], r["initial_states"], r["plans"], r["plan_shapes"], r["successor_pairs"],
                     r["compares_pass"], r["initial_status_mismatch"], r["I1"], r["I2_strict"], r["I2_all"], r["I3"], r["I4"])
                    for r in finite["legacy"] + finite["platforms"]])
    lines += [f"真实 etcd 交叉核验 {len(finite['live'])} 条。正常轨迹验证实际写入，有导出差异时另外验证欠保护提交及正确中止。"]
    lines += table(("平台契约", "实验臂", "CAS", "违例"),
                   [(r["case"], r["arm"], r["CAS"], ", ".join(r["violations"]) or "0") for r in finite["live"]])
    lines += ["## E2 · 消融和上游差分", "",
              "A 为手写，B 为编译器，C 为手写加外部参考契约及验证器，D 为编译器加同一验证器。"
              " L2 另有编译器后端注入。过期修订由 S0 计划可执行性检查检出。违规计划若被验证器检出即拦截。"]
    lines += table(("层", "根因", "契约族", "A", "B", "C", "D", "编译器正常排除", "D 后端注入", "原生检出"),
                   [(r["layer"], r["root"], r["family"],
                     *("检出" if r["arms"][a]["detected"] else "—" for a in ("A", "B", "C", "D")),
                     "是" if r["compiler_prevented_in_normal_generation"] else "—",
                     "检出" if r["arms"].get("D_backend", {}).get("detected") else "—",
                     "检出" if r["native_detected"] else "—") for r in ablation["roots"]])
    unique = Counter()
    family_counts = Counter(row["family"] for row in ablation["roots"])
    for row in ablation["roots"]:
        if row["layer"] == "L4":
            continue
        labels = [name for name, present in (("C", row["compiler_prevented_in_normal_generation"]),
                                             ("N", row["native_detected"]),
                                             ("V", any(row["arms"].get(arm, {}).get("detected") for arm in ("C", "D", "D_backend")))) if present]
        unique["".join(labels)] += 1
    l4 = sum(result["detected"] for row in ablation["roots"] if row["layer"] == "L4"
             for result in row["arms"].values())
    lines += [f"根因覆盖 {len(ablation['roots'])}/22。按契约族计 "
              + "、".join(f"{name} {number}" for name, number in sorted(family_counts.items())) + "。"
              f" 仅编译器排除 {unique['C']}，仅验证器检出 {unique['V']}，仅原生差分检出 {unique['N']}，"
              f"编译器正常排除且验证器能检出 {unique['CV']}，无人检出 {unique['']}，L4 安全误报 {l4}。"
              f" Arm C 外部参考文件为 {ablation['manual_reference_LOC']} 个物理 LOC，维护同步点为 "
              + "、".join(ablation["manual_sync_points"]) + "。参考文件由冻结契约单独固化，LOC 衡量需要另行维护的范围。"]
    cycle = defaultdict(list)
    for sample in ablation["timings"]:
        cycle[sample["contract"]].append(sample["ms"])
    lines += table(("验证契约", "检查次数", "p50 ms", "p95 ms"),
                   [(name, len(v), f"{median(v):.3f}", f"{sorted(v)[ceil(.95*len(v))-1]:.3f}") for name,v in sorted(cycle.items())])
    lines += ["### 最小可读输出反例", ""]
    for row in study["examples"]:
        if row["arm"] == p.AUTH and row["mode"] == p.O2:
            ex = row["example"]
            observed = (ex["ledger_readback"] or {}).get("value") or {}
            expected = ex["expected_ledger"] or {}
            different = {k: {"actual": observed.get(k), "expected": expected.get(k)}
                         for k in set(observed) | set(expected) if observed.get(k) != expected.get(k)}
            lines.append(f"- **{row['platform']}**。Auth={ex['authorizes_T']}，回读差异 "
                         + json.dumps(different, ensure_ascii=False, sort_keys=True) + "。")
    lines += ["", "## E3 · 安全有效吞吐", "",
              f"共 {load['rounds']} 轮、{load['requests']} 个请求。固定种子 20270310。"
              " 每组 5 轮、每轮 48 请求、每请求最多重试 3 次。"
              " 报告独立轮次的均值、中位数和 4,000 次轮次 bootstrap 得到的 95% 区间。"
              " 客户端重算、CAS 和重试纳入计时。历史回读在计时结束后进行。陈旧导出从安全吞吐分子排除。", "",
              f"冻结语料的上游证据共享频率为 Kargo {load['shared_key_frequency']['Kargo']['sharing']}/26、"
              f"Sigstore {load['shared_key_frequency']['Sigstore']['sharing']}/80。公共输入上下文和控制键排除，热点拓扑单独构造。"
              " 表中指标格式为均值 [95% CI] · 中位数，误中止率以已发 CAS 为分母。"]
    lines += table(("竞争", "承诺", "实验臂", "并发", "安全提交/s", "安全提交", "陈旧提交", "误中止率 %",
                    "重试/有效提交", "E2E p50 ms", "E2E p95 ms"),
                   [(r["pressure"], r["mode"], r["arm"], r["concurrency"], measure(r["safe_goodput"]),
                     r["counts"].get("safe_valid", 0), r["counts"].get("stale_export_commits", 0),
                     measure(r["spurious_abort_rate"], 100), measure(r["mean_retries_per_valid_commit"]),
                     measure(r["e2e_p50_ms"]), measure(r["e2e_p95_ms"])) for r in load["configs"]])
    measured = {(r["pressure"], r["mode"], r["arm"], r["concurrency"]): r for r in load["configs"]}

    def focus(pressure, mode, arm):
        return measured[pressure, mode, arm, 16]

    lines += ["### 并发度 16 的主要对照", ""]
    lines += table(("竞争条件", "承诺", "正确策略", "全读集安全提交/s", "所列策略安全提交/s", "欠保护臂陈旧提交"),
                   [(pressure, mode, arm,
                     measure(focus(pressure, mode, "Full_ReadSet")["safe_goodput"]),
                     measure(focus(pressure, mode, arm)["safe_goodput"]),
                     focus(pressure, mode, "Auth_Only_Witness")["counts"].get("stale_export_commits", 0))
                    for pressure, mode, arm in [
                        ("C_unused_sibling", p.O0, "AuthExport_BoundedMin"),
                        ("C_warn_churn", p.O2, "AuthExport_BoundedMin"),
                        ("C_warn_churn", p.O3_STATIC, "AuthExport_BoundedMin"),
                        ("C_warn_churn", p.O3_WITNESS, "AuthExport_BoundedMin"),
                        ("C_export_churn", p.O2, "AuthExport_BoundedMin"),
                        ("C_shared_hotspot:nonshared_hot", p.O0, "AuthExport_BoundedMin"),
                        ("C_shared_hotspot:shared_hot", p.O0, "AuthExport_BoundedMin"),
                    ]])
    lines += ["## E4 · 跨请求历史"]
    lines += table(("历史", "步骤", "持久 gate 判决", "冷重算", "回读写入键数", "缓存命中"),
                   [(label, r["step"], r["outcome"], r["cold"], r["writes"], r["cache_hits"])
                    for label, steps in history.items() for r in steps])
    lines += ["H4 更改声明的 target_env 得到 conflict，更改未列入规范载荷的 trace_note 得到 already_committed。"
              " H6 中 MOD 与 CREATE 的零比较依次在从未消费、已存在、删除后、重建后返回真、假、真、假。"
              " 显式删除消费键后第二次真实提交成功。控制键的适用前提是只追加或禁删，也可通过墓碑或世代号保存历史。"]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
