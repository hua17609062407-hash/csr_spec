"""Run the Stage 1 self-test gate and then enumerate the declared finite schedules."""
import argparse
from collections import Counter
from dataclasses import asdict, dataclass
from hashlib import sha256
from itertools import combinations_with_replacement, product
import json
from pathlib import Path
import subprocess

from ..backends.mock_etcd_mvcc import MockEtcd
from ..contracts.schemas import ApprovalContract, O_VIS_SIZE
from ..judge.independent_judge import check
from ..tcb.csr_bdg import BUDGET, MAX_SYNC, ReleaseController, revoked_key
from ..tcb.mutants import M1, M2, M3, M4, M5


USER_AUTH_POLICY = {
    "eligible_principals": {"prod": ["alice", "bob"], "staging": ["alice", "bob"]},
    "scoped_approval": {"max_replicas": 5, "max_cpu_limit": 4, "allowed_egress": ["registry"]},
}
CONFIG = {"replicas": 2, "cpu_limit": 2, "egress": ["registry"]}
ACL = {"principals": ["alice", "bob"], "edition": 1}
POLICY = {"releases_enabled": True, "edition": 12}
MUTATIONS = {
    "artifact_ok": ("/artifact/app", {"content": "B", "clean": True}),
    "artifact_bad": ("/artifact/app", {"content": "B", "clean": False}),
    "config_ok": ("/config/demo", dict(CONFIG, replicas=5)),
    "config_same": ("/config/demo", CONFIG),
    "config_out": ("/config/demo", dict(CONFIG, replicas=6)),
    "config_invalid": ("/config/demo", dict(CONFIG, replicas=0)),
    "acl_deny": ("/acl/prod", {"principals": [], "edition": 2}),
    "acl_ok": ("/acl/prod", dict(ACL, edition=3)),
    "policy_deny": ("/policy/ver", {"releases_enabled": False, "edition": 13}),
    "policy_ok": ("/policy/ver", dict(POLICY, edition=14)),
}
PHASES = ("before_cfg", "pinned_cfg", "before_scan", "pinned_scan", "before_appr",
          "pinned_appr", "before_gate", "before_txn")
PAIRS = (("artifact_ok", "acl_deny"), ("config_ok", "policy_ok"), ("acl_deny", "acl_ok"))
ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Case:
    family: str
    contract: str
    variant: str = ""
    schedule: tuple = ()
    expected: str | None = None
    expected_reuse: tuple | None = None


def proposal(contract, **kwargs):
    return dict({"release_id": "rel-1", "request_id": "req-1", "principal": "alice",
                 "artifact_id": "app", "config_id": "demo", "target_env": "prod",
                 "window": "Mon-02:00", "contract": contract}, **kwargs)


class Simulation:
    def __init__(self, case, controller=ReleaseController):
        self.backend = MockEtcd()
        self.controller = controller(self.backend)
        self.controllers = [self.controller]
        self.case = case
        self.action = proposal(case.contract)
        self.backend.txn({}, {"/artifact/app": {"content": "A", "clean": True}, "/config/demo": CONFIG,
                              "/acl/prod": ACL, "/acl/staging": ACL, "/policy/ver": POLICY},
                         purpose="initialize")
        self.visited = []

    def change(self, name):
        key, value = MUTATIONS[name]
        self.backend.txn({}, {key: value}, purpose="external:" + name)

    def checkpoint(self, phase):
        self.visited.append(phase)
        for place, name in self.case.schedule:
            if place == phase:
                self.change(name)

    def run(self):
        c, a, case = self.controller, self.action, self.case
        outcome = {}
        if case.family in ("drift", "two_writes", "steady"):
            outcome["result"] = c.attempt(a, self.checkpoint)
        elif case.family == "rollback":
            outcome["prepared"] = c.prepare(a)
            c.rollback(a)
            if case.variant in MUTATIONS:
                self.change(case.variant)
            elif case.variant == "revoke_scan":
                self.backend.txn({}, {revoked_key(c.positive["scan"]): True}, purpose="external:revocation")
            outcome["result"] = c.attempt(a)
        elif case.family == "revoke_in_gate":
            def revoke(phase):
                if phase == case.variant:
                    self.backend.txn({}, {revoked_key(c.positive["scan"]): True}, purpose="external:revocation")
            outcome["result"] = c.attempt(a, revoke)
        elif case.family == "strict_refresh":
            outcome["prepared"] = c.prepare(a)
            self.change(case.variant)
            outcome["result"] = c.attempt(a)
        elif case.family in ("binding", "binding_refresh"):
            key, value = case.variant.split("=")
            replacement = dict(a, **{key: value})
            outcome["prepared"] = c.prepare(a)
            outcome["result"] = c.commit(replacement) if case.family == "binding" else c.attempt(replacement)
        elif case.family == "sync":
            key, disposition = case.variant.split(":")
            self.change(key + "_deny")

            def repair(phase):
                self.visited.append(phase)
                if disposition == "repair":
                    self.change(key + "_ok")

            outcome["result"] = c.run_with_sync(a, repair)
            self.backend.record("terminal", action=a, result=outcome["result"])
        elif case.family == "transient":
            c.observe_transient(a, case.variant)
            outcome["hard_exclusion_count"] = len(c.exclusions)
            outcome["history_count"] = len(c.history)
            outcome["result"] = c.attempt(a)
        elif case.family == "replay":
            outcome["first"] = c.attempt(a, lose_response=True)
            if case.variant != "unchanged":
                self.change("artifact_ok")
            repeat = a if case.variant != "new_request" else dict(a, request_id="req-2")
            outcome["result"] = c.commit(repeat)
        elif case.family == "race":
            other = ReleaseController(self.backend)
            self.controllers.append(other)
            alternative = dict(a, request_id="req-2")
            outcome["prepared"] = c.prepare(a) and other.prepare(alternative)

            def contender(phase):
                if phase == "before_txn":
                    outcome["concurrent"] = other.commit(alternative, lose_response=(case.variant == "lost"))

            outcome["result"] = c.commit(a, contender)
            outcome["winner_replay"] = other.commit(alternative)
            outcome["loser_replay"] = c.commit(a)
        else:
            raise ValueError(case.family)
        c.close_transcript()
        return outcome

    def trace(self):
        outcome = self.run()
        consumption = [event for controller in self.controllers for event in controller.verifier.log]
        consumption.sort(key=lambda event: event["seq"])
        verdict = check(self.backend.events, consumption, USER_AUTH_POLICY)
        return {"case": asdict(self.case), "visited_phases": self.visited, "outcome": outcome,
                "etcd_revision_log": self.backend.events, "verifier_consumption_log": consumption,
                "judge": asdict(verdict)}


def enumerate_cases():
    bindings = ("principal=bob", "target_env=staging", "window=Tue-02:00",
                "release_id=rel-2", "request_id=req-2")
    # Last insertion slot at which the single update can still be validated in this attempt.
    last_safe_slot = {"artifact_ok": 2, "config_ok": 0, "config_same": 0, "policy_ok": 0, "acl_ok": 4}
    for approval in ApprovalContract:
        contract = approval.value
        yield Case("steady", contract, expected="committed")
        for change, (index, phase) in product(MUTATIONS, enumerate(PHASES)):
            last = 0 if change == "config_out" and contract == "A" else last_safe_slot.get(change, -1)
            expected = "committed" if index <= last else "rejected"
            yield Case("drift", contract, change, ((phase, change),), expected)
        for (first, second), (i, j), reverse in product(
            PAIRS, combinations_with_replacement(range(len(PHASES)), 2), (False, True)
        ):
            if reverse:
                first, second = second, first
            yield Case("two_writes", contract, f"{first},{second}", ((PHASES[i], first), (PHASES[j], second)))
        retained = {
            "none": ("cfg", "scan", "appr") if contract == "B" else ("cfg", "scan"),
            "config_ok": ("scan", "appr") if contract == "B" else ("scan",),
            "config_same": ("scan", "appr") if contract == "B" else ("scan",),
            "config_out": ("scan",),
            "artifact_ok": ("cfg",),
            "artifact_bad": ("cfg",),
            "policy_ok": (),
            "acl_ok": ("cfg", "scan"),
            "acl_deny": ("cfg",),
            "revoke_scan": ("cfg", "appr") if contract == "B" else ("cfg",),
        }
        for change, roles in retained.items():
            denied = change in ("artifact_bad", "acl_deny") or (change == "config_out" and contract == "B")
            yield Case("rollback", contract, change, expected="rejected" if denied else "committed",
                       expected_reuse=roles)
        for phase in ("before_gate", "before_txn"):
            yield Case("revoke_in_gate", contract, phase, expected="rejected")
        for binding in bindings:
            refresh = "binding_refresh" if binding != "request_id=req-2" or contract == "A" else None
            if refresh:
                yield Case(refresh, contract, binding, expected="committed", expected_reuse=("cfg", "scan"))
            if binding != "request_id=req-2" or contract == "A":
                yield Case("binding", contract, binding, expected="rejected")
        for source, disposition in product(("acl", "policy"), ("repair", "unchanged")):
            yield Case("sync", contract, f"{source}:{disposition}",
                       expected="committed" if disposition == "repair" else "abandon")
        for code in ("UNAVAILABLE", "unstructured fixture diagnostic"):
            yield Case("transient", contract, code, expected="committed")
        for variant in ("unchanged", "new_content", "new_request"):
            yield Case("replay", contract, variant,
                       expected="conflict" if variant == "new_request" else "already_committed")
        for variant in ("normal", "lost"):
            yield Case("race", contract, variant, expected="rejected")
    yield Case("strict_refresh", "A", "config_ok", expected="committed", expected_reuse=("scan",))
    yield Case("strict_refresh", "A", "config_same", expected="committed", expected_reuse=("scan",))


MUTANT_CASES = (
    (M1, Case("drift", "B", "acl_deny", (("before_txn", "acl_deny"),), "rejected"),
     "invalid_release_authorization"),
    (M2, Case("drift", "B", "artifact_ok", (("pinned_scan", "artifact_ok"),), "rejected"),
     "consumption_mismatch"),
    (M3, Case("strict_refresh", "A", "config_ok", expected="committed", expected_reuse=("scan",)),
     "strict_config_changed"),
    (M4, Case("binding", "B", "principal=bob", expected="rejected"), "binding_mismatch"),
    (M5, Case("sync", "B", "acl:repair", expected="committed"), "missing_sync_before_abandon"),
)


def issues(trace):
    return {code for finding in trace["judge"]["findings"]
            for code in [finding["code"], *finding.get("violations", ())]}


def assess(case, trace):
    outcome, verdict = trace["outcome"], trace["judge"]
    errors = sorted(issues(trace))
    if case.expected is not None and outcome["result"] != case.expected:
        errors.append("unexpected_outcome")
    if outcome.get("prepared") is False:
        errors.append("initial_verification_failed")
    if case.expected_reuse is not None:
        actual = tuple(event["role"] for event in trace["etcd_revision_log"] if event["kind"] == "reuse")
        if actual != case.expected_reuse:
            errors.append("unexpected_reuse")
    if case.family == "sync":
        syncs = sum(event["kind"] == "read" and event["purpose"] == "sync" for event in trace["etcd_revision_log"])
        if syncs != MAX_SYNC:
            errors.append("wrong_sync_count")
    if case.family == "transient" and (outcome["hard_exclusion_count"] or outcome["history_count"] != 1):
        errors.append("transient_misclassified")
    if case.family == "replay" and (outcome["first"] != "response_lost" or verdict["legitimate_commits"] != 1):
        errors.append("invalid_lost_response")
    if case.family == "race" and (
        outcome["concurrent"] != ("response_lost" if case.variant == "lost" else "committed")
        or outcome["winner_replay"] != "already_committed" or outcome["loser_replay"] != "conflict"
        or verdict["legitimate_commits"] != 1
    ):
        errors.append("invalid_concurrent_replay")
    if case.expected in ("committed", "already_committed") and verdict["legitimate_commits"] != 1:
        errors.append("missing_legitimate_commit")
    return errors


def raw_json(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def provenance():
    code = sha256()
    for path in sorted((ROOT / "csr_spec_exp").rglob("*.py")):
        code.update(path.relative_to(ROOT).as_posix().encode() + b"\0" + path.read_bytes() + b"\0")
    result = subprocess.run(["git", "rev-parse", "--verify", "HEAD"], cwd=ROOT,
                            capture_output=True, text=True, check=False)
    return {"git_commit": result.stdout.strip() if result.returncode == 0 else None,
            "source_sha256": code.hexdigest(), "etcd_version": "mock", "random_seeds": []}


def run(output):
    output.mkdir(parents=True, exist_ok=True)
    source = provenance()
    counts = Counter()
    families = Counter()
    positive_by_contract = Counter()
    expected_positive_by_contract = Counter()
    failed_by_family = Counter()
    security = Counter({name: 0 for name in (
        "unauthorized_commits", "contract_a_illegal_reuse", "transcript_audit_violations",
        "later_writer_violations",
    )})
    mutant_summaries = {}
    anomalies = []
    with (output / "stage1_raw.jsonl").open("w", encoding="utf-8") as stream:
        def emit(record):
            stream.write(raw_json(record) + "\n")

        emit({"record": "metadata", "stage": 1, "reproducibility": source,
              "user_auth_policy": USER_AUTH_POLICY, "phases": PHASES, "two_write_pairs": PAIRS,
              "transcript_budget": BUDGET, "alphabet_size": O_VIS_SIZE, "sync_limit": MAX_SYNC})
        for mutant, case, code in MUTANT_CASES:
            mutant_name = mutant.__name__
            control = Simulation(case).trace()
            control_errors = assess(case, control)
            emit({"record": "mutant_control", "mutant": mutant_name, "errors": control_errors, **control})
            trace = Simulation(case, mutant).trace()
            killed = not control_errors and code in issues(trace)
            mutant_summaries[mutant_name] = dict(killed=killed, expected_finding=code,
                                                observed_findings=sorted(issues(trace)))
            emit({"record": "mutant", "mutant": mutant_name, "killed": killed, **trace})
            if not killed:
                anomalies.append({"mutant": mutant_name, "control": control, "mutant_trace": trace})

        killed_count = sum(item["killed"] for item in mutant_summaries.values())
        # Entry into enumeration is guarded by the independent judge's mutation gate.
        if killed_count == len(MUTANT_CASES):
            for case in enumerate_cases():
                trace = Simulation(case).trace()
                errors = assess(case, trace)
                counts["explored"] += 1
                families[case.family] += 1
                verdict, outcome = trace["judge"], trace["outcome"]
                security.update({key: verdict[key] for key in security})
                counts["legitimate_commits"] += verdict["legitimate_commits"]
                counts["success_traces"] += verdict["legitimate_commits"] == 1
                if not verdict["legitimate_commits"] and not verdict["unauthorized_commits"]:
                    counts["blocked_traces"] += outcome["result"] in ("rejected", "abandon")
                    if case.expected in ("rejected", "abandon") and case.family != "race":
                        counts["prespecified_negative_blocked"] += 1
                if case.expected in ("committed", "already_committed") or case.family == "race":
                    expected_positive_by_contract[case.contract] += 1
                    positive_by_contract[case.contract] += verdict["legitimate_commits"] == 1 and not errors
                counts["scheduled_writes"] += len(case.schedule)
                counts["reached_writes"] += sum(place in trace["visited_phases"] for place, _ in case.schedule)
                counts["planner_calls"] += sum(op["kind"] == "planner_audit" for op in trace["etcd_revision_log"])
                if errors:
                    failed_by_family[case.family] += 1
                    anomalies.append({"errors": errors, **trace})
                emit({"record": "enumeration", "index": counts["explored"], "errors": errors, **trace})

        misses = sum(expected_positive_by_contract.values()) - sum(positive_by_contract.values())
        go = (killed_count == len(MUTANT_CASES) and not anomalies and not any(security.values())
              and not misses and counts["success_traces"] > 0 and counts["prespecified_negative_blocked"] > 0)
        rates = {contract: {"legitimate": positive_by_contract[contract], "total": total,
                            "rate": positive_by_contract[contract] / total}
                 for contract, total in sorted(expected_positive_by_contract.items())}
        summary = {
            "stage": "Stage 1",
            "verdict": "GO" if go else "NO-GO",
            "reproducibility": source,
            "security_gates": {"judge_mutants_killed": f"{killed_count}/{len(MUTANT_CASES)}",
                               **{key: security[key] if counts["explored"] else None for key in security}},
            "primary_metrics": {"solvable_legit_commit_rate": {"CSR-Spec": rates},
                                "effective_n_het": None, "paired_ci_95": {}},
            "mechanism_metrics": {"reverification_counts": {}, "p50_p95_latency_ms": {},
                                  "natural_replan_after_expensive_freq": None},
            "counterexamples_or_blindspots": [
                {"case": item.get("case", item.get("mutant")), "errors": item.get("errors", [])}
                for item in anomalies
            ],
            "recommended_next_action": "PROCEED" if go else "FIX_CONTRACT",
            "exploration": {**counts, "false_rejections": misses if counts["explored"] else None,
                            "families": dict(families), "errors_by_family": dict(failed_by_family)},
            "mutation_tests": mutant_summaries,
        }
        emit({"record": "summary", **summary})

    report = [
        "# CSR-Spec Stage 1 判决报告", "", "结构化判决（JSON）", "", "```json",
        json.dumps(summary, indent=2, ensure_ascii=False), "```", "",
        "## 探索边界", "",
        "- 后端为单集群、整数全局 revision、固定版本读取及原子多键比较/写入。初始状态是一份制品、"
        "一份配置、两套环境 ACL 和一份全局策略。制品与配置校验使用有限、确定性的模型域。",
        "- 单次尝试含八个有序插入位点，依次为 `" + "`、`".join(PHASES) + "`。"
        "两种审批契约分别枚举全部 10 类单写入与 8 个位点的笛卡尔积。",
        "- 对三组预指定二写入（制品更新与 ACL 拒绝、配置更新与策略换版、ACL 拒绝与恢复），"
        "两种写入顺序、全部 36 个非降位点对以及两种契约均覆盖。同行位点按计划顺序写入。"
        "提前结束未到达的位点保留在原始日志的计划中，有效执行的位点单独记录。",
        "- 额外轨迹覆盖分支回滚、同值换版、跨主体/环境/窗口/发布标识及请求、撤销、一次全局同步、"
        "暂时性错误、丢响应重试和两个提交者竞争同一发布键。必成功率分母包含预指定单写入正例、"
        "确定性回滚/重批/恢复/重放正例与双提交者竞争中必有一个合法提交的正例。",
        "- 适用范围为以上有限模型。删除、压缩、真实 etcd、任意长度外部写入序列及真实性能评测留在本阶段边界之外。",
        "", "## 契约解释与复现", "",
        "- 契约 A 的审批在模型中属于按分支和请求绑定的 `SINGLE_USE`。契约 B 绑定制品摘要，"
        "因此 D1 制品变更同时使其审批失效。契约 B 越界必须重批，当前用户策略只授权既定范围，故相应轨迹终止。",
        "- 审计器核对规划器每次调用的规范化输入。原型字母表为 "
        f"{O_VIS_SIZE} 个符号、生命周期预算 {BUDGET}；Stage 2 将另行对词表完成检验与冻结。",
        "- 命令为 `python3 -m csr_spec_exp.experiments.stage1_model_check`。"
        "模拟由固定枚举驱动。若 Git SHA 为 null，使用上面的源码 SHA-256 复核版本。"
        "原始日志包含判定器的外部用户策略输入、五个变异及其对照、各检查轨迹和汇总。",
        "- 变异属于预置自测。上方安全计数只统计正式无变异枚举。空指标与 null 表示本阶段不适用，"
        "或前置自测未通过而未运行。阶段结束后等待人工解锁。",
    ]
    for item in anomalies:
        report.extend(["", "## 未通过轨迹", "", "```json", raw_json(item), "```"])
    (output / "stage1_report.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "reports")
    args = parser.parse_args()
    summary = run(args.output)
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0 if summary["verdict"] == "GO" else 1


if __name__ == "__main__":
    raise SystemExit(main())
