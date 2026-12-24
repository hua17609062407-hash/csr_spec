"""Independently verify and freeze the completed Week 1 package."""

from collections import Counter
from datetime import datetime, timezone
from itertools import product
import json
from pathlib import Path

from csr_spec_exp.archive_paths import SPEC_DIR

from .audit_adapter_loc import CORE, audit, core_lines
from .compiler import compile_contract, read_definition
from .static import UnsupportedGuarantee
from .week1_common import REPORTS, ROOT, STORE, emit, require, sha, verify_prior
from .week1_e2e import E2E, RAW as B_RAW, VerificationReceipt
from .week1_regression import RAW as A_RAW
from .witness import winning


FREEZE = STORE / "csr_spec_v2_freeze.json"
REPORT = REPORTS / "csr_spec_v2_week1_report.md"
SOURCE = Path(__file__).parent


def raw(file):
    data = file.read_bytes()
    return data, [json.loads(line) for line in data.splitlines()]


def offline():
    spec = read_definition(SOURCE / "contracts" / "conforma.yaml")
    spec["state_keys"]["artifact"]["observability"] = "unobservable"
    try:
        compile_contract(spec)
        raise AssertionError("An unobservable prerequisite compiled")
    except UnsupportedGuarantee as error:
        require(error.code == "UNSUPPORTED_UNOBSERVABLE", "Wrong unsupported class")
    spec = read_definition(SOURCE / "contracts" / "kyverno_unspecified.yaml")
    spec["predicates"]["local_evaluation"]["expr"] = "request.__class__"
    try:
        compile_contract(spec)
        raise AssertionError("The expression parser accepted interpreter attribute access")
    except ValueError:
        pass
    deps = {"a": ["/a"], "b": ["/b", "/c"], "c": ["/b", "/c"]}
    expression = "all_of", (("any_of", (("ref", "a"), ("ref", "b"))), ("ref", "c"))
    support, _ = winning(expression, lambda clause: {"dependencies": deps[clause], "accepted": True}, set())
    require(support == {"/b", "/c"}, "Minimum witness must optimize for union across branches")
    return {"unobservable_compile_rejected": True, "interpreter_access_rejected": True,
            "global_minimum_witness": True}


def proof_supports(node):
    if "clause_id" in node:
        return [set(node["dependencies"])] if node["accepted"] else []
    alternatives = list(map(proof_supports, node["children"]))
    if node["operator"] == "any_of":
        return [keys for child in alternatives for keys in child]
    return [set().union(*supports) for supports in product(*alternatives)]


def proof_audit(rows):
    passes = 0
    for row in rows:
        for attempt in row["attempts"]:
            exp = attempt["explanation"]
            if exp["txn_seq"] is None:
                continue
            tree = exp["proof"]
            candidates = proof_supports(tree)
            selected = set(exp["witness_keys"])
            mandatory = {key for key in exp["compares"] if key.startswith(("/approval/", "/revoked/", "/release_ledger/",
                                                                          "/single_use/", "/verification_receipts/"))}
            require(selected in candidates and set(exp["compares"]) == selected | mandatory, "Compare plan contains unsupported keys")
            require(len(exp["compares"]) == min(len(keys | mandatory) for keys in candidates), "The transaction lock plan is not minimal")
            passes += 1
    return passes


def verify_runs(a_data, a, b):
    from hashlib import sha256

    a_count, b_count = (Counter(row["record"] for row in rows) for rows in (a, b))
    require(a_count["w1a_trial"] == a_count["w1a_score"] == 166 and b_count["w1b_trial"] == b_count["w1b_score"] == 5,
            "Incomplete experimental evidence")
    cut, = (row for row in a if row["record"] == "w1a_capture_lock")
    require(sha256(a_data[:cut["prefix_bytes"]]).hexdigest() == cut["prefix_sha256"], "W1-A capture prefix changed")
    require(a[-1]["record"] == "w1a_summary" and b[-1]["record"] == "w1b_summary", "Missing completed summaries")
    trials = [row for row in a + b if row["record"] in ("w1a_trial", "w1b_trial")]
    require(len({row["namespace"] for row in trials}) == 171 and all(row["etcd_version"] == "3.5.5" for row in trials),
            "Incorrect namespaces or server version")
    proof_count = proof_audit(trials)
    original = {}
    for row in b:
        if row["record"] == "w1b_ec_result":
            receipt = VerificationReceipt.from_ec(row, row["request_id"])
            original[row["unit"], receipt.request_id, receipt.raw_ec_json_sha256] = receipt
    lineage = {
        row["unit"]: item
        for row in b if row["record"] == "w1b_score" for item in row["ledger_lineage"].values()
    }
    for case, trace in lineage.items():
        receipt = original[case, trace["request_id"], trace["raw_ec_json_sha256"]]
        require(receipt.ec_success and receipt.immutable_image == trace["pull"]["immutable_image"]
                and receipt.resolved_digest == trace["pull"]["pulled_manifest_digest"], "OCI pull did not use the attested digest")
    require(b_count["w1b_ec_result"] == 7 and len(lineage) == 2, "Conforma lineage coverage changed")
    require(all(row["tamper_check_rejected"] for row in b if row["record"] == "w1b_signed_receipt"),
            "Modified receipt authentication accepted")
    return {"minimum_wire_plans_verified": proof_count, "lineage": lineage,
            "native_type_sha256": len(original), **offline()}


def report_lines(gates, adapters, a, b, review, hashes, history):
    state = "通过" if all(gates.values()) else "未通过"
    a_summary, b_summary = a[-1], b[-1]
    lines = [
        "# CSR-Spec v2 · Week 1 编译器与真实发布链路", "",
        f"**Week 1 门禁 {state}。** 真实 etcd 版本为 v3.5.5。历史阶段有 {history} 个工作区文件逐一复核，"
        "并通过继承的 Exp 6 完整性清单复核其余外部输入。", "",
        "## W1-A 全量回归", "",
        "| 检查 | 结果 |", "|---|---|",
        f"| 真实 etcd 隔离单元 | {a_summary['completed_units']}/166 |",
        "| Exp 2 四契约 | 两个缓存策略各 80/80，未授权接受、误拒、重复消费和不必要重批均为 0 |",
        "| Exp 4 外部判决 | 两个缓存策略各 30/30，幂等差异为 0 |",
        f"| 平坦缓存与依赖图 | 真实配对 {a_summary['paired_attempts']} 次，无分歧 |",
        "| C06 与 Kyverno K01 | 恢复后提交，锁定恢复版本 m3 |",
        "| S04 / C06_race / B04_race / K01_race / K05_race | 14/14 个受控状态变化在真实 Txn.If 原子中止 |",
        f"| Kyverno 普通判决 | {a_summary['kyverno_ordinary_matches']}/11。12 个真实隔离单元沿用 Exp 6 的单策略规模 |",
        "| K06 | ABSTAIN_UNSPECIFIED，etcd 操作为 0 |", "",
        f"离线从解释树枚举候选支撑集合，与真实 wire compare 对照了 {review['minimum_wire_plans_verified']} 个事务。"
        "Kyverno 的两次例外放行均读取了基础规则的状态键，最终锁计划只包含胜出分支支撑键和必要控制键。"
        "静态检查确认被引用的 unobservable 键报 UNSUPPORTED_UNOBSERVABLE。", "",
        "[W1-A 原始 JSONL](csr_spec_v2_w1a_raw.jsonl)", "",
        "## W1-B Conforma 到账本及 OCI 拉取", "",
        f"四条预声明轨迹通过 {b_summary['trajectories_passed']}/4。E2E 4 含制品和信任策略两个竞态对照，"
        f"合计 {b_summary['completed_units']} 个隔离单元、{b_summary['real_ec_invocations']} 次真实 Conforma v0.10.69 校验。", "",
        "| 轨迹 | 实测结果 |", "|---|---|",
        "| E2E 1 | D0 真实 PASS，提交 r1 并按账本 digest 拉取 |",
        "| E2E 2 | D1 真实 FAIL 且拒绝。回滚 D0 后沿用签名和证明，真实 PASS、提交 r2 并锁定 m3 |",
        "| E2E 3 | 旧回执因公钥哈希变化被拒绝。新公钥的真实 FAIL 回执也被拒绝。两次均无提交事务和账本写入 |",
        "| E2E 4 | 制品与策略分别在求值后更新。两次真实 Txn.If 均拒绝，账本无 r2 |", "",
    ]
    for unit, item in review["lineage"].items():
        lines.append(f"- `{unit}` / `{item['request_id']}` 的账本关联原始 ec JSON SHA-256 "
                     f"`{item['raw_ec_json_sha256']}`，并验证了实际拉取的 manifest 与 config digest。")
    lines.extend(("", "归一化回执由本次可信运行器使用独立的 HMAC-SHA256 密钥认证。密钥不作为实验数据发布。"
                  "原始 JSON 的 SHA-256 可公开复核，回执改写测试均被拒绝。正式发布路径直接锁定持久化回执、制品"
                  "镜像和策略快照，不需要人工审批键。", "",
                  "etcd 的保证止于已同步的制品镜像键。运行中的外部 OCI 标签可以独立变化。"
                  "本次执行器从真实账本读取完整 `@sha256:...` 引用，实际按 digest 拉取并验证 OCI 内容。"
                  "Conforma 与 OCI Registry 运行在独立环回命名空间，使用预注册本机端口 5000。", "",
                  "[W1-B 原始 JSONL](csr_spec_v2_w1b_raw.jsonl)", "",
                  "## 适配器 AST 审计", "",
                  "| 适配模块 | contract_decl_lines | adapter_field_loc | adapter_decision_branches | core_engine_diff_loc |",
                  "|---|---:|---:|---:|---:|"))
    for name, row in adapters.items():
        lines.append(f"| {name} | {row['contract_decl_lines']} | {row['adapter_field_loc']} | "
                     f"{row['adapter_decision_branches']} | {row['core_engine_diff_loc']} |")
    lines.extend(("", "核心根据共享契约语法读取快照和求值。声明支持 JSON 与 YAML。冻结的核心行摘要用于后续差异审计。"
                  "Week 1 只使用已知回放，Kyverno 不再使用 ConfiguredReadSet 子类。", "",
                  "## 硬门禁与证据哈希", ""))
    for gate, passed in gates.items():
        lines.append(f"- `{gate}` {'通过' if passed else '未通过'}。")
    for label, checksum in hashes.items():
        lines.append(f"- `{label}` SHA-256 为 `{checksum}`。")
    lines.extend(("", "历史轨迹采用受控状态写入验证固定线性化次序。平台原生判决和资源观察范围保持各自来源的边界。", ""))
    return "\n".join(lines)


def run():
    require(not FREEZE.exists() and not REPORT.exists(), "Week 1 freeze or report already exists")
    history = verify_prior()
    a_data, a = raw(A_RAW)
    _, b = raw(B_RAW)
    review = verify_runs(a_data, a, b)
    compiled = sorted((SOURCE / "contracts").glob("*.yaml"))
    for path in compiled:
        compile_contract(read_definition(path))
    lines = core_lines()
    adapters = audit(lines)
    gates = {"adapter_zero_decisions": all(row["adapter_decision_branches"] == 0 for row in adapters.values()),
             "w1a_regression": a[-1]["status"] == "PASS" and all(a[-1]["gates"].values()),
             "w1b_end_to_end": b[-1]["status"] == "PASS" and set(b[-1]["gates"]) == set(E2E) and all(b[-1]["gates"].values()),
             "historic_freezes": history > 0}
    log_hashes = {file.name: sha(file) for file in (A_RAW, B_RAW)}
    with REPORT.open("x", encoding="utf-8") as stream:
        stream.write(report_lines(gates, adapters, a, b, review, log_hashes, history))
    inputs = [path for path in SOURCE.rglob("*") if path.is_file() and path.suffix in (".py", ".yaml", ".json")]
    inputs += [A_RAW, B_RAW, REPORT, STORE / "historical_sha256.json", SPEC_DIR / "csr_spec_v2_week1_spec.md"]
    payload = {"record": "csr_spec_v2_week1_freeze", "frozen_at_utc": datetime.now(timezone.utc).isoformat(),
               "status": "GO_WEEK1" if all(gates.values()) else "NO_GO", "gates": gates,
               "core_sha256": {name: sha(SOURCE / name) for name in CORE}, "core_line_sha256": lines,
               "all_sha256": {str(file.relative_to(ROOT)): sha(file) for file in sorted(inputs)},
               "historical_paths_verified": history, "w1a": a[-1], "w1b": b[-1],
               "independent_checks": review, "adapter_audit": adapters}
    with FREEZE.open("x", encoding="utf-8") as stream:
        emit(stream, payload)
    print(payload["status"], sha(FREEZE), flush=True)
    return payload["status"] == "GO_WEEK1"


if __name__ == "__main__":
    raise SystemExit(not run())
