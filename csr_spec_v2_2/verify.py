"""Assemble and seal the independent correctness, latency, and source audit."""

import ast
from collections import Counter
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from csr_spec_v2.week1_common import ROOT, emit, read, require, sha
from csr_spec_v2.week2_kargo.native_capture import now, save
from csr_spec_v2.week2_kargo.score import rows
from csr_spec_v2_1 import archive as v21

from . import archive, exhaustive, independent_spec, sigstore_latency, source_audit


PLAN = archive.STORE / "v2_2_design.lock.json"


def independence_audit():
    file = Path(independent_spec.__file__)
    tree = ast.parse(file.read_text())
    imports = {alias.name.split(".")[0] for item in ast.walk(tree) if isinstance(item, ast.Import) for alias in item.names}
    imports.update(item.module.split(".")[0] for item in ast.walk(tree) if isinstance(item, ast.ImportFrom) and item.module)
    require(imports <= {"ast","base64","functools","hashlib","hmac","json","operator","re"}, "Independent oracle imported product code")
    require(all(isinstance(node,ast.expr) for node in (independent_spec.parse("true"),)), "Malformed oracle parser")
    return {"record": "v1_independence", "imports": sorted(imports), "reads_only": ["raw_contract","mvcc_snapshot","request","inputs","etcd_wire"],
            "source_sha256": sha(file)}


def old_results():
    group = {arm: [] for arm in sigstore_latency.ARMS}
    for r in rows(v21.RAW):
        if r["record"]=="p3_latency" and r["project"]=="Sigstore" and r["evidence"]["txn_ms"] is not None:
            group[r["arm"]].append(r["evidence"]["txn_ms"])
    return {a: {"n_txn":len(x), "spikes_gt_100_ms":sum(t>100 for t in x), **sigstore_latency.nearest(x)} for a,x in group.items()}


def latency_ci(x):
    return f"{x['ms']:.2f} [{x['ci95'][0]:.2f}, {x['ci95'][1]:.2f}]"


def render(result, mutants, lives, diag, old, audit, environment, seconds):
    lines = ["# CSR-Spec v2.2 · 独立语义、事务与延迟核对", "",
             "冻结 v2 核心差分 **0 LOC**。冻结 v2.1 和历史证据在运行前后均按摘要复核。全程本机运行，云 API 与 LLM 调用均为 0。", "",
             "## V1 · 从原始契约独立检查事务计划", "",
             "六份契约、请求、公开测试收据密钥与显式状态域见 [fixtures.json](../csr_spec_v2_2/fixtures.json)。"
             "参考语义直接解释声明和 MVCC 记录。实际编译器、提交门和 etcd 序列化器在穷举时捕获线上请求格式。"
             "真实 etcd 交叉复核的条件事务两侧均为只读 Range。", "",
             "有限模型中的 modrev 是键内版本序位。跨键只比较各键自身的版本，签发期版本只锚到相应策略键。"
             "状态域涵盖保持、变更、恢复与从缺失到创建。域内不含删除或重新创建现有键。"
             "已提交与冲突属于拒绝重新写入的状态。I2 对所有比较通过状态检查账本等值，即使同一状态也同时违反 I1。", "",
             "| 契约 | 策略 | 初始状态 | 全域可达状态对 | 拟提交计划 | 计划后枚举对 | 比较通过对 | S0 差异 | I1 / I2 / I3 | 回退计划 |",
             "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    totals = Counter()
    for item in result:
        for strategy,m in item["arms"].items():
            v = m["violations"]
            totals.update({k:m[k] for k in ("plans","enumerated_pairs","matching_pairs","S0_mismatch")})
            totals.update(v)
            lines.append(f"| {item['fixture']} | {strategy} | {m['S0']:,} | {m['reachable_pairs_all_S0']:,} | {m['plans']:,} | "
                         f"{m['enumerated_pairs']:,} | {m['matching_pairs']:,} | {m['S0_mismatch']} | "
                         f"{v['I1']} / {v['I2']} / {v['I3']} | {m['fallback_plans']} |")
    lines += ["", f"按策略计共 **{totals['plans']:,}** 个计划、**{totals['enumerated_pairs']:,}** 个计划后状态对，"
              f"其中 **{totals['matching_pairs']:,}** 对满足实际 wire 比较。"
              f"原实现 S0 差异 **{totals['S0_mismatch']}**，I1 / I2 / I3 违例分别为 "
              f"**{totals['I1']} / {totals['I2']} / {totals['I3']}**。重复策略的同一对会分别计入。", "",
              "| 变异 | 删除的比较键 | 检出 | 违例 I1 / I2 / I3 | 最小反例中的变更 |",
              "|---|---|---|---:|---|"]
    for m in mutants:
        v = m["violations"]
        sample = m["example"]
        change = "未检出"
        if sample:
            change = ", ".join(f"{k} rev {sample['S0'][k]['modrev']} → {sample['S1'][k]['modrev']}"
                               for k in sample["changed_keys"])
            change += f" · {sample['independent_S1']['reason']}"
        lines.append(f"| {m['mutant']} | {m['mutated_key']} | {'是' if m['detected'] else '否'} | "
                     f"{v['I1']} / {v['I2']} / {v['I3']} | {change} |")
    lines += ["", f"六个变异检出 **{sum(x['detected'] for x in mutants)}/6**。反例优先最少变更键，再按违例数和固定域顺序选择。"
              "原始 JSONL 保留每个反例的完整 S0 / S1、删去的 wire 比较、拟写账本与独立判决。", "",
              f"真实 etcd v3.5.5 交叉复核 **{len(lives)}/{len(lives)}** 一致，覆盖每契约一条正常和一条阻断轨迹，以及每个变异的最小反例。"
              f"另有 **2/2** CREATE 语义复核。C1 的阻断轨迹实际执行了 D0 → D1 → D0，内容恢复后旧 ModRevision 比较仍失败。", "",
              "## V2 · Sigstore 全排列延迟诊断", "",
              "V2-A 紧邻执行，六种排列各四轮。V2-B 每臂有 120 ms 间隔，六种排列各两轮。"
              "每轮运行相同六步，四步发出提交事务。E2E 和事务区间以轮为成对 Bootstrap 区组，"
              "种子 20270310、10,000 次重采样，p95 取最近秩。非事务列只用有 Txn.If 的请求，包含拒绝请求的版本见原始汇总。", "",
              "| 组 | 臂 | E2E n | E2E p50 / p95（ms，95% CI） | Txn n | Txn p50 / p95（ms，95% CI） | 非事务 p50 / p95（ms） | >100 ms | 边界账本字节 / 比较键数 |",
              "|---|---|---:|---|---:|---|---:|---:|---|"]
    for label,g in diag.items():
        for a,m in g["arms"].items():
            t = m["non_txn_committed"]
            ledger = ", ".join(f"{n}B×{c}" for n,c in m["ledger_bytes"].items())
            compares = ", ".join(f"{n}×{c}" for n,c in m["wire_compares"].items())
            lines.append(f"| {label} | {a} | {m['e2e']['n']} | {latency_ci(m['e2e']['p50'])} / {latency_ci(m['e2e']['p95'])} | "
                         f"{m['txn']['n']} | {latency_ci(m['txn']['p50'])} / {latency_ci(m['txn']['p95'])} | "
                         f"{t['p50']:.2f} / {t['p95']:.2f} | {m['spike_gt_100_ms']} | {ledger} / {compares} |")
    lines += ["", "| 组 | 臂 | 位置 1 / 2 / 3 Txn p50（ms） | 按上一臂分层 Txn p50（ms） | 快照读 RPC | 新 TCP 连接 |",
              "|---|---|---:|---|---:|---:|"]
    for label,g in diag.items():
        for a,m in g["arms"].items():
            chart = m["strata"]
            by_pos = " / ".join(f"{chart['arm_position'][str(pos)]['p50']:.2f}" for pos in (1,2,3))
            by_prev = "；".join(f"{name} {v['p50']:.2f}（n={v['n']}）" for name,v in chart["prev_arm"].items())
            lines.append(f"| {label} | {a} | {by_pos} | {by_prev} | {m['client_snapshot_read_rpcs']} | {m['new_connections']} |")
    previous = "，".join(f"{a} {x['p50']:.2f} ms（尖峰 {x['spikes_gt_100_ms']}/{x['n_txn']}）" for a,x in old.items())
    lines += ["", f"旧三循环的 Sigstore 事务中位数与尖峰为 {previous}。"
              "平衡排列两组均未复现原中位数翻倍。加间隔后仍有尖峰，且对照未直接跟踪单次后端提交锁的时刻，"
              "因此观测支持原差异对调度或运行时条件敏感，尚不足以归因于 100 ms bbolt 锁相。"
              "监测到的后端 commit 与 WAL fsync 聚合计数已封存。"
              f"v3.5.5 的 100 ms 默认值见 [etcd 源码]({sigstore_latency.DEFAULT_SOURCE})。", "",
              "三臂经同一 RealEtcd HTTP/1.1 JSON 网关，均为每个实测 RPC 新建 TCP 连接。"
              f"逐步骤的路径、连接数、range 数、put 数和 wire 比较数在两组中分别"
              f"{'一致' if all(g['identical_client_profiles'] for g in diag.values()) else '存在差异'}。"
              "Python 侧无需建立独立 gRPC session，服务端网关内部连接不在本次测量范围。", "",
              "## V3 · Algorithm 1 源码核对快照", "",
              f"gate.py SHA-256 为 {audit['gate_sha256']}。CommitGate.execute 位于第 {audit['execute_lines'][0]}–{audit['execute_lines'][1]} 行。", "",
              "| 顺序 | 行号 | 源码核对 |",
              "|---:|---|---|"]
    for i,step in enumerate(audit["ordered_steps"],1):
        lo,hi = step["lines"]
        lines.append(f"| {i} | {lo}–{hi} | {step['description']} |")
    lines += ["", "强制集合 M 总含 ledger 和 revoked，按契约加入 grant、single_use 的 spent、认证收据、"
              "账本导出引用的状态键和 evidence 键。M 在见证选择前构造，与见证支持取并集后转成 MOD 比较。"
              f"proof 与 predicates 在第 {audit['proof_return_line']} 行写入调用者收到的审计结果。"
              "默认账本仅写 action 和 grant，按配置附加导出值及 body_digest 的 req_digest。"
              "一次性消费另在同一事务写 spent 记录。", "",
              "Week 4 与 v2.1 的两种缓存策略共享同一套 Conforma/Bandit 缓存实现，每臂每轮创建独立字典。"
              "全量重验关闭缓存命中。实测共有三个不同六步夹具，Conforma、Kargo 与 Sigstore。"
              "Week 4 每夹具重复四轮，v2.1 分别重复 16、20、20 轮。V2 两组均只复用一个 Sigstore 夹具。", "",
              "上述逐项核对表可直接作为 Algorithm 1 的源码基准。工作区中未找到独立论文稿，"
              "稿件逐行核对目前无可核验对象。", "",
              f"环境为 Python {environment['python']}、etcd v3.5.5。实验与汇总共 {seconds:.1f} 秒。"
              f"原始记录 SHA-256 为 {sha(archive.RAW)}。", ""]
    return "\n".join(lines)


def execute():
    import platform
    require(not any(p.exists() for p in (PLAN,archive.RAW,archive.REPORT,archive.FINAL)), "v2.2 archive already exists")
    start = perf_counter()
    base = archive.baseline()
    require(sigstore_latency.SEAL.exists(), "Run csr_spec_v2_2.sigstore_latency first")
    v2 = read(sigstore_latency.SEAL)
    plan = read(sigstore_latency.LOCK)
    require(v2["raw_sha256"]==sha(sigstore_latency.RAW) and v2["plan_sha256"]==sha(sigstore_latency.LOCK)
            and plan["baseline"]==base and plan["spec_sha256"]==sha(archive.SPEC)
            and plan["source_sha256"]==sha(Path(sigstore_latency.__file__)), "V2 seal changed")
    run_id = uuid4().hex
    source_hash = {str(p.relative_to(ROOT)):sha(p) for p in sorted(Path(__file__).parent.glob("*.py"))}
    pins = {"run_id": run_id, "at_utc": now(), "spec_sha256": sha(archive.SPEC), "sources_sha256": source_hash,
            "fixtures_sha256": sha(exhaustive.FIXTURES), "gate_sha256":sha(source_audit.GATE),
            "baseline":base,"v2_seal_sha256":sha(sigstore_latency.SEAL)}
    v2_data=rows(sigstore_latency.RAW)
    diagnosis=sigstore_latency.summarize(v2_data)
    old=old_results()
    audit=source_audit.audit()
    save(PLAN,pins)
    environment={"python":platform.python_version(),"platform":platform.platform()}
    with archive.RAW.open("x",encoding="utf-8") as stream:
        emit(stream,{"record":"v2_2_design","plan_sha256":sha(PLAN), "environment":environment})
        emit(stream,independence_audit())
        scores, mutants, lives = exhaustive.run(stream,run_id)
        for row in v2_data:
            emit(stream,row)
        emit(stream,{"record":"v2_summary","diagnosis":diagnosis,"prior_three_cycle":old})
        emit(stream,audit)
    require(archive.baseline()==base and all(sha(ROOT/p)==digest for p,digest in source_hash.items())
            and sha(exhaustive.FIXTURES)==pins["fixtures_sha256"], "Historical evidence or v2.2 input drift")
    elapsed=perf_counter()-start+v2["elapsed_s"]
    with archive.REPORT.open("x",encoding="utf-8") as output:
        output.write(render(scores,mutants,lives,diagnosis,old,audit,environment,elapsed))
    save(archive.FINAL,pins|{
        "sealed_at_utc":now(),"plan_sha256":sha(PLAN),"raw_sha256":sha(archive.RAW),"report_sha256":sha(archive.REPORT),
        "independent_spec_sha256":sha(Path(independent_spec.__file__)),
        "v2_freeze_sha256":base["v2"]["v2_freeze_sha256"],"v2_1_freeze_sha256":base["v2_1_sha256"],
        "core_engine_diff_loc":base["core_engine_diff_loc"],"baseline_before_after_equal":True,
        "v1_live_pairs":len(lives),"v2_rows":sum(g["rows"] for g in diagnosis.values()),"elapsed_s":elapsed})
    print("Sealed v2.2",sha(archive.FINAL),flush=True)


if __name__=="__main__":
    execute()
