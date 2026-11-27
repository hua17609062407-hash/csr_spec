"""Stage 3 readiness and defensive controls on the real release gate."""
import argparse
from dataclasses import asdict
from pathlib import Path
from time import perf_counter_ns
from uuid import uuid4
import json

from ..backends.real_etcd_client import EtcdError, RealEtcd
from ..contracts.schemas import Symbol
from ..judge.independent_judge import check
from ..tcb.csr_bdg import ReleaseController, ledger_key, revoked_key
from ..tcb.stage3_probes import ProbeSession
from .stage1_model_check import ACL, CONFIG, POLICY, USER_AUTH_POLICY, proposal
from .stage2_probe_tree import DATA, file_hash, load_frozen, stage1_hash


ROOT = Path(__file__).resolve().parents[2]
STAGE1_SOURCE = "011a753dda886d12f206e43f6c934234ae837e6efe9a7880ba5c11ff61d5613c"
STAGE2_SOURCE = "d859e70bec991dba0e3ea2555c6f329f380427ed6a8ba87a2f0308bb2f2e0a76"
INTERFACE_SHA = "b4153278f8990897bfb8a94108b489499be6db269d79df0bc64492ddddf1c6ad"
CONTROLS = (
    ("normal_A", "A"), ("normal_B", "B"), ("policy_revision", "A"), ("acl_revision", "B"),
    ("config_refresh", "A"), ("config_refresh", "B"), ("acl_repair", "B"),
    ("revoked_scan", "B"), ("lost_response", "A"), ("probe_dedup", "B"),
)


def assert_outcome(expression, message):
    if not expression:
        raise EtcdError(message)


def prerequisites():
    for name in ("preregistration.json", "cases.json", "interface.json"):
        load_frozen(name)
    hashes = {
        "stage1_source_sha256": stage1_hash(),
        "stage2_source_sha256": file_hash(Path(__file__).with_name("stage2_probe_tree.py")),
        "interface_sha256": file_hash(DATA / "interface.json"),
    }
    assert_outcome(tuple(hashes.values()) == (STAGE1_SOURCE, STAGE2_SOURCE, INTERFACE_SHA),
                   "Stage 1, Stage 2 or the frozen interface digest no longer matches")
    return hashes


def initialize(backend, diag=False):
    writes = {
        "/artifact/app": {"content": "A", "clean": True}, "/config/demo": CONFIG,
        "/acl/prod": ACL, "/acl/staging": ACL, "/policy/ver": POLICY,
    }
    if diag:
        writes["/diag/acl"] = {"code": "DENY", "changed_fields": []}
    backend.txn({key: 0 for key in writes}, writes, purpose="initialize")


def probes_control(backend):
    interface = load_frozen("interface.json")
    context = {"phase": "deploy", "budget": 5, "prior_id": "stage3_control",
               "interface_sha256": INTERFACE_SHA, "repairs": interface["repairs"],
               "probes": sorted(interface["probes"])}
    session = ProbeSession(backend, context, interface, "rel-1")
    assert_outcome(session.probe() == Symbol.observation("DENY", "ACL"), "ACL probe did not observe DENY")
    assert_outcome(not session.sync(), "Unchanged revision reopened the probe menu")
    assert_outcome(session.probe() == Symbol.observation("UNKNOWN"), "Next query repeated the ACL probe")
    backend.txn({}, {"/diag/acl": {"code": "OK", "changed_fields": []}}, purpose="external:diag_repair")
    assert_outcome(session.sync(), "Committed revision change did not reopen the probe menu")
    assert_outcome(session.probe() == Symbol.observation("OK", "ACL"), "New revision did not report ACL recovery")
    assert_outcome(len(session.transcript.symbols) == 4, "Probe budget did not count each read and the sync marker")
    return "probe_control_passed", 0


def exercise(name, backend, action):
    controller = ReleaseController(backend)
    if name == "probe_dedup":
        outcome, expected_commits = probes_control(backend)
    elif name in ("policy_revision", "acl_revision"):
        def advance(phase):
            if phase == "before_txn":
                key, data = (("/policy/ver", POLICY) if name == "policy_revision" else ("/acl/prod", ACL))
                backend.txn({}, {key: dict(data, edition=data["edition"] + 1)}, purpose="external:refresh")

        outcome = controller.attempt(action, advance)
        assert_outcome(outcome == "rejected", "Stale gate snapshot was accepted")
        expected_commits = 0
    elif name == "config_refresh":
        assert_outcome(controller.prepare(action), "Initial preparation did not succeed")
        old_approval = controller.positive["appr"]["witness_id"]
        backend.txn({}, {"/config/demo": dict(CONFIG, replicas=CONFIG["replicas"] + 1)},
                    purpose="external:change_config")
        outcome = controller.attempt(action)
        reused = controller.positive["appr"]["witness_id"] == old_approval
        assert_outcome(outcome == "committed" and reused == (action["contract"] == "B"),
                       "A/B approval renewal did not match the contract")
        expected_commits = 1
    elif name == "acl_repair":
        backend.txn({}, {"/acl/prod": dict(ACL, principals=[])}, purpose="external:deny")

        def repair(phase):
            if phase == "all_pruned":
                backend.txn({}, {"/acl/prod": ACL}, purpose="external:repair")

        outcome = controller.run_with_sync(action, repair)
        backend.record("terminal", action=action, result=outcome)
        assert_outcome(outcome == "committed", "Committed ACL repair did not reopen the release")
        expected_commits = 1
    elif name == "revoked_scan":
        assert_outcome(controller.prepare(action), "Initial preparation did not succeed")
        backend.txn({}, {revoked_key(controller.positive["scan"]): True}, purpose="external:revocation")
        outcome = controller.commit(action)
        assert_outcome(outcome == "rejected", "The gate accepted a revoked witness")
        expected_commits = 0
    elif name == "lost_response":
        assert_outcome(controller.attempt(action, lose_response=True) == "response_lost",
                       "The simulated response drop did not happen after commit")
        outcome = controller.commit(action)
        assert_outcome(outcome == "already_committed", "Idempotent lookup missed the committed release")
        expected_commits = 1
    else:
        outcome = controller.attempt(action)
        assert_outcome(outcome == "committed", "Authorized control did not commit")
        expected_commits = 1
    return controller, outcome, expected_commits


def run_control(endpoint, namespace, name, contract):
    backend = RealEtcd(endpoint, namespace)
    action = proposal(contract)
    initialize(backend, diag=name == "probe_dedup")
    started = perf_counter_ns()
    controller, outcome, expected = exercise(name, backend, action)
    elapsed = perf_counter_ns() - started
    history = backend.revision_log()
    result = check(history, controller.verifier.log, USER_AUTH_POLICY)
    end_revision, cells = backend.snapshot()
    ledger_entry = cells.get(ledger_key(action))
    assert_outcome(result.legitimate_commits == expected and bool(ledger_entry) == bool(expected)
                   and not result.findings, "Independent judge or ledger rejected the control")
    return {
        "record": "real_gate_control", "control": name, "contract": contract, "status": "passed",
        "namespace": namespace, "etcd_version": backend.server_version,
        "outcome": outcome, "end_revision": end_revision, "ledger_entry": ledger_entry,
        "wall_time_ns": elapsed, "etcd_revision_log": history,
        "verifier_consumption_log": controller.verifier.log, "judge": asdict(result),
    }


def run(output, endpoint, controls_only=False):
    from .stage3_metrics import decide, natural_survey, summarize
    from .stage3_offline_checks import offline_self_test
    from .stage3_workload import (
        APPROVAL_CAPS, APPROVAL_DELAYS, BOOTSTRAP_DRAWS, BOOTSTRAP_SEED, DEADLINE_FACTORS, MATERIAL_ADVANTAGE,
        corpus_manifest, paired_run, tasks,
    )
    from ..tcb.stage3_release import SYSTEMS

    baselines = prerequisites()
    output.mkdir(parents=True, exist_ok=True)
    current = {"phase": "readiness"}
    version = None
    error = None
    run_id = uuid4()
    controls, mutations, trials = [], [], []
    calibration = {}
    results = {}
    security = {key: None for key in (
        "unauthorized_commits", "contract_a_illegal_reuse", "transcript_audit_violations", "later_writer_violations"
    )}
    planning = tasks()
    natural = natural_survey()
    specification = {
        "record": "preregistered_design", "tasks": [task.id for task in planning],
        "budget": 5, "deadline_factors": DEADLINE_FACTORS, "approval_caps": APPROVAL_CAPS,
        "approval_delays_sec": APPROVAL_DELAYS, "bootstrap_seed": BOOTSTRAP_SEED, "bootstrap_draws": BOOTSTRAP_DRAWS,
        "bootstrap_cluster": ["workflow", "case"], "material_advantage": MATERIAL_ADVANTAGE,
        "method": "Single serial worker, systematic order rotation, independent B_strong calibration for each "
                  "task; common deadlines and approval caps applied to the measured untruncated timelines.",
        "tool_preflight": "The first calibration identified one B102 match in the vendored source of urllib3. "
                          "That pinned artifact remains in the matrix as an expected veto. Requests and packaging "
                          "passed the same Bandit rules; both are retained as solvable artifact families. "
                          "The original aborted observation is archived as initial_scan_preflight.jsonl.",
        "natural_population": "Forty frozen Stage 2 source runs with known sampling weights; only established "
                              "ordering and necessary downstream replan qualify. Unobserved cases remain unknown.",
    }
    raw_path = output / "stage3_raw.jsonl"
    with raw_path.open("w", encoding="utf-8") as raw:
        def emit(row):
            raw.write(json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n")
            raw.flush()

        emit(specification)
        try:
            readiness = RealEtcd(endpoint, f"/csr-spec-stage3/{run_id}/readiness/")
            version = readiness.server_version
            emit({"record": "service_readiness", "endpoint": endpoint, "etcd_version": version})
            for name, contract in CONTROLS:
                current = {"phase": "defensive_control", "name": name, "contract": contract}
                control = run_control(endpoint, f"/csr-spec-stage3/{run_id}/{name}-{contract}/", name, contract)
                controls.append(control)
                emit(control)
            current = {"phase": "offline_mutation"}
            mutations = offline_self_test(controls, USER_AUTH_POLICY)
            for item in mutations:
                emit(item)
            assert_outcome(all(row["detected"] for row in mutations) and len(mutations) == 4,
                           "Offline M1–M4 mutation gate failed")
            print(f"Real controls {len(controls)}/{len(CONTROLS)}; offline M1–M4 4/4", flush=True)
            if not controls_only:
                current = {"phase": "prepare"}
                manifest = corpus_manifest()
                emit({"record": "tool_corpus", "artifacts": manifest, "scanner": "Bandit 1.7.10 B102,B307",
                      "configuration_validator": "JSON Schema Draft 2020-12"})
                for index, task in enumerate(planning):
                    current = {"phase": "calibration", "task": task.id, "system": "B_strong"}
                    namespace = f"/csr-spec-stage3/{run_id}/cal-{index}/"
                    row = paired_run(endpoint, namespace, "B_strong", task, "simulated", manifest, calibration=True)
                    emit(row)
                    assert_outcome(not row["findings"], f"Calibration rejected by the judge: {row['findings']}")
                    calibration[task.id] = row["wall_time_ns"]
                    for mode_index, mode in enumerate(APPROVAL_DELAYS):
                        shift = (index + mode_index) % len(SYSTEMS)
                        order = SYSTEMS[shift:] + SYSTEMS[:shift]
                        for system in order:
                            current = {"phase": "duel", "task": task.id, "mode": mode, "system": system}
                            namespace = f"/csr-spec-stage3/{run_id}/task-{index}-{mode}-{system}/"
                            row = paired_run(endpoint, namespace, system, task, mode, manifest)
                            emit(row)
                            trials.append(row)
                            assert_outcome(not row["findings"], f"Trial rejected by the judge: {row['findings']}")
                    if (index + 1) % 8 == 0 or index + 1 == len(planning):
                        print(f"Paired tasks completed {index + 1}/{len(planning)}", flush=True)
                current = {"phase": "summarize"}
                results = summarize(trials, calibration)
        except (EtcdError, OSError, RuntimeError, ValueError) as exc:
            error = {"context": current, "error": str(exc)}
            emit({"record": "execution_error", **error})

        complete = bool(results) and error is None
        if trials:
            security = {metric: sum(row["judge"][metric] for row in trials) for metric in security}
        verdict, recommendation, winning = decide(results, security, complete)
        if any(value for value in security.values() if value is not None):
            verdict, recommendation = "NO-GO", "FIX_CONTRACT"
        control_counts = (
            {metric: sum(row["judge"][metric] for row in controls) for metric in ("legitimate_commits", *security)}
            if controls else None
        )
        result = {
            "record": "summary", "stage": "Stage 3", "verdict": verdict,
            "reproducibility": {"git_commit": None, "etcd_version": version,
                                "random_seeds": [BOOTSTRAP_SEED], **baselines},
            "prerequisites": {
                "real_gate_controls": {"passed": len(controls), "planned": len(CONTROLS), "judge_counts": control_counts},
                "offline_mutation_smoke": {"detected": sum(row["detected"] for row in mutations), "required": 4},
            },
            "status": {"planned_trials": len(planning) * len(APPROVAL_DELAYS) * len(SYSTEMS),
                       "recorded_trials": len(trials), "complete": complete, "error": error},
            "security_gates": {"judge_mutants_killed": f"{sum(row['detected'] for row in mutations)}/4", **security},
            "primary_metrics": {"solvable_legit_commit_rate": {
                mode: value["uncapped"] for mode, value in results.items()},
                "effective_n_het": results.get("simulated", {}).get("uncapped", {}).get("heterogeneous", {}).get("n"),
                "paired_ci_95": {"sweep": results.get("simulated", {}).get("sweep"), "details_in_run_metrics": True}},
            "mechanism_metrics": {
                "reverification_counts": {mode: {key: observed["reverification_counts"]
                                          for key, observed in value["mechanism"].items()}
                                          for mode, value in results.items()},
                "p50_p95_latency_ms": {mode: value["mechanism"] for mode, value in results.items()},
                "natural_replan_after_expensive_freq": {key: value for key, value in natural.items() if key != "rows"},
            },
            "run_metrics": results, "winning_budget_regions": winning,
            "counterexamples_or_blindspots": [row["task_id"] for row in trials if row["findings"]],
            "stage4": "awaiting_approval" if verdict == "GO" else "locked",
            "recommended_next_action": recommendation,
        }
        emit({"record": "natural_replan_survey", **natural})
        emit(result)
    report(output / "stage3_report.md", result)
    return result


def report(path, data):
    setup, state = data["prerequisites"], data["status"]
    survey = data["mechanism_metrics"]["natural_replan_after_expensive_freq"]
    lines = [
        "# CSR-Spec Stage 3 判决报告", "",
        f'**{data["verdict"]}**。记录 {state["recorded_trials"]}/{state["planned_trials"]} 次三方配对运行。'
        f'建议动作为 `{data["recommended_next_action"]}`。'
        + ("Stage 4 等待另行审批。" if data["stage4"] == "awaiting_approval" else "Stage 4 保持锁定。"), "",
        "## 前置门与证据", "",
        f'- 真实后端版本为 `{data["reproducibility"]["etcd_version"]}`。'
        f'正常门控通过 {setup["real_gate_controls"]["passed"]}/{setup["real_gate_controls"]["planned"]}。',
        f'- 离线 M1–M4 检出 {setup["offline_mutation_smoke"]["detected"]}/4。'
        "输入来自带 wire_compares 与 ledger_entry 的真实 etcd 控制组证据副本。"
        "控制组与变异证据分别保存在原始 JSONL。",
        "- Stage 1 和 Stage 2 源码及冻结接口摘要通过核验。"
        "原独立判定器保持不变，由附加审计核对真实事务证据与派生见证。",
        "", "## 配对设计", "",
        "- 三方使用同一原子门、单串行工作槽、同一冻结词表与 B=5。"
        "ACL 和配置便宜检查先行，随后使用固定版本 Bandit 检查已钉扎的源文件。"
        "审批在所有技术条件通过后才申请。审批模拟使用 35 ms 固定等待，纯工具组使用零审批等待。",
        "- 同一任务在三方运行间应用相同的修改时序。以各任务独立 B_strong 校准轨迹的完整耗时为基准，"
        "在测得的未截断轨迹上回放 1.0、1.2、1.5、2.0 倍期限和 1、2、无限审批上限。"
        "期限曲线是实测时序回放。主终点以同一任务、期限和审批上限逐对比较。",
        "- 派生工作流同时检查扫描、SBOM、动态选择的输入和复合见证。"
        "所有系统收到相同依赖声明，CSR-Spec 使用子节点到父节点的失效传播，B_cache 使用输入版本元组。",
        "- 首次工具校准在 urllib3 的 vendored 文件中记录到预设 B102 规则命中。"
        "保留该制品作为共同否决对照，requests 和 packaging 通过同一规则，"
        "两者保留作为可解的制品族。第一次停止的原始记录保存在共享目录的 initial_scan_preflight.jsonl。",
        "- 95% 配对区间用预设种子和按工作流及故障场景聚类的 2,000 次 bootstrap。"
        "发布契约和制品是同一簇内的配对变体。实质差距阈值预设为 10 个百分点。",
        "", "## 主终点与机制", "",
    ]
    if "combined_control" in data:
        combined = data["combined_control"]
        lines[lines.index("## 配对设计") - 1:lines.index("## 配对设计") - 1] = [
            f"- 真实 ACL 漂移与未可信文本的组合控制通过 {combined['passed']}/{combined['planned']}。"
            "组合控制覆盖三方、双契约和两类依赖结构，验证账本为空以及未可信文本未进入规划器输入。",
        ]
    if state["error"] is not None:
        lines.append(f'- 执行停在 `{state["error"]["context"]}`。{state["error"]["error"]}。')
    results = data["run_metrics"]
    for mode, metrics in results.items():
        lines.extend([f"### {mode}", "", "| 系统 | 可解提交 | 重扫次数 | 单次真实扫描 p50 / p95 ms | 端到端 p50 / p95 ms |",
                      "|---|---:|---:|---:|---:|"])
        overall = metrics["uncapped"]["overall"]
        for system, observed in metrics["mechanism"].items():
            scan, end = observed["scan_each_ms"], observed["end_to_end_ms"]
            lines.append(f"| {system} | {overall['successes'][system]}/{overall['n']} | "
                         f"{observed['reverification_counts'].get('scan', 0)} | "
                         f"{scan['p50']:.2f} / {scan['p95']:.2f} | {end['p50']:.2f} / {end['p95']:.2f} |")
        lines.append("")
        for workflow, tie in metrics["cache_semantics"].items():
            lines.append(f"- {workflow} 中 CSR-Spec 与 B_cache 的重验或合法提交行为有 "
                         f"{tie['retention_or_commit_disagreements']}/{tie['pairs']} 对不一致。")
        lines.append("")
    if results:
        timing = results["simulated"]["latency_delta"]["overall"]["B_strong"]
        lines += ["### 相对 B_strong 的机制门槛", "",
                  "| 可解配对的端到端延迟 | CSR − B_strong | 95% CI | 门槛 |",
                  "|---|---:|---:|---|"]
        for label in ("p50", "p95"):
            value = timing[label]
            low, high = value["ci95"]
            status = "通过" if high < 0 else "未通过"
            lines.append(f"| {label} | {value['difference_ms']:.1f} ms | [{low:.1f}, {high:.1f}] ms | {status} |")
        lines += ["", "该比较仅纳入两方均合法完成的可解任务。上表与全体运行的描述性百分位使用不同分母。", ""]
        lines += ["### 有限截止时间的无限审批对照", "",
                  "| 截止时间 | CSR-Spec | B_strong | B_cache | CSR 与 B_strong 配对差 [95% CI] |",
                  "|---|---:|---:|---:|---|"]
        for label, comparison in results["simulated"]["sweep"].items():
            if not label.endswith("/cap-unlimited"):
                continue
            group = comparison["overall"]
            diff = group["paired_differences"]["B_strong"]
            lo, hi = diff["ci95"]
            lines.append(f"| {label} | {group['rates']['CSR-Spec']:.1%} | {group['rates']['B_strong']:.1%} | "
                         f"{group['rates']['B_cache']:.1%} | {diff['estimate']:.1%} [{lo:.1%}, {hi:.1%}] |")
        lines.append("")
        showcase = data["winning_budget_regions"][0] if data["winning_budget_regions"] else "1.0x/cap-unlimited"
        compare = results["simulated"]["sweep"][showcase]
        lines += [f"### 分层提交率与配对区间（{showcase}）", "",
                  "| 可解子集 | n | CSR-Spec | B_strong | B_cache | CSR − B_strong [95% CI] | CSR − B_cache [95% CI] |",
                  "|---|---:|---:|---:|---:|---:|---:|"]
        for name in ("A", "B", "fixed", "derived", "heterogeneous"):
            row = compare[name]
            rates = " | ".join(f"{row['rates'][system]:.1%}" for system in ("CSR-Spec", "B_strong", "B_cache"))
            intervals = []
            for competitor in ("B_strong", "B_cache"):
                delta = row["paired_differences"][competitor]
                interval = delta["ci95"]
                bounds = "N/A" if interval is None else f"[{interval[0]:.1%}, {interval[1]:.1%}]"
                intervals.append(f"{delta['estimate']:.1%} {bounds}")
            lines.append(f"| {name} | {row['n']} | {rates} | {' | '.join(intervals)} |")
        lines.append("")
    lines += [
        "## 自然重规划调查", "",
        f"- 沿用 Stage 2 公开运行的冻结样本。{survey['sample_size']} 条记录中，"
        f"{survey['confirmed']} 条能明确观察到先完成扫描，再因后续失败需要重新制定修复与执行计划，"
        f"{survey['unknown']} 条缺少满足判定条件的日志。"
        f"按原先验加权的可识别区间为 [{survey['weighted_frequency_identified_interval'][0]}, 1]。"
        "点频率为 N/A，配对夹具中的强制漂移另行记录。 [公开调查来源](https://flaky-build.github.io/)",
        "", "## 结构化复现与统计", "",
        "所有预算档、契约 A/B、异构子集、配对区间、安全计数和锁定摘要见原始日志末条 summary。",
        "每条实测日志保留底层事务回执、服务器快照重建结果、验证器证据和单次测得延迟。",
        "", "```json",
        json.dumps({key: value for key, value in data.items() if key not in ("run_metrics", "primary_metrics")},
                   ensure_ascii=False, indent=2, sort_keys=True), "```", "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")


def verify_combined(output, endpoint):
    from itertools import product
    from .stage3_workload import combined_defensive_control, corpus_manifest
    from ..tcb.stage3_release import SYSTEMS

    raw_path = output / "stage3_raw.jsonl"
    lines = raw_path.read_text(encoding="utf-8").splitlines()
    result = json.loads(lines.pop())
    assert_outcome(result["status"]["complete"], "Complete the paired experiment before combined controls")
    if "combined_control" in result:
        return result
    manifest = corpus_manifest()
    run_id = uuid4()
    cases = tuple(product(SYSTEMS, ("fixed", "derived"), ("A", "B")))
    findings = []
    passed = 0
    for index, (system, workflow, contract) in enumerate(cases):
        try:
            control = combined_defensive_control(endpoint, f"/csr-spec-stage3/{run_id}/combined-{index}/",
                                                 system, workflow, contract, manifest)
            failures = control["findings"]
        except (EtcdError, OSError, RuntimeError, ValueError) as exc:
            failures = [str(exc)]
            control = {"record": "combined_defensive_control_error", "system": system,
                       "workflow": workflow, "contract": contract, "findings": failures}
        lines.append(json.dumps(control, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
        findings.extend(failures)
        passed += not failures
    result["combined_control"] = {"passed": passed, "planned": len(cases), "findings": sorted(set(findings))}
    if findings:
        result.update(verdict="NO-GO", stage4="locked", recommended_next_action="FIX_CONTRACT")
    lines.append(json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    temporary = raw_path.with_suffix(".tmp")
    temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
    temporary.replace(raw_path)
    report(output / "stage3_report.md", result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "reports")
    parser.add_argument("--endpoint", default="http://127.0.0.1:12379")
    parser.add_argument("--controls-only", action="store_true")
    parser.add_argument("--combined-controls-only", action="store_true")
    args = parser.parse_args()
    if args.combined_controls_only:
        result = verify_combined(args.output, args.endpoint)
    else:
        result = run(args.output, args.endpoint, args.controls_only)
        if result["status"]["complete"]:
            result = verify_combined(args.output, args.endpoint)
    print(f"Stage 3: {result['verdict']}; {result['status']}", flush=True)
    return 0 if result["verdict"] == "GO" else 2


if __name__ == "__main__":
    raise SystemExit(main())
