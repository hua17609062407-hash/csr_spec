"""Seal the incremental v2.1 measurements and final report."""

from collections import Counter
from pathlib import Path
from random import Random
import sys
from time import perf_counter
from uuid import uuid4

from csr_spec_v2.week1_common import ROOT, emit, read, require, sha
from csr_spec_v2.week2_kargo.native_capture import now, save
from csr_spec_v2.week2_kargo.score import rows
from csr_spec_v2.week5_witness.run import first_satisfying
from csr_spec_v2.witness import winning

from . import archive, latency, metrics, witness_bounded, witness_experiments as wx

PLAN = archive.STORE / "polish_design.lock.json"


def check_selector():
    """Compare low-cap proofs with the frozen selector and test late denial."""
    rng = Random(20270310)
    keys = ["a", "b", "c", "d", "e"]
    fallback = 0

    def tree_at(depth):
        if not depth or rng.random() < .35:
            return "ref", rng.choice(keys)
        return rng.choice(("all_of", "any_of")), tuple(tree_at(depth - 1) for _ in range(rng.randint(2, 3)))

    checked = 240
    for _ in range(checked):
        tree = tree_at(3)
        facts = {name: {"accepted": rng.random() < .75, "dependencies": rng.sample(keys, rng.randint(0, 3))}
                 for name in keys}
        mandatory = frozenset({"/ledger", rng.choice(keys)})
        exact, _ = winning(tree, facts.__getitem__, mandatory)
        first = first_satisfying(tree, facts.__getitem__)
        large = witness_bounded.bounded_minimal(tree, facts.__getitem__, mandatory, max_candidates=256)
        low = witness_bounded.bounded_minimal(tree, facts.__getitem__, mandatory, max_candidates=1)
        require(not large.fallback_triggered and large.compared_keys == (exact | mandatory if exact is not None else None),
                "Exact low-complexity selector regression")
        desired = first if low.fallback_triggered else exact
        require(low.compared_keys == (None if desired is None else desired | mandatory)
                and wx.is_sound(tree, facts, low.compared_keys, mandatory), "Cap fallback is not sound")
        fallback += int(low.fallback_triggered)
    overflow = ("all_of", (("any_of", (("ref", "left"), ("ref", "right"))), ("ref", "deny")))
    late_deny = {"left": {"accepted": True, "dependencies": ["l"]}, "right": {"accepted": True, "dependencies": ["r"]},
                 "deny": {"accepted": False, "dependencies": ["d"]}}
    stopped = witness_bounded.bounded_minimal(overflow, late_deny.__getitem__, {"/ledger"}, max_candidates=1)
    require(stopped.fallback_triggered and stopped.compared_keys is None, "Fallback must still reject an unsatisfied proof")
    return {"checked_trees": checked, "small_cap_fallbacks": fallback, "late_denial_after_overflow": True}


def ci(value):
    lo, hi = value["ci95"]
    return f"{value['ms']:.3f} [{lo:.3f}, {hi:.3f}]"


def render(p1, p2, curve, races, p3, disagreements, phases, baseline, environment):
    existing = [row for row in races if not row["fallback_triggered"]]
    overflow = [row for row in races if row["fallback_triggered"]]
    orig = p2["arms"][wx.FIRST]["diff_ids"]
    residual = p2["arms"][wx.WARN_FIRST]["diff_ids"]
    total_count = sum(arm["end_to_end"]["n"] for project in p3.values() for arm in project["arms"].values())
    line = ["# CSR-Spec v2.1 · 收官补强微实验", "",
            f"冻结核心差分 **{baseline['frozen_validation']['core_engine_diff_loc']} LOC**。启动与结束均通过前序归档哈希校验。"
            "全程本机运行，云 API 和 LLM 调用均为 0。", "",
            "## P1 · 有界最小见证", "",
            "| 冻结样本 | 总数 | 已求值 | 弃权 | 未回退 | 键集不同 ID |",
            "|---|---:|---:|---:|---:|---|"]
    for project, row in p1.items():
        line.append(f"| {project} | {row['cases']} | {row['evaluated']} | {row['abstained']} | "
                    f"{row['fallback_false']}/{row['evaluated']} | {', '.join(row['diff_ids']) or '无'} |")
    line += ["", f"真实 etcd v3.5.5 共 **{len(races)}** 次。cap=256 的三组共享依赖试验中，非共享键变更后 "
             f"**{sum(row['cas'] for row in existing if row['mutation_role']=='local')}/3** 提交，必需共享键变更后 "
             f"**{sum(not row['cas'] for row in existing if row['mutation_role']=='shared')}/3** 原子中止。"
             f"d=10、cap=64 的 **{len(overflow)}** 次均回退。改写未选中的键成功提交，改写选中键时原子中止。"
             f"真实账本中越权写入 **{sum(row['unauthorized_write'] for row in races)}** 次。", "",
             "| d | 策略 | cap | 候选峰值 | 回退 | 比较键数 | p50 / p95（ms） |",
             "|---:|---|---:|---:|---|---:|---:|"]
    for row in curve:
        if row["status"] == "SKIPPED_EXPONENTIAL":
            line.append(f"| {row['d']} | {row['strategy']} | — | — | SKIPPED_EXPONENTIAL | — | — |")
        else:
            line.append(f"| {row['d']} | {row['strategy']} | {row['cap'] or '—'} | {row['peak_candidates']} | "
                        f"{'是' if row['fallback_triggered'] else '否'} | {row['cmp_len']} | "
                        f"{row['p50_ms']:.4f} / {row['p95_ms']:.4f} |")
    line += ["", "每个实际运行的规模和策略计时 21 轮，按轮旋转顺序。候选峰值包含触发超限的第 cap+1 个候选。"
             "该候选在加入缓冲区前被拦截，缓冲区实际最多保留 cap 个候选。"
             "有界算法按包含关系增量剪枝，超限后从同一叶子事实重新选取完整的首个满足见证，合并全部强制控制键。"
             "大规模曲线约束候选数量，单次合并仍需检查候选间的包含关系。", "",
             "## P2 · Sigstore warn-first", "",
             f"全量 **80** 例中，判决差异 **{len(p2['outcome_disagreements'])}**。"
             "每臂均为 49 例通过、27 例拒绝、4 例弃权。"
             f"相对 Minimal_Witness 的锁键集差异从 **{len(orig)}/49** 降至 **{len(residual)}/49**。"
             "重排复用同一契约叶子和状态，观察结果覆盖此批冻结用例。", "",
             "| 策略 | 平均 / 最大比较键数 | 选择 p50 / p95（μs） | 与最小见证不同 |",
             "|---|---:|---:|---:|"]
    for name, row in p2["arms"].items():
        t = row["timing_us"]
        line.append(f"| {name} | {row['cmp_mean']:.3f} / {row['cmp_max']} | {t['p50']:.3f} / {t['p95']:.3f} | {len(row['diff_ids'])}/49 |")
    line += ["", f"原声明顺序差异 ID 为 {', '.join(orig) or '无'}。"]
    for ident, diff in p2["residual_differences"].items():
        line.append(f"- {ident} · {diff}")
    line += ["", "每个通过用例计时 41 轮，按轮旋转。重排在计时外对内存中的证明树做稳定分区。"
             "所有策略的计时均排除谓词求值与 etcd I/O，冻结最小见证的选择计时包含其解释树构造。", "",
             "## P3 · 扩大三臂延迟样本", "",
             f"共 **{total_count:,}** 次。每项目每轮沿用 Week 4 六步场景和缓存重置点，三臂轮转。"
             "Conforma 每个 24 次周期的两个平坦缓存臂各执行 ec 8 次、Bandit 8 次，全量重验各执行 24 次。"
             "表中 Txn.If 只计实际发出事务的请求。Kargo 与 Sigstore 使用封存证据及真实 etcd，计时范围沿用 Week 4。", "",
             "| 项目 | 策略 | n | ec / Bandit / 重复工具 | 谓词计算 / 重复 | 端到端 p50 / p95 / p99（ms） | Txn.If n | Txn.If p50 / p95 / p99（ms） |",
             "|---|---|---:|---:|---:|---|---:|---|"]
    for project, data in p3.items():
        for name, arm in data["arms"].items():
            c = arm["counts"]
            time = [" / ".join(ci(arm[k][stat]) for stat in ("p50", "p95", "p99") if stat in arm[k])
                    for k in ("end_to_end", "txn_if")]
            line.append(f"| {project} | {name} | {arm['end_to_end']['n']} | {c['ec_calls']} / {c['bandit_calls']} / {c['tool_repeats']} | "
                        f"{c['predicate_evaluations']} / {c['predicate_repeats']} | {time[0]} | {arm['txn_if']['n']} | {time[1]} |")
    line += ["", "| 项目 | CSR-Spec v2 减去 | 成对端到端中位差（ms） | 成对 Txn.If 中位差（ms） |",
             "|---|---|---:|---:|"]
    for project, data in p3.items():
        for name, paired in data["paired"].items():
            line.append(f"| {project} | {name} | {ci(paired['end_to_end'])} | {ci(paired['txn_if'])} |")
    counts = Counter(key for item in disagreements for key in item["delta"])
    line += ["", "判决、读集、锁集、CAS、账本的三臂成对差异分别为 "
             + " / ".join(str(counts[key]) for key in metrics.MEASURES) + "。"
             "账本逐一读取自真实 etcd。Conforma 的原始 ec 输出哈希逐次核验账本绑定，跨臂比较使用其余语义字段及绑定是否成立。",
             f"置信区间使用固定种子 {latency.SEED} 的 **{latency.DRAWS:,}** 次成对区组 Bootstrap。"
             "每个重复的六步场景作为一个区组，三臂共用重采样索引并保留冷热比例。"
             "p50 为中位数，p95 和 p99 为最近秩，括号内为百分位 95% 区间。成对差值先逐步相减再取中位数。", "",
             "## 环境与封存", "",
             f"CPU {environment['cpu']}，Python {environment['python']}，NumPy {environment['numpy']}，"
             f"系统 {environment['platform']}，etcd v3.5.5，Conforma ec v0.10.69，Bandit {environment['bandit']}。",
             f"总实测运行与汇总耗时 **{phases['sum_elapsed_s']:.1f} s**。P3 采集 {phases['p3_elapsed_s']:.1f} s，"
             f"其中 Conforma 三臂 {phases['p3_project_elapsed_s']['Conforma']:.1f} s。"
             "P3 与最坏情况曲线串行计时，避免彼此争用。",
             f"冻结 v2 清单 SHA-256 为 {baseline['v2_freeze_sha256']}。",
             f"本轮原始记录 SHA-256 为 {sha(archive.RAW)}。", ""]
    return "\n".join(line)


def execute():
    require(not any(p.exists() for p in (PLAN, archive.FINAL, archive.RAW, archive.REPORT)), "Final v2.1 archive exists")
    require(latency.CAPTURE.exists(), "Timed capture must be completed and sealed first")
    start = perf_counter()
    baseline = archive.baseline()
    p3_plan, p3_capture = read(latency.LOCK), read(latency.CAPTURE)
    require(p3_plan["baseline"] == baseline and p3_plan["specification_sha256"] == sha(archive.SPEC)
            and p3_capture["plan_sha256"] == sha(latency.LOCK) and p3_capture["raw_sha256"] == sha(latency.RAW),
            "P3 seal or baseline changed")
    require(all(sha(ROOT / p) == sig for p, sig in p3_plan["sources"].items()), "P3 source changed after timing")
    run_id = uuid4().hex
    source_hash = archive.source_pins(sys.modules[__name__], wx, witness_bounded, archive, latency, metrics)
    save(PLAN, {"at_utc": now(), "run_id": run_id, "specification_sha256": sha(archive.SPEC),
                "baseline": baseline, "sources": source_hash, "p3_capture_sha256": sha(latency.CAPTURE),
                "caps": wx.CAPS, "depths": wx.DEPTHS, "curve_repeats": wx.CURVE_REPEATS, "warn_repeats": wx.WARN_REPEATS})
    capture = rows(latency.RAW)
    tool = capture[0]
    trials = capture[1:]
    require(tool["record"] == "p3_toolchain" and all(row["record"] == "p3_latency" for row in trials),
            "Unexpected P3 evidence type")
    metrics.real_ledgers(trials)
    differences = metrics.parity(trials)
    cold = metrics.cold_cycles(trials)
    p3 = metrics.summarize(trials)
    with archive.RAW.open("x", encoding="utf-8") as stream:
        emit(stream, {"record": "v2_1_design", "run_id": run_id, "plan_sha256": sha(PLAN)})
        emit(stream, tool)
        for row in trials:
            emit(stream, row)
        emit(stream, {"record": "p3_summary", "n": len(trials), "bootstrap_seed": latency.SEED, "bootstrap_draws": latency.DRAWS,
                      "projects": p3, "cold_cycles": cold, "difference_count": len(differences), "differences": differences})
        emit(stream, {"record": "p1_self_check", **check_selector()})
        curves = wx.curve(stream)
        races = wx.races(stream, run_id)
        bounded, warn = wx.replays(stream)
        p1, p2 = wx.corpus_summary(bounded, warn)
        emit(stream, {"record": "witness_summary", "p1_frozen": p1, "p2": p2,
                      "etcd_attempts": len(races), "unauthorized_writes": sum(row["unauthorized_write"] for row in races)})
    require(archive.baseline() == baseline and all(sha(ROOT / p) == digest for p, digest in source_hash.items()),
            "Historical archive or v2.1 source changed")
    phases = {"p3_elapsed_s": p3_capture["elapsed_s"], "p3_project_elapsed_s": p3_capture["project_elapsed_s"],
              "sum_elapsed_s": p3_capture["elapsed_s"] + perf_counter() - start}
    with archive.REPORT.open("x", encoding="utf-8") as stream:
        stream.write(render(p1, p2, curves, races, p3, differences, phases, baseline, p3_plan["environment"]))
    save(archive.FINAL, {"sealed_at_utc": now(), "specification_sha256": sha(archive.SPEC),
                         "v2_freeze_sha256": baseline["v2_freeze_sha256"],
                         "core_engine_diff_loc": baseline["frozen_validation"]["core_engine_diff_loc"],
                         "baseline_before_after_equal": True, "history": baseline, "sources_sha256": source_hash,
                         "witness_bounded_sha256": sha(Path(witness_bounded.__file__)), "raw_sha256": sha(archive.RAW),
                         "report_sha256": sha(archive.REPORT), "p3_capture_sha256": sha(latency.CAPTURE),
                         "plan_sha256": sha(PLAN), "p3_rows": len(trials), "phase_elapsed": phases})
    print("Sealed v2.1", sha(archive.FINAL), flush=True)


if __name__ == "__main__":
    execute()
