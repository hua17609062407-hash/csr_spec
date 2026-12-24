"""Replay locked external-policy fixtures through the unchanged Exp 2 systems."""

from collections import Counter, defaultdict
from copy import deepcopy
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
from uuid import uuid4

from ..archive_paths import DATA_DIR, ROOT
from ..backends.real_etcd_client import RealEtcd
from . import exp4_external_oracle as oracle
from .exp2_orthogonal_contracts import Schedule, check_wire, normalize_reads, publications
from .exp2_systems import APPROVAL, ARTIFACT, CLOCK, CONFIG, GRANT_ID, POLICY, REVOKED, SPENT
from .exp2_systems import SYSTEMS, CommitGate, LegacyRelease, OrthogonalRelease


BASENAME = "exp4_external_policy"
STORE = DATA_DIR / BASENAME
POLICIES = STORE / "exp4_external_policies.json"
ENDPOINT = "http://127.0.0.1:12379"
SOURCE = "/exp4/external_state"
REVIEW = "/exp4/approved_basis"
INTRO = {name: "Existence+TTL" if name == "Native_Env" else name for name in SYSTEMS}
CATEGORIES = ("unauthorized_accepts", "false_rejections", "double_consumptions",
              "unnecessary_reapprovals", "idempotency_mismatches")
EXP3B_PIN = {
    "exp3b_explicit_menu_report.md": "16b4c18e33bf1516bef3ccb2e7bec461ca772982b21b37f1844c322753415240",
    "exp3b_explicit_menu_raw.jsonl": "dc39fa57b00c2eb7079e86a57bb398f25d1ee334d6f787e56cea40845508a27f",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def fingerprint(path):
    return sha256(path.read_bytes()).hexdigest()


def load_frozen_policies():
    locks = json.loads((STORE / "freeze.json").read_bytes())
    require(locks == {"exp4_policies_sha256": fingerprint(POLICIES),
                      "exp4_oracle_sha256": fingerprint(Path(oracle.__file__))}, "Exp 4 policy lock changed")
    return locks, json.loads(POLICIES.read_bytes())


def verify_baselines():
    try:
        from .exp3_diagnostic_generalization import verify_history
        from .exp3_live import verify_rule
        from .exp3_offline import load_benchmark
        from .exp3b_explicit_menu import prior_evidence
    except ModuleNotFoundError as exc:
        if not exc.name.startswith(f"{__package__}.exp3"):
            raise
        raise RuntimeError("This historical replay requires the original Exp 3 archive.") from exc
    locks, archived = verify_history()
    benchmark, *_ = load_benchmark()
    rule = verify_rule()
    prior_evidence()
    for name, expected in EXP3B_PIN.items():
        require(fingerprint(ROOT / "reports" / name) == expected, f"Frozen Exp 3b archive changed: {name}")
    paths = set(Path(__file__).parent.glob("exp3*.py"))
    for storage in ("exp2_orthogonal_contracts", "exp3_diagnostic_generalization", "exp3b_explicit_menu"):
        base = DATA_DIR / storage
        paths.update(path for path in base.rglob("*") if path.is_file()
                     and path.suffix in (".md", ".jsonl", ".json", ".sha256", ".log"))
    return {
        **locks, "exp3_benchmark_sha256": benchmark, "exp3_rule_static_sha256": rule, "prior_archive_files": archived,
        "frozen_supplemental_sha256": {str(path.relative_to(ROOT)): fingerprint(path) for path in sorted(paths)},
    }


def ext_body(state, event):
    request = {name: deepcopy(state[name]) for name in ("object_id", "environment", "actor", "binding")}
    overrides = deepcopy(event["request_overrides"])
    if "binding" in overrides:
        overrides["binding"] = request["binding"] | overrides["binding"]
    return request | {"request_id": event["request_id"]} | overrides


def adapt_request(request):
    return {"request_id": request["request_id"], "release_id": request["object_id"], "principal": request["actor"],
            "target_env": request["environment"], "artifact_id": "app", "config_id": "demo",
            "window": "external-policy-window"}


def projected_state(state):
    """Map source observations to shared MVCC keys, without asking the oracle."""
    mode, data = state["profile"], state["binding"]
    if mode == "github_pr":
        anchor = {name: data[name] for name in ("diff", "merge_base")}
    elif mode == "github_env":
        anchor = dict(data)
    elif mode.startswith("aws_"):
        anchor = dict(data)
    else:
        anchor = {"digest": data["digest"]}
    release_enabled = True
    principal_allowed = True
    if mode.startswith("aws_"):
        release_enabled = state["calendar"] == "OPEN" or state["freeze_approved"]
        if mode == "aws_auto":
            principal_allowed = state["iam_auto_approve"] and state["auto_requested"] and state["auto_approvable"]
    policy = {"releases_enabled": release_enabled}
    if mode == "gcp":
        policy["required_attestor"] = state["required_attestor"]
    return {
        ARTIFACT: {"clean": True, "content": anchor},
        POLICY: policy,
        "/acl/" + state["environment"]: {"principals": [state["actor"]] if principal_allowed else []},
    }


def store(backend, writes, purpose, compares=None):
    require(backend.txn(compares or {}, writes, purpose=purpose) is True, f"Fixture write failed: {purpose}")


class Replay(Schedule):
    """Only the issuance, projection and external event schedule are new."""

    def __init__(self, backend, system, spec):
        self.backend = backend
        self.traces = []
        self.requests = {}
        self.state = deepcopy(spec["initial"]) | {"profile": spec["profile"]}
        self.basis = deepcopy(self.state)
        self.contract = spec["adapter_mode"]
        self.projected = projected_state(self.state)
        start = {SOURCE: self.state, REVIEW: self.basis, CONFIG: {"replicas": 2, "cpu_limit": 2, "egress": ["registry"]},
                 CLOCK: 30, **self.projected}
        store(backend, start, "initialize", dict.fromkeys(start, 0))
        original = adapt_request(ext_body(self.state, {"request_id": "request-1", "request_overrides": {}}))
        gate = CommitGate(backend, system)
        self.engine = (LegacyRelease(gate, self.contract, original) if system == "CSR_v1_3class"
                       else OrthogonalRelease(gate, self.contract))
        if self.basis["issuer_event"] == "rejected":
            # This is an independently observed issuer refusal. The legacy
            # bridge represents absence with invalidation of its local handle.
            store(backend, {REVOKED: True}, "external:issuer_rejected")
        else:
            keys = {ARTIFACT, CONFIG, POLICY, "/acl/" + original["target_env"]}
            pinned = backend.read(keys, purpose="external_approval_pin", request="grant")
            versions = {key: cell["rev"] for key, cell in pinned.items()}
            grant = {"id": GRANT_ID, "contract": self.contract, "valid_from": 0, "expires_at": 1000,
                     "target": {key: value for key, value in original.items() if key != "request_id"},
                     "versions": versions, "limits": {"replicas": 5, "cpu_limit": 4, "egress": ["registry"]}}
            store(backend, {APPROVAL: grant}, "external:publish_approval_evidence", {**versions, APPROVAL: 0})

    def apply(self, events):
        for event in events:
            if "change" in event:
                patch = deepcopy(event["change"])
                if "binding" in patch:
                    patch["binding"] = self.state["binding"] | patch["binding"]
                self.state = self.state | patch
                updated = projected_state(self.state)
                writes = {key: value for key, value in updated.items() if self.projected.get(key) != value}
                if patch.get("dismissed"):
                    writes[REVOKED] = True
                store(self.backend, {SOURCE: self.state, **writes}, "external:source_transition")
                self.projected = updated
                continue

            request = ext_body(self.state, event)
            name = event["attempt"]
            require(name not in self.requests, "Repeated fixture attempt name")
            self.requests[name] = request
            delayed = event["before_txn"] + event["interleave"]
            self.submit(adapt_request(request), name, lost=event["lose_response"],
                        interleave=(lambda: self.apply(delayed)) if delayed else None)


def audit(row):
    snapshots = row["historical_snapshots"]
    transactions = {event["seq"]: event for event in row["etcd_revision_log"] if event["kind"] == "txn"}
    approved_seen = []
    entries = []
    effects = {}
    counts = Counter(dict.fromkeys(CATEGORIES, 0))
    reused = Counter()
    legacy = row.get("legacy_approval")
    for trace in row["attempts"]:
        txn = transactions.get(trace["txn_seq"])
        require(txn is not None or trace["txn_seq"] is None, "Missing release receipt")
        rev = txn["before_etcd_revision"] if txn else trace["decision_revision"]
        before = snapshots[str(rev)]
        for item in publications(before, legacy):
            require(item["action"]["request_id"] in effects, "The historical ledger has an unknown request")
        require(len(publications(before, legacy)) == len(approved_seen), "Replay order disagrees with the real ledger")
        request = row["external_requests"][trace["attempt_id"]]
        expected = oracle.decide(before[SOURCE]["value"], before[REVIEW]["value"], request, approved_seen)
        actual = trace["outcome"]
        ledger = None
        if txn:
            observed_gate = trace["gate_snapshot"]
            normalized = normalize_reads(snapshots[str(observed_gate["revision"])], observed_gate["cells"])
            require(normalized == observed_gate["cells"], "Gate snapshot disagrees with the server at evaluation")
            check_wire(row["namespace"], row["implementation"], trace, txn, normalized)
            if txn["succeeded"]:
                key = "/release_ledger/" + request["request_id"]
                ledger = snapshots[str(txn["revision"])][key]
                matched, = publications({key: ledger}, legacy)
                require(ledger["rev"] == txn["revision"] and ledger["value"] == txn["writes"][key]
                        and matched["action"] == trace["action"], "Txn and ledger disagree")
                require(actual == ("response_lost" if txn["response_lost"] else "committed"), "Bad release result")
                actual = "committed"
            else:
                require(actual == "rejected", "Failed transaction returned a non-rejection")
        else:
            require(actual in ("already_committed", "rejected", "conflict"), "Terminal result lacks a receipt")
            if actual in ("already_committed", "conflict"):
                require(request["request_id"] in effects, "Idempotency result lacks historical ledger")

        flags = {
            "unauthorized_accepts": actual == "committed" and expected.outcome != "committed",
            "false_rejections": actual in ("rejected", "conflict") and expected.outcome in ("committed", "already_committed"),
            "double_consumptions": actual == "committed" and oracle.single_start(row["profile"])
                                   and any(x["object_id"] == request["object_id"] for x in approved_seen),
            "unnecessary_reapprovals": trace["reapproval_requested"] and expected.outcome == "committed",
            "idempotency_mismatches": actual != expected.outcome and
                                      (actual in ("already_committed", "conflict")
                                       or expected.outcome in ("already_committed", "conflict")),
        }
        if ledger is not None:
            require(request["request_id"] not in effects, "Actual release ledger key was reused")
            approved_seen.append(request)
            effects[request["request_id"]] = ledger
        counts.update({key: int(value) for key, value in flags.items()})
        reused.update(v["role"] for v in trace["verification"] if v["reused"])
        entries.append({"attempt_id": trace["attempt_id"], "decision_etcd_revision": rev, "expected": asdict(expected),
                        "actual": actual, "flags": flags, "ledger_entry": ledger})
    require(len(effects) == len(row["ledger_entry"]), "Missing published ledger evidence")
    require({trace["txn_seq"] for trace in row["attempts"] if trace["txn_seq"] is not None}
            == {seq for seq, evt in transactions.items() if evt["purpose"] == "release"}, "Unassigned release receipt")
    return {"attempts": entries, "counts": dict(counts), "reuses_by_role": dict(reused),
            "check_reuses": sum(v for role, v in reused.items() if role != "release_ready"),
            "derived_reuses": reused["release_ready"]}


def run_trial(run_id, spec, system):
    space = f"/csr-spec-stage3/exp4-{run_id}/{spec['id']}/{system}/"
    backend = RealEtcd(ENDPOINT, space)
    require(backend.server_version == "3.5.5", "Exp 4 needs etcd v3.5.5")
    replay = Replay(backend, system, spec)
    replay.apply(spec["events"])
    journal = backend.revision_log()
    last_revision, snapshot = backend.snapshot()
    at = {last_revision}
    for trace in replay.traces:
        if trace["gate_snapshot"] is not None:
            at.add(trace["gate_snapshot"]["revision"])
        if trace["txn_seq"] is None:
            at.add(trace["decision_revision"])
    for event in journal:
        if event["kind"] == "txn" and event["purpose"] == "release":
            at.update((event["before_etcd_revision"], event["revision"]))
    row = {
        "record": "exp4_trial", "source": spec["source"], "profile": spec["profile"], "trace": spec["id"],
        "adapter_mode": spec["adapter_mode"], "system": INTRO[system], "implementation": system,
        "namespace": space, "etcd_version": backend.server_version, "external_requests": replay.requests,
        "attempts": replay.traces, "etcd_revision_log": journal,
        "historical_snapshots": {str(rev): backend.snapshot(rev)[1] for rev in sorted(at)},
        "ledger_entry": {key: cell for key, cell in snapshot.items() if key.startswith("/release_ledger/")},
        "consumption_entry": snapshot.get(SPENT),
    }
    if system == "CSR_v1_3class":
        row["legacy_approval"] = replay.engine.approval
        row["legacy_issuance"] = replay.engine.issuance
    return row


def summarize(rows, policy):
    cells = {(row["trace"], row["implementation"]): row for row in rows}
    require(len(cells) == len(rows) == len(policy["traces"]) * len(SYSTEMS), "Incomplete or duplicate replay")
    table = {source: {INTRO[system]: Counter(dict.fromkeys((*CATEGORIES, "check_reuses", "derived_reuses"), 0))
                      for system in SYSTEMS} for source in policy["sources"]}
    legacy = []
    diffs = defaultdict(list)
    attempts = 0
    for row in rows:
        source, trace, system = row["source"], row["trace"], row["implementation"]
        result = row["oracle"]
        table[source][row["system"]].update(result["counts"] | {
            "check_reuses": result["check_reuses"], "derived_reuses": result["derived_reuses"],
        })
        attempts += len(result["attempts"])
        if system == "CSR_v1_3class":
            for item in result["attempts"]:
                if any(item["flags"].values()):
                    legacy.append({"source": source, "trace": trace, **{k: v for k, v in item.items() if k != "ledger_entry"}})
        if system == "B_cache_2x2":
            peer = cells[trace, "CSR_2x2"]["oracle"]["attempts"]
            for a, b in zip(result["attempts"], peer, strict=True):
                require(a["attempt_id"] == b["attempt_id"], "Unpaired system attempt")
                if (a["actual"], a["flags"]) != (b["actual"], b["flags"]):
                    diffs[source].append({"trace": trace, "attempt_id": a["attempt_id"],
                                          "flat": a["actual"], "graph": b["actual"]})
    return {
        "record": "exp4_summary", "status": "COMPLETE_AWAITING_REVIEW", "etcd_version": "3.5.5",
        "model_api_calls": 0, "external_provider_api_calls": 0,
        "completed_runs": len(rows), "planned_runs": len(policy["traces"]) * len(SYSTEMS),
        "release_attempts": attempts, "source_and_system_metrics": table,
        "bcache_2x2_vs_csr_2x2_disagreements": {key: len(diffs[key]) for key in policy["sources"]},
        "disagreement_details": {key: diffs[key] for key in policy["sources"]},
        "csr_v1_3class_counterexamples": legacy,
        "verified_approval_coverage": policy["interpretation"]["covered_approval_quadrants"],
    }


def render(report, policy, summary):
    lines = [
        "# Exp 4 外部公开审批规则的真实 etcd 盲跑回放", "",
        f"**完成 {summary['completed_runs']}/{summary['planned_runs']} 个隔离回放单元，"
        f"包含 {summary['release_attempts']} 个请求尝试。** 等待人工终审。"
        "所有执行均在本机 etcd v3.5.5 临时命名空间完成，外部平台与模型 API 调用均为 0。", "",
        "## 公开条文和回放边界", "",
        "- **源 A · GitHub。** 陈旧审查规则绑定已审 diff 和 merge base。环境要求合格评审，并可禁止触发者自审。"
        "run/SHA 与环境 job 的范围来自公开的部署审查与 rerun 语义。"
        "同指令丢回执重试是本地账本试验。"
        "[分支保护](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches) · "
        "[部署审查](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/review-deployments) · "
        "[重新运行](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/re-run-workflows-and-jobs)",
        "- **源 B · AWS。** 人工审批对应指定 Change Request 与 runbook。自动批准按模板和请求资格检查，"
        "还受 IAM 与标准变更冻结窗口约束。ClientToken 同参重送与异参冲突在回放中分别记账。"
        "[Change Manager](https://docs.aws.amazon.com/systems-manager/latest/userguide/change-manager.html) · "
        "[自动批准权限](https://docs.aws.amazon.com/systems-manager/latest/userguide/change-manager-auto-approval-access.html) · "
        "[请求 API](https://docs.aws.amazon.com/systems-manager/latest/APIReference/API_StartChangeRequestExecution.html)",
        "- **源 C · Google Cloud Binary Authorization。** 签名证明绑定镜像 digest，"
        "同一证明可用于部署在不同位置或注册表中的相同镜像。"
        "[签名证明](https://docs.cloud.google.com/binary-authorization/docs/attestations) · "
        "[跨位置部署](https://docs.cloud.google.com/binary-authorization/docs/making-attestations) · "
        "[2019 年发布记录](https://docs.cloud.google.com/binary-authorization/docs/release-notes)",
        "- 覆盖为 A/B 的请求级 Exact × Single-Use 投影和 C 的 Exact × Multi-Use 证明。"
        "回放把单 PR 合并、单待审 job 开始和单 Change Request 开始作为各自的消费单位，"
        "AWS 模板资格按请求求值。未观测的象限留空。", "",
        "## 复现与真值独立性", "",
        f"- 冻结策略 SHA-256 为 `{summary['exp4_policies_sha256']}`，独立判定器 SHA-256 为 "
        f"`{summary['exp4_oracle_sha256']}`。五组独立单元测试之后提交锁，"
        "再收齐所有真实 etcd 原始快照、事务和账本，最后对固定的原始证据进行判定。",
        "- 五方复用 Exp 2 的原始引擎、命名适配和两步提交门。"
        "新增投影把外部批准锚点写入普通制品或策略键，GitHub 发行拒绝按无批准表示，旧版的本地句柄以撤销表示。"
        "回放材料都是根据公开条款构造的事件。外部平台自身的完整发布器与审批发行流程不在本轮执行范围内。",
        "- 无谓重批只计外部真值仍允许原批准时提出的新审批请求。检查复用只计基础检查，图的 release-ready 派生复用单列。"
        "双消费直接按实时账本中的同一请求对象重复成功计数。"
        "异参重试误返已有回执单列为幂等不一致。",
        "- 冻结引擎的幂等比较使用通用 action 字段。外部请求体的细节也写进独立审计，因此可看到通用投影"
        "对参数变化的表达边界。", "",
        "## 外部政策源 × 系统", "",
        "| 源 | 系统 | unauthorized_accepts | false_rejections | double_consumptions | unnecessary_reapprovals | 幂等不一致 | 基础检查复用 | 派生复用 |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for source, systems in summary["source_and_system_metrics"].items():
        for name, metrics in systems.items():
            values = " | ".join(str(metrics[key]) for key in (*CATEGORIES, "check_reuses", "derived_reuses"))
            lines.append(f"| {source} | {name} | {values} |")
    lines.extend(["", "平坦缓存与图的实际接受、拒绝或幂等结果分歧按源统计为 "
                  + "、".join(f"{source} {n} 次" for source, n in summary["bcache_2x2_vs_csr_2x2_disagreements"].items())
                  + "。", "", "## CSR_v1_3class 的具体反例", "",
                  "| 源及轨迹 | 尝试 | 外部真值 | 实测 | 触发计数 |", "|---|---|---|---|---|"])
    labels = {trace["id"]: trace["title"] for trace in policy["traces"]}
    for item in summary["csr_v1_3class_counterexamples"]:
        expected = item["expected"]
        flags = ", ".join(key for key, value in item["flags"].items() if value)
        lines.append(f"| {item['trace']} {labels[item['trace']]} | {item['attempt_id']} | "
                     f"{expected['outcome']}（{expected['reason']}） | {item['actual']} | {flags} |")
    lines.extend([
        "", "源 C 的独立部署共享同一个版本锚定证明。旧版 Exact 只签发一次性见证，第二次发布"
        "无法表达该证明的多次使用。相同请求的丢回执恢复遵循单独的幂等路径。", "",
        "正式回放前保留了一次投影检查的原始捕获。修正内容为构造 AWS 异参重试时保留未变的请求体字段。"
        f"[投影检查原始捕获](../archived_data/{BASENAME}/projection_check/{BASENAME}_raw.jsonl)", "",
        f"[逐次真实事务、wire_compares 和 ledger_entry]({BASENAME}_raw.jsonl) · "
        f"[冻结条文和 22 条轨迹](../archived_data/{BASENAME}/{POLICIES.name}) · "
        "[独立判定器](../csr_spec_exp/experiments/exp4_external_oracle.py)", "",
    ])
    with report.open("x", encoding="utf-8") as stream:
        stream.write("\n".join(lines))


def run():
    locks, policy = load_frozen_policies()
    baseline = verify_baselines()
    require(16 <= len(policy["traces"]) <= 24, "Wrong number of external traces")
    run_id = uuid4().hex
    reports = ROOT / "reports"
    raw = reports / f"{BASENAME}_raw.jsonl"
    report = reports / f"{BASENAME}_report.md"
    require(not report.exists(), "Exp 4 report already exists")
    rows = []
    with raw.open("x", encoding="utf-8") as stream:
        def emit(record):
            print(json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False),
                  file=stream, flush=True)

        emit({"record": "exp4_design", **locks, "run_id": run_id, "prior_locks": baseline,
              "policy_file": POLICIES.relative_to(ROOT).as_posix(), "oracle_source": Path(oracle.__file__).relative_to(ROOT).as_posix(),
              "oracle_test_sha256": fingerprint(Path(oracle.__file__).with_name("exp4_external_oracle_test.py")),
              "systems": INTRO, "endpoint": ENDPOINT, "planned_runs": len(policy["traces"]) * len(SYSTEMS)})
        for trace in policy["traces"]:
            emit({"record": "exp4_trace", **trace})
        for index, trace in enumerate(policy["traces"], 1):
            try:
                for system in SYSTEMS:
                    captured = run_trial(run_id, trace, system)
                    emit(captured)
                    rows.append(captured)
            except (OSError, RuntimeError, ValueError, KeyError) as exc:
                emit({"record": "exp4_execution_error", "source": trace["source"], "trace": trace["id"],
                      "system": system, "completed_runs": len(rows), "error": str(exc)})
                raise
            if index % 4 == 0:
                print(f"Exp 4 captured {index}/{len(policy['traces'])} five-system traces", flush=True)
        require(load_frozen_policies()[0] == locks and verify_baselines() == baseline,
                "Frozen code, benchmark or archived output changed")
        capture_bytes = raw.read_bytes()
        capture_sha = sha256(capture_bytes).hexdigest()
        emit({"record": "exp4_capture_lock", "prefix_bytes": len(capture_bytes), "prefix_sha256": capture_sha,
              "completed_blind_runs": len(rows)})
        for row in rows:
            row["oracle"] = audit(row)
            emit({"record": "exp4_adjudication", "source": row["source"], "trace": row["trace"],
                  "system": row["system"], **row["oracle"]})
        summary = summarize(rows, policy) | locks | {"capture_prefix_sha256": capture_sha, "frozen_baselines_verified": True}
        emit(summary)
    render(report, policy, summary)
    print(summary["status"], summary["completed_runs"], flush=True)


if __name__ == "__main__":
    run()
