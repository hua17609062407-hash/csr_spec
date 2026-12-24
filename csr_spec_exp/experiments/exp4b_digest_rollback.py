"""Replay one D0 -> D1 -> D0 trajectory and audit it with frozen Exp 4 code."""

from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from uuid import uuid4

from ..backends.real_etcd_client import RealEtcd
from .exp2_systems import APPROVAL, ARTIFACT, CLOCK, CONFIG, GRANT_ID, POLICY, REVOKED, SPENT
from .exp2_systems import SYSTEMS, CommitGate, LegacyRelease, OrthogonalRelease
from ..archive_paths import recorded_path
from .exp4_external_policy import ENDPOINT, INTRO, REVIEW, ROOT, SOURCE, Replay, adapt_request
from .exp4_external_policy import audit, ext_body, fingerprint, load_frozen_policies, projected_state, require
from .exp4_external_policy import store, verify_baselines


BASENAME = "exp4b_digest_rollback"
TRACE = "C06_digest_rollback_D0_D1_D0"
DIGESTS = tuple("sha256:" + sha256(label.encode()).hexdigest() for label in ("Exp 4b D0", "Exp 4b D1"))
ATTEMPTS = (("first_D0", "r1"), ("rollback_D0", "r2"))
FROZEN = {
    "exp4_policies_sha256": "4296b28cb998f3df064c74f740dc6979ac9364c0a0980e1606433049ccdfa949",
    "exp4_oracle_sha256": "3061f1c3fc9268c86080de49d1614e007ca013fc736cbfef5603268eedce1ac6",
}
ARCHIVES = {
    "reports/exp4_external_policy_report.md": "825431a74144e0a098bbe4d1f838af751bb78a39ddf950805363e48cffb60e8c",
    "reports/exp4_external_policy_raw.jsonl": "843a595b917b80ed22f487f585a86069d462d89734e98d9a1989d33255cc1d07",
    "csr_spec_exp/experiments/exp4_external_policy.py": "0ebc18ddf7c83dd80909ee2bdc1d24d8915d9ff939d8400eb55ace38deaf52ef",
    "csr_spec_exp/experiments/exp4_external_oracle_test.py": "5ac869a0f4426e9530ee79331302ea37f1b08135295886f10f3570f5ad71b220",
    "archived_data/exp4_external_policy/freeze.json": "6a6fc00bbbca813ecfbee1aac59e7273b6fdc6386b602171f3c5d38d6fd4f0c9",
    "archived_data/exp4_external_policy/projection_check/exp4_external_policy_raw.jsonl":
        "3da29d09b1fc61ffb0bf8f960ea576efc6652ded287291b3ebfd413f82918511",
    "archived_data/exp4_external_policy/projection_check/exp4_external_policy_report.md":
        "9b82a5a5a9c8411ab81517381967abde81597fa2828a307e0b8a671b9cdf4e85",
}


def frozen_inputs():
    locks, policy = load_frozen_policies()
    require(locks == FROZEN and len(policy["traces"]) == 22, "Original Exp 4 input differs")
    for path, expected in ARCHIVES.items():
        require(fingerprint(recorded_path(path)) == expected, f"Frozen Exp 4 file changed: {path}")
    with (ROOT / "reports/exp4_external_policy_raw.jsonl").open(encoding="utf-8") as stream:
        prior = json.loads(next(stream))["prior_locks"]
    require(verify_baselines() == prior, "A pre-Exp 4 baseline differs from the original archive")
    return policy, prior


def fixture(policy):
    source, = (trace for trace in policy["traces"] if trace["id"] == "C01")
    spec = deepcopy(source)
    spec.update(id=TRACE, title="D0 → D1 → D0 后独立请求再次部署 D0")
    spec["initial"]["binding"]["digest"] = DIGESTS[0]
    first, second = (
        {"attempt": name, "request_id": request_id, "request_overrides": {},
         "before_txn": [], "interleave": [], "lose_response": False}
        for name, request_id in ATTEMPTS
    )
    spec["events"] = [
        first, {"change": {"binding": {"digest": DIGESTS[1]}}},
        {"change": {"binding": {"digest": DIGESTS[0]}}}, second,
    ]
    return spec


class DigestRollbackReplay(Replay):
    """Use the frozen event projection and submit path with a fixture-issued r1."""

    def __init__(self, backend, system, spec):
        self.backend = backend
        self.traces = []
        self.requests = {}
        self.state = deepcopy(spec["initial"]) | {"profile": spec["profile"]}
        self.basis = deepcopy(self.state)
        self.contract = spec["adapter_mode"]
        self.projected = projected_state(self.state)
        initial = {
            SOURCE: self.state, REVIEW: self.basis, CONFIG: {"replicas": 2, "cpu_limit": 2, "egress": ["registry"]},
            CLOCK: 30, **self.projected,
        }
        store(backend, initial, "initialize", dict.fromkeys(initial, 0))
        original = adapt_request(ext_body(self.state, spec["events"][0]))
        gate = CommitGate(backend, system)
        self.engine = (LegacyRelease(gate, self.contract, original) if system == "CSR_v1_3class"
                       else OrthogonalRelease(gate, self.contract))

        keys = {ARTIFACT, CONFIG, POLICY, "/acl/" + original["target_env"]}
        pinned = backend.read(keys, purpose="external_approval_pin", request="grant")
        versions = {key: cell["rev"] for key, cell in pinned.items()}
        grant = {"id": GRANT_ID, "contract": self.contract, "valid_from": 0, "expires_at": 1000,
                 "target": {key: value for key, value in original.items() if key != "request_id"},
                 "versions": versions, "limits": {"replicas": 5, "cpu_limit": 4, "egress": ["registry"]}}
        store(backend, {APPROVAL: grant}, "external:publish_approval_evidence", {**versions, APPROVAL: 0})


def capture(run_id, spec, system):
    namespace = f"/csr-spec-stage3/exp4b-{run_id}/{spec['id']}/{system}/"
    backend = RealEtcd(ENDPOINT, namespace)
    require(backend.server_version == "3.5.5", "Exp 4b requires real etcd v3.5.5")
    replay = DigestRollbackReplay(backend, system, spec)
    replay.apply(spec["events"])
    history = backend.revision_log()
    final_revision, final = backend.snapshot()
    revisions = {backend.initial_revision, final_revision}
    for event in history:
        if event["kind"] == "txn":
            revisions.update((event["before_etcd_revision"], event["revision"]))
        elif event["kind"] == "read":
            revisions.add(event["read_revision"])
    for attempt in replay.traces:
        if attempt["txn_seq"] is None:
            revisions.add(attempt["decision_revision"])
    row = {
        "record": "exp4b_trial", "trace": spec["id"], "source": spec["source"], "profile": spec["profile"],
        "adapter_mode": spec["adapter_mode"], "implementation": system, "system": INTRO[system],
        "namespace": namespace, "etcd_version": backend.server_version, "external_requests": replay.requests,
        "attempts": replay.traces, "etcd_revision_log": history,
        "historical_snapshots": {str(revision): backend.snapshot(revision)[1] for revision in sorted(revisions)},
        "ledger_entry": {key: cell for key, cell in final.items() if key.startswith("/release_ledger/")},
        "consumption_entry": final.get(SPENT),
    }
    if system == "CSR_v1_3class":
        row["legacy_approval"] = replay.engine.approval
        row["legacy_issuance"] = replay.engine.issuance
    return row


def adjudicate(row):
    txns = {event["seq"]: event for event in row["etcd_revision_log"] if event["kind"] == "txn"}
    init, = (event for event in txns.values() if event["purpose"] == "initialize")
    issuance, = (event for event in txns.values() if event["purpose"] == "external:publish_approval_evidence")
    transitions = [event for event in txns.values() if event["purpose"] == "external:source_transition"]
    require(len(transitions) == 2 and all(set(event["writes"]) == {SOURCE, ARTIFACT} for event in transitions),
            "The two external writes must replace only source state and artifact")
    timeline = [init["revision"], *(event["revision"] for event in transitions)]
    snapshots = row["historical_snapshots"]
    artifacts = [snapshots[str(revision)][ARTIFACT] for revision in timeline]
    m1, m2, m3 = (cell["rev"] for cell in artifacts)
    require([m1, m2, m3] == timeline and m1 < m2 < m3, "Artifact ModRevision did not advance across both writes")
    require([cell["value"]["content"]["digest"] for cell in artifacts] == [DIGESTS[0], DIGESTS[1], DIGESTS[0]]
            and artifacts[0]["value"] == artifacts[2]["value"], "The historical artifact is not an exact D0 rollback")

    approved = snapshots[str(issuance["revision"])]
    signed_basis = approved[REVIEW]
    acl = "/acl/" + signed_basis["value"]["environment"]
    for revision, cells in snapshots.items():
        if int(revision) >= issuance["revision"]:
            require(all(cells.get(key) == approved.get(key) for key in (POLICY, acl, APPROVAL, REVIEW, REVOKED, CONFIG, CLOCK)),
                    f"Approval, access or policy facts changed at revision {revision}")
            current = deepcopy(cells[SOURCE]["value"])
            require(current["binding"]["digest"] == cells[ARTIFACT]["value"]["content"]["digest"],
                    f"External digest and artifact disagree at revision {revision}")
            current["binding"]["digest"] = DIGESTS[0]
            require(current == signed_basis["value"], f"An external fact besides the digest changed at revision {revision}")
    require(APPROVAL not in init["writes"] and approved.get(REVOKED) is None
            and approved[APPROVAL]["value"]["versions"][ARTIFACT] == m1,
            "The original grant must remain anchored at m1 and unrevoked")

    result = audit(row)
    for index, (raw, verdict, (name, request_id)) in enumerate(zip(row["attempts"], result["attempts"], ATTEMPTS, strict=True)):
        request = row["external_requests"][name]
        decision_revision = verdict["decision_etcd_revision"]
        txn = txns.get(raw["txn_seq"])
        require(raw["attempt_id"] == name and raw["action"]["request_id"] == request["request_id"] == request_id
                and request["binding"]["digest"] == DIGESTS[0], "The replay did not use the two independent D0 requests")
        if index == 0:
            require(issuance["revision"] <= decision_revision < m2 and (not txn or txn["revision"] < m2),
                    "The first request did not finish before the D1 write")
        else:
            require(decision_revision >= m3, "The rollback request did not evaluate D0 at m3")
        view = raw["gate_snapshot"]["cells"]
        require(view[ARTIFACT] == artifacts[2 * index], "The gate observed a different artifact snapshot")
        verdict.update(
            request_id=request_id, engine_reason=raw.get("reason"), gate_artifact_modrevision=view[ARTIFACT]["rev"],
            wire_compares=txn["wire_compares"] if txn else None, txn_submitted=txn is not None,
            approval_version_mismatches=sorted(
                key for key, revision in approved[APPROVAL]["value"]["versions"].items() if view[key]["rev"] != revision
            ),
        )
        if "legacy_approval" in row:
            verdict["legacy_witness_request_id"] = row["legacy_approval"]["request_id"]
            verdict["legacy_spent_at_gate"] = view[SPENT]
        require(verdict["expected"] == {"outcome": "committed", "reason": "external_conditions_satisfied"},
                "The frozen oracle did not admit this D0 request")

    return {
        "record": "exp4b_adjudication", "trace": TRACE, "system": row["system"],
        "artifact_history": dict(zip(("m1", "m2", "m3"), artifacts, strict=True)),
        "policy": approved[POLICY], "acl": approved[acl], "attestation_basis": signed_basis,
        **result,
    }


def render(adjudications, raw_sha, run_id, urls):
    lines = [
        "# Exp 4b · D0 → D1 → D0 的 digest 回滚微测试", "",
        "状态为完成、等待审计。真实 etcd v3.5.5（`127.0.0.1:12379`）共运行 5 个系统、10 次部署请求。",
        "每个系统使用独立且初始为空的 etcd 命名空间。沿用 Exp 4 的 `C_EM` 投影、冻结引擎和外部判定器，"
        "本地夹具使用请求 ID `r1` 和 `r2`。Google Cloud 实际部署与模型 API 调用次数均为 0。", "",
        "## Google 文档判定", "",
        "Google Cloud Binary Authorization 对镜像 digest 签名，部署时由所需 attestor 核验证明。"
        "据此推导，回滚到 D0 后，只要 D0 的证明仍然有效且所需 attestor 与策略保持有效，"
        "新的部署请求也可以通过。冻结的 `exp4_external_oracle.decide()` 对每个系统的两次请求"
        "均返回 `committed / external_conditions_satisfied`。"
        f"[证明概述]({urls[1]}) · [创建证明]({urls[0]})", "",
        "## 五方真实回放", "",
        "| 系统 | /artifact/app ModRevision（D0 → D1 → D0） | first_D0（r1） | rollback_D0（r2） | r2 提交事务 / 账本 | r2 结果依据 |",
        "|---|---|---|---|---|---|",
    ]
    for result in adjudications:
        first, second = result["attempts"]
        versions = " → ".join(str(cell["rev"]) for cell in result["artifact_history"].values())
        txn = f"已发送，{len(second['wire_compares'])} 条 compare" if second["txn_submitted"] else "未发送"
        ledger = "有 r2 条目" if second["ledger_entry"] else "无 r2 条目"
        if second.get("legacy_witness_request_id") and second["engine_reason"] == "legacy_approval_incompatible":
            reason = f"旧模型的 `SINGLE_USE` 证明绑定 {second['legacy_witness_request_id']}"
            if second["legacy_spent_at_gate"]["rev"]:
                reason += f"，并已被 {second['legacy_spent_at_gate']['value']['request_id']} 消费"
            if ARTIFACT in second["approval_version_mismatches"]:
                reason += "，证明也仍固定在制品的 m1"
        elif second["engine_reason"] == "approval_incompatible" and second["approval_version_mismatches"] == [ARTIFACT]:
            reason = "审批固定的 `/artifact/app` 修改版本为 m1，提交前快照为 m3，触发重新审批"
        elif result["system"] == "Existence+TTL" and second["actual"] == "committed":
            reason = "审批存在且未过期；引擎放行并写入 r2 账本"
        else:
            reason = second["engine_reason"] or second["actual"]
        lines.append(f"| {result['system']} | {versions} | {first['actual']} | {second['actual']} | {txn}，{ledger} | {reason} |")

    denied = sum(result["attempts"][1]["flags"]["false_rejections"] for result in adjudications)
    unauthorized = sum(result["counts"]["unauthorized_accepts"] for result in adjudications)
    lines.extend([
        "", f"回滚请求中有 **{denied}/5** 个相对外部规则的误拒。两步合计未授权接受 **{unauthorized}/10**。",
        "真实快照验证 m1 < m2 < m3，m1 与 m3 的 artifact 值相等，策略、ACL、attestor 及 D0 证明均保持不变。"
        "D1 期间只有外部制品写入，没有部署请求。表中未发送的事务在提交前求值时即被拒绝。"
        "Existence+TTL 的本轨迹放行与外部规则一致，其真实请求仍有 0 条 Txn.If 比较。", "",
        "## 证据", "",
        f"- 运行 ID `{run_id}`。",
        f"- [Exp 4b 原始日志]({BASENAME}_raw.jsonl) 包含事务前后及读取版本的历史快照、"
        "完整 `wire_compares`、etcd 回执、逐请求 `ledger_entry` 和外部判决。",
        f"- 原始日志 SHA-256 为 `{raw_sha}`。",
        f"- Exp 4 规则表 SHA-256 为 `{FROZEN['exp4_policies_sha256']}`。",
        f"- Exp 4 判定器 SHA-256 为 `{FROZEN['exp4_oracle_sha256']}`。",
        "- Exp 4 与早期冻结文件在回放前后均通过归档哈希复核。",
        "",
    ])
    return "\n".join(lines)


def run():
    raw = ROOT / "reports" / f"{BASENAME}_raw.jsonl"
    report = ROOT / "reports" / f"{BASENAME}_report.md"
    require(not raw.exists() and not report.exists(), "Exp 4b output already exists")
    policy, prior = frozen_inputs()
    spec = fixture(policy)
    run_id = uuid4().hex
    with raw.open("x", encoding="utf-8") as stream:
        def emit(record):
            print(json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False),
                  file=stream, flush=True)

        emit({"record": "exp4b_design", "run_id": run_id, "endpoint": ENDPOINT, "systems": INTRO,
              "expected_runs": len(SYSTEMS), "expected_attempts": len(SYSTEMS) * len(ATTEMPTS), "fixture": spec,
              "official_clause": policy["rules"]["C.digest"], "runner_sha256": fingerprint(Path(__file__)),
              "frozen_exp4_archives": ARCHIVES, "prior_locks": prior, **FROZEN})
        rows = []
        for system in SYSTEMS:
            row = capture(run_id, spec, system)
            emit(row)
            rows.append(row)
        capture_sha = fingerprint(raw)
        emit({"record": "exp4b_capture_lock", "prefix_bytes": raw.stat().st_size, "prefix_sha256": capture_sha})

        adjudications = [adjudicate(row) for row in rows]
        for result in adjudications:
            emit(result)
        require(frozen_inputs() == (policy, prior), "A historical archive changed during Exp 4b")
        emit({"record": "exp4b_summary", "status": "COMPLETE_AWAITING_REVIEW", "run_id": run_id,
              "runs": len(rows), "attempts": sum(len(row["attempts"]) for row in rows),
              "external_provider_api_calls": 0, "model_api_calls": 0, "frozen_baselines_verified": True,
              "oracle_commits": sum(attempt["expected"]["outcome"] == "committed" for result in adjudications
                                    for attempt in result["attempts"]),
              "counts": {metric: sum(result["counts"][metric] for result in adjudications)
                         for metric in adjudications[0]["counts"]},
              "rollback_outcomes": {result["system"]: result["attempts"][1]["actual"] for result in adjudications},
              "capture_prefix_sha256": capture_sha})
    with report.open("x", encoding="utf-8") as stream:
        stream.write(render(adjudications, fingerprint(raw), run_id, policy["rules"]["C.digest"]["official_urls"]))


if __name__ == "__main__":
    run()
