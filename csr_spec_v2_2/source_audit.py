"""Reconstruct the gate's code order directly from its frozen source."""

import ast

from csr_spec_v2.week1_common import ROOT, require, sha

GATE = ROOT / "csr_spec_v2/gate.py"
W4 = ROOT / "csr_spec_v2/week4_duel/bench.py"
V21 = ROOT / "csr_spec_v2_1/latency.py"

GATE_FLOW = (
    ("preflight", "if not set(guarantees) <= GUARANTEES:", "return end(\"rejected\", \"invalid_request\", detail=str(error))",
     "先校验所请求的保证、验证器密钥、请求标识和键模板，并计算规范请求体摘要。"),
    ("read_and_idempotency", "backend = connect()", "return end(\"already_committed\", \"same_request_body_digest\", ledger_value=existing)",
     "单次快照读完声明键和控制键。账本已存在时先处理冲突或幂等返回。"),
    ("revocation", "if cells[revoked][\"rev\"]:", "return end(\"rejected\", \"grant_revoked\", failed_clauses=[\"revocation\"])",
     "仅在账本未提前终止时检查撤销。撤销键存在就拒绝。"),
    ("spent_grant_and_receipts", "if spent and cells[spent][\"rev\"]:", "frame[\"evidence\"] = frame[\"grant\"].get(\"evidence\", {})",
     "依次检查一次性消费、授权身份和收据认证，然后构造原始求值帧。"),
    ("cache_and_leaf_eval", "revisions = {key: cell[\"rev\"] for key, cell in cells.items()}", "return seen[name]",
     "按后端与命名空间刷新缓存，定义从同一快照求值的叶子函数。"),
    ("mandatory_controls_then_proof", "mandatory = set(controls)", "return end(\"rejected\", \"no_satisfied_justification\", failed_clauses=failed_clauses(proof))",
     "先构造强制比较键集合 M，再求见证并写入返回解释。证明不成立就拒绝。"),
    ("exports_and_atomic_publish", "exported = {name: get(frame, path) for name, path in spec.ledger_fields.items()}",
     "return end(\"committed\" if result else \"response_lost\", \"published\", ledger_value=value)",
     "读取账本导出值，组装锁与写集合，执行提交前钩子和一次 Txn.If。比较失败返回拒绝。"),
)


def source_position(path, text):
    matches = [n for n, line in enumerate(path.read_text().splitlines(),1) if line.strip() == text]
    require(len(matches)==1, f"Ambiguous source note in {path.name}: {text}")
    return matches[0]


def code_range(path,*names):
    node = ast.parse(path.read_text())
    for name in names:
        node, = (item for item in ast.walk(node)
                 if item is not node and isinstance(item,(ast.ClassDef,ast.FunctionDef,ast.AsyncFunctionDef))
                 and item.name==name)
    return [node.lineno,node.end_lineno]


def audit():
    stage_list = [{"step": step, "lines": [source_position(GATE, first),source_position(GATE, last)],"description": text}
                  for step,first,last,text in GATE_FLOW]
    initial = code_range(GATE,"CommitGate","execute")
    require(all(a["lines"][1]<b["lines"][0] for a,b in zip(stage_list,stage_list[1:])) and
            initial[0] < stage_list[0]["lines"][0] < stage_list[-1]["lines"][1] == initial[1],
            "Source checkpoints or order changed")
    return {
        "record":"v3_source_audit", "gate_path":str(GATE.relative_to(ROOT)), "gate_sha256":sha(GATE), "execute_lines":initial,
        "ordered_steps":stage_list, "control_key_definition_line":source_position(GATE,
            'controls = [key for key in (ledger, revoked, grant_key, spent) if key is not None]'),
        "mandatory": [
            {"key":"ledger", "condition":"always"},
            {"key":"revoked", "condition":"always"},
            {"key":"grant", "condition":"grant key configured"},
            {"key":"spent", "condition":"single_use"},
            {"key":"authenticated receipt", "condition":"evidence alias and authentication"},
            {"key":"referenced state alias", "condition":"ledger export rooted in state"},
            {"key":"evidence alias", "condition":"ledger export rooted in evidence and source alias exists"}],
        "default_ledger_fields":["action","grant"],
        "optional_ledger_fields":["explicit exports", "req_digest for body_digest"],
        "separate_atomic_spent_record":["request_id","grant"],
        "proof_return_line":source_position(GATE,"log.update(proof=proof, predicates=list(seen.values()))"),
        "cache_harness": {
            "bench": {"path":str(W4.relative_to(ROOT)), "sha256":sha(W4),
                      "engine":code_range(W4,"engine"),"fixtures":code_range(W4,"run"),
                      "conforma_cache":code_range(W4,"conforma_bench","materialize"),"replay":code_range(W4,"local_bench")},
            "v2_1_latency": {"path":str(V21.relative_to(ROOT)), "sha256":sha(V21),"runner":code_range(V21,"execute")},
            "distinct_timing_fixture_count":3, "replays":["Kargo","Sigstore"],"native_cli":["Conforma + Bandit"],
            "week4_replicates_per_arm":{"Conforma":4,"Kargo":4,"Sigstore":4},
            "v2_1_replicates_per_arm":{"Conforma":16,"Kargo":20,"Sigstore":20},
            "v2_2_distinct_sigstore_fixtures":1, "v2_2_schedule_replicates_per_arm":{"V2-A":24,"V2-B":12}},
        "paper_algorithm": "Source-aligned checklist. No separate Algorithm 1 manuscript found in the workspace."
    }
