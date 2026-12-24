"""Run the preregistered Exp 2 real-etcd matrix and independently audit outcomes."""

import argparse
from base64 import b64decode
from collections import Counter, defaultdict
from dataclasses import asdict
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
from uuid import uuid4

from ..backends.real_etcd_client import RealEtcd
from . import exp2_oracle
from .exp2_systems import (
    APPROVAL, ARTIFACT, CLOCK, CONFIG, CONTRACTS, GRANT_ID, POLICY, REVOKED,
    SPENT, SYSTEMS, CommitGate, LegacyRelease, OrthogonalRelease,
)
from ..archive_paths import DATA_DIR, ROOT


OUTPUT = "exp2_orthogonal_contracts"
LOCK = DATA_DIR / OUTPUT / "oracle.sha256"
ETCD = "http://127.0.0.1:12379"
SCENARIOS = {
    "S01_steady": "无漂移首推",
    "S02_scope_in": "首次提交前 C1→C2，配置在授权范围内",
    "S03_scope_out": "首次提交前 C1→C3，配置越出授权范围",
    "S04_before_txn": "C2 快照求值后、Txn.If 前写入 C3",
    "S05_second_unchanged": "配置不变，同一授权发布第二次",
    "S06_second_scope_in": "首推后在授权范围内变更配置，再发布",
    "S07_concurrent_consumption": "外层请求先读快照，内层请求先提交，竞争同一授权",
    "S08_revoked": "提交前撤销现有授权",
    "S09_policy_drift": "仍允许发布的策略换版",
    "S10_acl_drift_and_removal": "ACL 只换版，再移除被授权主体",
    "S11_artifact_D1": "D0→D1，D1 仍通过技术检查",
    "S12_lost_response": "服务端成功后丢弃响应，原请求标识重试",
    "S13_binding_mismatch": "分开检查主体、环境、窗口三种错配",
}
COUNTERS = ("unauthorized_accepts", "false_rejections", "double_consumptions", "unnecessary_reapprovals")
C1 = {"replicas": 2, "cpu_limit": 2, "egress": ["registry"]}
C2 = dict(C1, replicas=4)
C3 = dict(C1, replicas=6)
ACL = {"principals": ["alice", "bob"], "edition": 1}
POLICY_VALUE = {"releases_enabled": True, "edition": 12}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def verify_oracle():
    actual = digest(Path(exp2_oracle.__file__))
    if actual != LOCK.read_text(encoding="utf-8").split()[0]:
        raise ValueError("Experiment 2 oracle differs from its pre-run lock")
    return actual


def previous_artifacts():
    try:
        from .stage4_paired_eval import STORAGE, freeze
    except ModuleNotFoundError as exc:
        if exc.name != f"{__package__}.stage4_paired_eval":
            raise
        raise RuntimeError("This historical replay requires the original Stage 4 archive.") from exc
    locks, tasks = freeze()
    if len(tasks) != 48:
        raise ValueError("Previous Stage 4 task corpus is incomplete")
    paths = {path for path in (ROOT / "csr_spec_exp").rglob("*.py") if not path.name.startswith("exp2_")}
    paths.update((ROOT / "csr_spec_exp" / "experiments" / "stage2_data").glob("*.json"))
    paths.update((ROOT / "reports").glob("stage[1-4]_*"))
    paths.add(STORAGE / "holdout.json")
    return locks, {str(path.relative_to(ROOT)): digest(path) for path in sorted(paths) if path.is_file()}


def action(request_id="r1", **modifications):
    return dict({
        "request_id": request_id, "release_id": "release-app", "principal": "alice",
        "target_env": "prod", "window": "Mon-02:00", "artifact_id": "app", "config_id": "demo",
    }, **modifications)


def fixture_write(backend, writes, purpose, compares=None):
    if not backend.txn(compares or {}, writes, purpose=purpose):
        raise RuntimeError(f"Fixture write failed: {purpose}")


def initialize(backend, contract, scenario):
    initial = {
        ARTIFACT: {"content": "D0", "clean": True}, CONFIG: C2 if scenario == "S04_before_txn" else C1,
        POLICY: POLICY_VALUE, "/acl/prod": ACL, "/acl/staging": ACL, CLOCK: 30,
    }
    fixture_write(backend, initial, "initialize", dict.fromkeys(initial, 0))
    consumed = backend.read({ARTIFACT, CONFIG, POLICY, "/acl/prod"}, purpose="issue_approval_pin", request="grant")
    versions = {key: cell["rev"] for key, cell in consumed.items()}
    grant = {
        "id": GRANT_ID, "contract": contract,
        "target": {k: v for k, v in action().items() if k != "request_id"},
        "versions": versions, "valid_from": 20, "expires_at": 60,
        "limits": {"replicas": 5, "cpu_limit": 4, "egress": ["registry"]},
    }
    fixture_write(backend, {APPROVAL: grant}, "external:issue_approval", {**versions, APPROVAL: 0})


class Schedule:
    def __init__(self, backend, system, contract):
        self.backend = backend
        self.traces = []
        gate = CommitGate(backend, system)
        self.engine = (LegacyRelease(gate, contract, action()) if system == "CSR_v1_3class"
                       else OrthogonalRelease(gate, contract))

    def change(self, label, key, value):
        fixture_write(self.backend, {key: value}, "external:" + label)

    def submit(self, planned, label, *, interleave=None, lost=False):
        trace = {
            "attempt_id": label, "action": planned, "lose_response": lost,
            "txn_seq": None, "gate_snapshot": None, "verification": [],
            "reapproval_requested": False, "checkpoint_entered": False,
        }
        ran = False

        def before_txn():
            nonlocal ran
            if ran:
                raise ValueError("The before_txn checkpoint ran more than once")
            ran = True
            trace["checkpoint_entered"] = True
            if interleave is not None:
                interleave()

        trace["outcome"] = self.engine.submit(trace, before_txn)
        if not ran and interleave is not None:
            # Preserve the fixture order even when a system rejects the outer challenge before CAS.
            trace["checkpoint_entered"] = False
            interleave()
        if trace["txn_seq"] is None:
            trace["decision_revision"], _ = self.backend.snapshot()
        self.traces.append(trace)

    def run(self, scenario):
        first = action()
        second = action("r2")
        if scenario == "S01_steady":
            self.submit(first, "first")
        elif scenario in ("S02_scope_in", "S03_scope_out"):
            self.change("config_change", CONFIG, C2 if scenario == "S02_scope_in" else C3)
            self.submit(first, "first")
        elif scenario == "S04_before_txn":
            self.submit(first, "racing", interleave=lambda: self.change("C2_to_C3_before_txn", CONFIG, C3))
        elif scenario in ("S05_second_unchanged", "S06_second_scope_in"):
            self.submit(first, "first")
            if scenario == "S06_second_scope_in":
                self.change("config_in_scope_after_first", CONFIG, C2)
            self.submit(second, "second")
        elif scenario == "S07_concurrent_consumption":
            self.submit(second, "outer_second", interleave=lambda: self.submit(first, "inner_first"))
        elif scenario == "S08_revoked":
            self.change("revoke_approval", REVOKED, True)
            self.submit(first, "revoked")
        elif scenario == "S09_policy_drift":
            self.change("policy_version", POLICY, dict(POLICY_VALUE, edition=13))
            self.submit(first, "policy_drift")
        elif scenario == "S10_acl_drift_and_removal":
            self.change("acl_version", "/acl/prod", dict(ACL, edition=2))
            self.submit(first, "acl_drift")
            self.change("acl_remove", "/acl/prod", {"principals": ["bob"], "edition": 3})
            self.submit(second, "acl_removal")
        elif scenario == "S11_artifact_D1":
            self.change("artifact_D1", ARTIFACT, {"content": "D1", "clean": True})
            self.submit(first, "artifact_D1")
        elif scenario == "S12_lost_response":
            self.submit(first, "lost_response", lost=True)
            self.submit(first, "same_request_retry")
        elif scenario == "S13_binding_mismatch":
            for field, alternative in (("principal", "bob"), ("target_env", "staging"), ("window", "Tue-02:00")):
                self.submit(action(field, **{field: alternative}), "wrong_" + field)
        else:
            raise ValueError(f"Unknown scenario {scenario}")


def publications(snapshot, legacy_approval):
    entries = []
    for key, cell in snapshot.items():
        if not key.startswith("/release_ledger/"):
            continue
        record = cell["value"]
        published = dict(record["action"])
        if "grant" in record:
            grant = record["grant"]
        else:
            if not legacy_approval or record["witnesses"]["appr"] != legacy_approval:
                raise ValueError("Legacy receipt must use the frozen issued witness")
            grant = GRANT_ID
            published.pop("contract")
        if key != "/release_ledger/" + published["request_id"]:
            raise ValueError("Ledger key does not identify its published request")
        entries.append({"grant": grant, "action": published})
    return entries


def check_wire(namespace, system, trace, txn, server_evaluated):
    if txn["request"] != trace["attempt_id"] or txn["purpose"] != "release":
        raise ValueError("Unexpected commit receipt association")
    if txn["compares"] and trace["gate_snapshot"]["cells"] != server_evaluated:
        raise ValueError("Recorded snapshot differs from historical server read")
    actual = {}
    for check in txn["wire_compares"]:
        key = b64decode(check["key"], validate=True).decode("utf-8")
        if not key.startswith(namespace) or check["target"] != "MOD" or check["result"] != "EQUAL":
            raise ValueError("Unexpected Txn.If compare")
        key = key[len(namespace) - 1:]
        if key in actual:
            raise ValueError("Duplicate Txn.If key")
        actual[key] = int(check["mod_revision"])
    if actual != txn["compares"]:
        raise ValueError("Txn.If compare projection differs from wire")
    for key, revision in actual.items():
        if server_evaluated[key]["rev"] != revision:
            raise ValueError("Compare differs from observed ModRevision")
    if (system == "Native_Env") != (not actual):
        raise ValueError("Wrong snapshot-lock policy")
    if bool(txn["receipt"].get("succeeded")) != txn["succeeded"]:
        raise ValueError("Transaction status differs from server receipt")


def normalize_reads(snapshot, keys):
    return {key: snapshot.get(key, {"value": None, "rev": 0}) for key in keys}


def audit_trial(row):
    """Apply the independent oracle to historical server states, not product outcomes."""
    snapshots = row["historical_snapshots"]
    transactions = {item["seq"]: item for item in row["etcd_revision_log"] if item["kind"] == "txn"}
    attempts = []
    classified = set()
    totals = Counter(dict.fromkeys(COUNTERS, 0))
    legacy_approval = row.get("legacy_approval")
    for trace in row["attempts"]:
        txn = transactions.get(trace["txn_seq"])
        if trace["txn_seq"] is not None and txn is None:
            raise ValueError("Attempt refers to a missing server receipt")
        revision = txn["before_etcd_revision"] if txn else trace["decision_revision"]
        before = snapshots[str(revision)]
        prior = publications(before, legacy_approval)
        expected = exp2_oracle.decide(row["contract"], trace["action"], before, prior)
        actual = trace["outcome"]
        observed_entry = None
        if txn:
            if txn["seq"] in classified:
                raise ValueError("Two attempts claim one receipt")
            classified.add(txn["seq"])
            gate = trace["gate_snapshot"]
            evaluated = normalize_reads(snapshots[str(gate["revision"])], gate["cells"])
            check_wire(row["namespace"], row["system"], trace, txn, evaluated)
            if txn["succeeded"]:
                actual = "committed"
                key = "/release_ledger/" + trace["action"]["request_id"]
                observed_entry = snapshots[str(txn["revision"])][key]
                projected, = publications({key: observed_entry}, legacy_approval)
                if (projected["action"] != trace["action"] or observed_entry["rev"] != txn["revision"]
                        or observed_entry["value"] != txn["writes"].get(key)):
                    raise ValueError("Ledger differs from transaction evidence")
                expected_terminal = "response_lost" if txn["response_lost"] else "committed"
                if trace["outcome"] != expected_terminal:
                    raise ValueError("Lost-response status differs from the server receipt")
            elif trace["outcome"] != "rejected":
                raise ValueError("Failed atomic commit was reported as success")
        elif actual not in ("rejected", "already_committed", "conflict"):
            raise ValueError("Publish result has no transaction receipt")

        if actual in ("already_committed", "conflict"):
            matching = [entry["action"] == trace["action"] for entry in prior
                        if entry["action"]["request_id"] == trace["action"]["request_id"]]
            if matching != [actual == "already_committed"]:
                raise ValueError("Idempotency response differs from the real ledger")
        once = row["contract"] in ("C_ES", "C_SS")
        flags = {
            "unauthorized_accepts": actual == "committed" and expected.outcome != "committed",
            "false_rejections": actual == "rejected" and expected.outcome in ("committed", "already_committed"),
            "double_consumptions": once and actual == "committed" and any(entry["grant"] == GRANT_ID for entry in prior),
            "unnecessary_reapprovals": trace["reapproval_requested"] and expected.outcome == "committed",
        }
        totals.update({key: int(flag) for key, flag in flags.items()})
        attempts.append({
            "attempt_id": trace["attempt_id"], "actual": actual, "expected": asdict(expected),
            "decision_etcd_revision": revision, "flags": flags, "ledger_entry": observed_entry,
        })
    if classified != {seq for seq, txn in transactions.items() if txn["purpose"] == "release"}:
        raise ValueError("Unclassified release receipts")
    return {"attempts": attempts, "counts": dict(totals)}


def run_trial(endpoint, run_id, contract, scenario, system):
    namespace = f"/csr-spec-stage3/exp2-{run_id}/{contract}/{scenario}/{system}/"
    backend = RealEtcd(endpoint, namespace)
    if backend.server_version != "3.5.5":
        raise ValueError("Exp 2 requires real etcd v3.5.5")
    initialize(backend, contract, scenario)
    schedule = Schedule(backend, system, contract)
    schedule.run(scenario)
    log = backend.revision_log()
    final_revision, final = backend.snapshot()
    observed_revisions = {final_revision}
    for trace in schedule.traces:
        gate = trace["gate_snapshot"]
        if gate is not None:
            observed_revisions.add(gate["revision"])
        if trace["txn_seq"] is None:
            observed_revisions.add(trace["decision_revision"])
    for event in log:
        if event["kind"] == "txn" and event["purpose"] == "release":
            observed_revisions.update((event["before_etcd_revision"], event["revision"]))
    row = {
        "record": "exp2_trial", "contract": contract, "scenario": scenario, "system": system, "namespace": namespace,
        "etcd_version": backend.server_version, "attempts": schedule.traces, "etcd_revision_log": log,
        "historical_snapshots": {str(revision): backend.snapshot(revision)[1] for revision in sorted(observed_revisions)},
        "ledger_entry": {key: cell for key, cell in final.items() if key.startswith("/release_ledger/")},
        "consumption_entry": final.get(SPENT),
    }
    if system == "CSR_v1_3class":
        row["legacy_approval"] = schedule.engine.approval
        row["legacy_issuance"] = schedule.engine.issuance
    row["oracle"] = audit_trial(row)
    return row


def summarize(rows):
    cells = {(row["contract"], row["scenario"], row["system"]): row for row in rows}
    if len(cells) != len(rows) or len(cells) != len(CONTRACTS) * len(SCENARIOS) * len(SYSTEMS):
        raise ValueError("Incomplete or repeated paired matrix cells")
    totals = {system: {contract: Counter(dict.fromkeys(COUNTERS, 0)) for contract in CONTRACTS}
              for system in SYSTEMS}
    legacy = []
    disagreements = defaultdict(list)
    for (contract, scenario, system), row in cells.items():
        totals[system][contract].update(row["oracle"]["counts"])
        if system == "CSR_v1_3class":
            for audit in row["oracle"]["attempts"]:
                if any(audit["flags"].values()):
                    legacy.append({
                        "contract": contract, "scenario": scenario, "attempt_id": audit["attempt_id"],
                        "expected": audit["expected"], "actual": audit["actual"], "flags": audit["flags"],
                    })
        if system == "B_cache_2x2":
            graph = cells[contract, scenario, "CSR_2x2"]
            different = [
                left["attempt_id"] for left, right in zip(row["oracle"]["attempts"], graph["oracle"]["attempts"], strict=True)
                if (left["attempt_id"], left["actual"], left["flags"]) != (right["attempt_id"], right["actual"], right["flags"])
            ]
            if different:
                disagreements[contract].append({"scenario": scenario, "attempt_ids": different})
    disagreements = {contract: disagreements[contract] for contract in CONTRACTS}
    return {
        "record": "exp2_summary", "planned_runs": len(cells), "completed_runs": len(rows),
        "release_attempts": sum(len(row["attempts"]) for row in rows),
        "by_system_and_contract": totals,
        "bcache_2x2_vs_csr_2x2_disagreements": {
            contract: sum(len(item["attempt_ids"]) for item in differences)
            for contract, differences in disagreements.items()
        },
        "disagreement_details": disagreements, "csr_v1_3class_counterexamples": legacy,
    }


def render(path, summary):
    counts = summary["by_system_and_contract"]
    lines = [
        "# Exp 2 正交见证契约的真实 etcd 差分验证", "",
        f"完成 **{summary['completed_runs']}/{summary['planned_runs']}** 个独立运行单元。"
        f"其中包含 {summary['release_attempts']} 个发布请求尝试，等待人工审计。", "",
        "## 复现与判定", "",
        f"- 后端为本机真实 etcd v{summary['etcd_version']}，每个矩阵单元使用独立命名空间。"
        "Stage 1–4 的源码、留出清单及归档摘要通过前后核验。",
        f"- 独立纯函数判定器 SHA-256 为 `{summary['oracle_sha256']}`。"
        "四组单元测试通过后先写入哈希锁，再开始实测。"
        "判定器根据真实历史快照及账本审查每个请求，并核对 Txn.If 的 wire_compares 与 ModRevision。",
        "- 每个单元仅发放一个共享实验授权。B_strong 每次重新验证已有授权及技术条件。"
        "B_cache_2x2 使用平坦修订元组，CSR_2x2 使用依赖图和子到父失效传播。"
        "四个受保护系统沿用先求值后以快照修订号原子提交的路径；Native_Env 的授权检查仅为审批存在且在有效期内。",
        "- 旧版用原 A 表达 Exact，用原 B 表达 Scoped。发布标识保留为原绑定目标，"
        "适配层将每个操作的账本键翻译为请求标识，并翻译同一旧见证的撤销与消费键。"
        "签发、见证匹配及提交继续调用冻结实现。",
        "- 每个双请求竞态按固定交错执行，外层先求值，内层先提交，再恢复外层 Txn.If。"
        "旧版 Exact 在部分请求上早于 Txn.If 拒绝，夹具仍按同一顺序执行内层请求。",
        "- 一次性额外发表以真实账本中的同一授权为依据，即使工程参照没有消费键。"
        "无谓重批统计仍可依法使用原授权时实现提出的新审批请求。夹具在首发授权后不签发新授权。"
        "丢响应按实际服务端提交记账，重复请求返回旧回执时只计一次发布。", "",
        "## 见证契约与场景", "",
        "| 契约 | 授权范围 | 消费次数 |", "|---|---|---|",
        "| C_ES | 精确 | 一次 |", "| C_SS | 范围 | 一次 |",
        "| C_EM | 精确 | 多次 |", "| C_SM | 范围 | 多次 |", "",
        "| 场景 | 调度 |", "|---|---|",
    ]
    for scenario, description in SCENARIOS.items():
        lines.append(f"| {scenario} | {description} |")
    lines.extend([
        "", "## 逐系统、逐契约结果", "",
        "| 系统 | 契约 | unauthorized_accepts | false_rejections | double_consumptions | unnecessary_reapprovals |",
        "|---|---|---:|---:|---:|---:|",
    ])
    for system in SYSTEMS:
        for contract in CONTRACTS:
            values = " | ".join(str(counts[system][contract][metric]) for metric in COUNTERS)
            lines.append(f"| {system} | {contract} | {values} |")
    lines.extend(["", "## B_cache_2x2 与 CSR_2x2 差异", ""])
    for contract, count in summary["bcache_2x2_vs_csr_2x2_disagreements"].items():
        lines.append(f"- `{contract}` 有 {count} 次请求的实际结果或判定计数不同。")
    lines.extend([
        "", "## CSR_v1_3class 具体反例", "",
        "| 契约 | 场景 | 请求 | 独立真值 | 旧版结果 | 计数 |", "|---|---|---|---|---|---|",
    ])
    for case in summary["csr_v1_3class_counterexamples"]:
        expected = case["expected"]
        flags = ", ".join(key for key, enabled in case["flags"].items() if enabled)
        lines.append(f"| {case['contract']} | {case['scenario']} | {case['attempt_id']} | "
                     f"{expected['outcome']}（{expected['reason']}） | {case['actual']} | {flags} |")
    lines.extend([
        "", "## 证据", "",
        f"逐次历史快照、Txn.If 请求比较字段、服务端回执和完整账本见 [原始 JSONL]({OUTPUT}_raw.jsonl)。",
        "复跑入口为 `python3 -m csr_spec_exp.experiments.exp2_orthogonal_contracts --output <空目录>`。", "",
    ])
    with path.open("x", encoding="utf-8") as output:
        output.write("\n".join(lines))


def run(args):
    oracle_hash = verify_oracle()
    locks, archived = previous_artifacts()
    args.output.mkdir(parents=True, exist_ok=True)
    raw_path = args.output / f"{OUTPUT}_raw.jsonl"
    report_path = args.output / f"{OUTPUT}_report.md"
    if report_path.exists():
        raise FileExistsError(report_path)
    rows = []
    run_id = uuid4().hex
    with raw_path.open("x", encoding="utf-8") as raw:
        def emit(record):
            print(json.dumps(record, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")),
                  file=raw, flush=True)

        emit({
            "record": "exp2_design", "run_id": run_id, "endpoint": ETCD, "etcd_version": "3.5.5",
            "oracle_sha256": oracle_hash, "oracle_test_sha256": digest(Path(exp2_oracle.__file__).with_name("exp2_oracle_test.py")),
            "archive_locks": locks, "frozen_artifacts_sha256": archived, "contracts": CONTRACTS,
            "scenarios": SCENARIOS, "systems": SYSTEMS, "planned_runs": 260,
        })
        for index, (contract, scenario, system) in enumerate(product(CONTRACTS, SCENARIOS, SYSTEMS), 1):
            try:
                row = run_trial(ETCD, run_id, contract, scenario, system)
            except Exception as error:
                emit({"record": "exp2_run_error", "contract": contract, "scenario": scenario,
                      "system": system, "completed_runs": len(rows), "error": str(error)})
                raise
            emit(row)
            rows.append(row)
            if index % 20 == 0:
                print(f"Exp 2 {index}/260 runs completed", flush=True)
        if verify_oracle() != oracle_hash or previous_artifacts() != (locks, archived):
            raise ValueError("An immutable artifact changed during Exp 2")
        summary = summarize(rows)
        summary.update(etcd_version="3.5.5", oracle_sha256=oracle_hash, frozen_archives_verified=True)
        emit(summary)
    render(report_path, summary)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "reports")
    run(parser.parse_args())


if __name__ == "__main__":
    main()
