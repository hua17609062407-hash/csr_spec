"""Run the 154 preregistered real-etcd units, then score their captured evidence."""

from collections import Counter, defaultdict
from copy import deepcopy
from itertools import product
import json
from uuid import uuid4

from ..backends.real_etcd_client import RealEtcd
from . import exp2_orthogonal_contracts as exp2
from . import exp4_external_policy as exp4
from .exp2_systems import APPROVAL, ARTIFACT, CLOCK, CONFIG, CONTRACTS, GRANT_ID, POLICY, REVOKED, SPENT, CommitGate
from .exp4b_digest_rollback import fixture as rollback_fixture
from .exp5_decoupled import CALENDAR, HEAD, SYSTEMS, DecoupledRelease, artifact_identity, digest
from .exp5_integrity import ROOT, emit, fingerprint, require, verify


BASENAME = "exp5b_decoupled"
PLANNED = 154


def issue(backend, contract, action, valid_from, expires_at):
    keys = {ARTIFACT, CONFIG, POLICY, "/acl/" + action["target_env"]}
    cells = backend.read(keys, purpose="issue_approval_pin", request="grant")
    versions = {key: cell["rev"] for key, cell in cells.items()}
    grant = {
        "id": GRANT_ID, "contract": contract, "valid_from": valid_from, "expires_at": expires_at,
        "target": {key: value for key, value in action.items() if key != "request_id"},
        "versions": versions, "artifact_digest": artifact_identity(cells[ARTIFACT]["value"]),
        "limits": {"replicas": 5, "cpu_limit": 4, "egress": ["registry"]},
    }
    exp4.store(backend, {APPROVAL: grant}, "external:publish_approval_evidence", {**versions, APPROVAL: 0})


def project(state):
    projected = exp4.projected_state(state)
    if state["profile"] in ("aws_manual", "aws_auto"):
        projected[POLICY] = {"releases_enabled": True}
        projected[CALENDAR] = {"status": state["calendar"], "freeze_approved": state["freeze_approved"]}
    if state["profile"] == "github_pr":
        projected[HEAD] = state["binding"]["head"]
    return projected


class ExternalReplay(exp4.Replay):
    def __init__(self, backend, system, spec):
        self.backend = backend
        self.traces = []
        self.requests = {}
        self.state = deepcopy(spec["initial"]) | {"profile": spec["profile"]}
        self.basis = deepcopy(self.state)
        self.projected = project(self.state)
        start = {exp4.SOURCE: self.state, exp4.REVIEW: self.basis, CONFIG: exp2.C1, CLOCK: 30, **self.projected}
        exp4.store(backend, start, "initialize", dict.fromkeys(start, 0))
        contract = spec["adapter_mode"]
        self.engine = DecoupledRelease(CommitGate(backend, system), contract, spec["profile"], self.requests)
        if self.basis["issuer_event"] == "rejected":
            exp4.store(backend, {REVOKED: True}, "external:issuer_rejected")
        else:
            original = exp4.adapt_request(exp4.ext_body(self.state, {"request_id": "grant", "request_overrides": {}}))
            issue(backend, contract, original, 0, 1000)

    def apply(self, events):
        for event in events:
            if "change" not in event:
                super().apply([event])
                continue
            patch = deepcopy(event["change"])
            if "binding" in patch:
                patch["binding"] = self.state["binding"] | patch["binding"]
            self.state = self.state | patch
            updated = project(self.state)
            writes = {key: value for key, value in updated.items() if self.projected.get(key) != value}
            if patch.get("dismissed"):
                writes[REVOKED] = True
            exp4.store(self.backend, {exp4.SOURCE: self.state, **writes}, "external:source_transition")
            self.projected = updated


def exp2_schedule(backend, system, contract, scenario):
    initial = {ARTIFACT: {"content": "D0", "clean": True}, CONFIG: exp2.C2 if scenario == "S04_before_txn" else exp2.C1,
               POLICY: exp2.POLICY_VALUE, "/acl/prod": exp2.ACL, "/acl/staging": exp2.ACL, CLOCK: 30}
    exp4.store(backend, initial, "initialize", dict.fromkeys(initial, 0))
    issue(backend, contract, exp2.action(), 20, 60)
    schedule = exp2.Schedule(backend, system, contract)
    schedule.engine = DecoupledRelease(CommitGate(backend, system), contract)
    schedule.run(scenario)
    return schedule


def case_matrix(policy):
    c06 = rollback_fixture(policy)
    c06_race = deepcopy(c06)
    c06_race["id"] = "C06_race"
    c06_race["events"][-1]["before_txn"] = [deepcopy(c06["events"][1])]
    b04 = next(spec for spec in policy["traces"] if spec["id"] == "B04")
    b04_race = deepcopy(b04)
    b04_race["id"] = "B04_race"
    b04_race["events"] = [deepcopy(b04["events"][0]), deepcopy(b04["events"][2]), deepcopy(b04["events"][3])]
    b04_race["events"][-1].update(attempt="reopen_then_close", request_id="r2", before_txn=[deepcopy(b04["events"][0])])
    return [("exp4", spec) for spec in policy["traces"]] + [
        ("rollback", c06), ("race", c06_race), ("race", b04_race),
    ]


def capture(run_id, system, suite, *, contract=None, scenario=None, spec=None):
    case = spec["id"] if spec else f"{contract}/{scenario}"
    namespace = f"/csr-spec-stage3/exp5-{run_id}/{suite}/{case}/{system}/"
    backend = RealEtcd(exp4.ENDPOINT, namespace)
    require(backend.server_version == "3.5.5", "Exp 5b requires etcd v3.5.5")
    if spec is None:
        replay = exp2_schedule(backend, system, contract, scenario)
        identity = {"contract": contract, "scenario": scenario}
    else:
        replay = ExternalReplay(backend, system, spec)
        replay.apply(spec["events"])
        identity = {"trace": case, "source": spec["source"], "profile": spec["profile"],
                    "adapter_mode": spec["adapter_mode"], "external_requests": replay.requests}
    journal = backend.revision_log()
    final_revision, final = backend.snapshot()
    at = {backend.initial_revision, final_revision}
    for event in journal:
        if event["kind"] == "txn":
            at.update((event["before_etcd_revision"], event["revision"]))
        elif event["kind"] == "read":
            at.add(event["read_revision"])
    at.update(trace["decision_revision"] for trace in replay.traces if trace["txn_seq"] is None)
    return {"record": "exp5b_trial", "suite": suite, "case": case, "system": system, "implementation": system,
            "namespace": namespace, "etcd_version": backend.server_version, "attempts": replay.traces,
            "etcd_revision_log": journal, "historical_snapshots": {str(rev): backend.snapshot(rev)[1] for rev in sorted(at)},
            "ledger_entry": {key: cell for key, cell in final.items() if key.startswith("/release_ledger/")},
            "consumption_entry": final.get(SPENT), **identity}


def wire_evidence(row, trace, item, txns):
    request = row.get("external_requests", {}).get(trace["attempt_id"], trace["action"])
    req_digest = digest(request)
    require(req_digest == trace["req_digest"], "Request digest does not match the captured request")
    snapshot = row["historical_snapshots"][str(item["decision_etcd_revision"])]
    ledger_key = "/release_ledger/" + request["request_id"]
    prior = snapshot.get(ledger_key)
    if item["actual"] in ("already_committed", "conflict"):
        require(prior is not None and (prior["value"]["req_digest"] == req_digest) == (item["actual"] == "already_committed"),
                "Idempotent response conflicts with the recorded digest")
    txn = txns.get(trace["txn_seq"])
    full = None
    if txn:
        gate = trace["gate_snapshot"]
        compares = txn["compares"]
        require(compares == {key: cell["rev"] for key, cell in gate["cells"].items()},
                "A key consumed by the commit snapshot is missing from Txn.If")
        if row.get("source") == "B":
            require(CALENDAR in compares and POLICY in compares, "Calendar/policy checks must both be locked")
        if txn["succeeded"]:
            require(item["ledger_entry"]["value"]["req_digest"] == req_digest, "Committed entry lacks the exact request digest")
        full = {"succeeded": txn["succeeded"], "gate_revision": gate["revision"], "txn_revision": txn["revision"],
                "before_txn_revision": txn["before_etcd_revision"], "wire_compares": txn["wire_compares"],
                "compares": compares, "writes": txn["writes"],
                "changed_compare_keys": sorted(key for key, revision in compares.items()
                                               if snapshot.get(key, {}).get("rev", 0) != revision)}
    return {"req_digest": req_digest, "txn": full, "prior_req_digest": prior["value"]["req_digest"] if prior else None}


def adjudicate(row):
    proof = (exp2.audit_trial(row) if row["suite"] == "exp2" else exp4.audit(row))
    txns = {event["seq"]: event for event in row["etcd_revision_log"] if event["kind"] == "txn"}
    checks = Counter(event["role"] for trace in row["attempts"] for event in trace["verification"]
                     if event["reused"] and event["role"] != "release_ready")
    for trace, item in zip(row["attempts"], proof["attempts"], strict=True):
        item.update(wire_evidence(row, trace, item, txns))
    evidence = {}
    if row["suite"] == "rollback":
        snapshots = row["historical_snapshots"]
        init = next(event for event in txns.values() if event["purpose"] == "initialize")
        moves = [event for event in txns.values() if event["purpose"] == "external:source_transition"]
        require(len(moves) == 2, "Missing digest rollback transitions")
        m1, m2, m3 = (snapshots[str(event["revision"])][ARTIFACT] for event in (init, *moves))
        r1, r2 = proof["attempts"]
        evidence["C06"] = {
            "artifact_history": [m1, m2, m3],
            "passes": (m1["rev"] < m2["rev"] < m3["rev"] and m1["value"] == m3["value"] != m2["value"]
                       and r1["actual"] == r2["actual"] == "committed" and r2["txn"]["compares"][ARTIFACT] == m3["rev"]
                       and row["ledger_entry"].get("/release_ledger/r2") == r2["ledger_entry"]),
        }
    if row["suite"] == "race" or row.get("scenario") == "S04_before_txn":
        attempt = proof["attempts"][-1]
        txn = attempt["txn"]
        raw = row["attempts"][-1]
        key = {"C06_race": ARTIFACT, "B04_race": CALENDAR}.get(row["case"], CONFIG)
        before = row["historical_snapshots"][str(txn["before_txn_revision"])] if txn else {}
        after_eval = raw["gate_snapshot"]["cells"]
        state_pair = [after_eval[key], before.get(key)]
        pair_ok = all(cell is not None for cell in state_pair) and state_pair[0]["value"] != state_pair[1]["value"]
        if key == CALENDAR and pair_ok:
            pair_ok = [cell["value"]["status"] for cell in state_pair] == ["OPEN", "CLOSED"]
        elif key == CONFIG and pair_ok:
            pair_ok = [cell["value"] for cell in state_pair] == [exp2.C2, exp2.C3]
        stable_policy = txn is not None and before[POLICY]["rev"] == txn["compares"][POLICY]
        evidence["atomic_abort"] = {
            "key": key, "cells": state_pair, "policy_unchanged": stable_policy,
            "passes": bool(pair_ok and stable_policy and raw["checkpoint_entered"] and txn and not txn["succeeded"]
                           and txn["changed_compare_keys"] == [key] and not txn["writes"]
                           and attempt["actual"] == attempt["expected"]["outcome"] == "rejected"
                           and attempt["ledger_entry"] is None
                           and "/release_ledger/" + raw["action"]["request_id"] not in row["ledger_entry"]),
        }
    return {"record": "exp5b_adjudication", "case": row["case"], "system": row["system"], "suite": row["suite"],
            "source": row.get("source"), "check_reuses_by_role": dict(checks), "checks": evidence, **proof}


def original_scores():
    result = Counter()
    with (ROOT / "reports/exp4_external_policy_raw.jsonl").open(encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            if row["record"] == "exp4_adjudication" and row["system"] in ("B_cache_2x2", "CSR_2x2"):
                result[row["system"]] += sum(a["actual"] == a["expected"]["outcome"] for a in row["attempts"])
    return dict(result)


def summarize(adjudications, problems, locks_ok):
    rows = {}
    pair_errors = []
    metrics = {system: defaultdict(Counter) for system in SYSTEMS}
    gates = {"matrix_complete": len(adjudications) == PLANNED, "frozen_baselines": locks_ok}
    for row in adjudications:
        system, suite, case = row["system"], row["suite"], row["case"]
        rows[system, suite, case] = row
        counts = metrics[system][suite]
        counts["units"] += 1
        counts["attempts"] += len(row["attempts"])
        counts["check_reuses"] += sum(row["check_reuses_by_role"].values())
        counts.update(row["counts"])
        matches = sum(item["actual"] == item["expected"]["outcome"] for item in row["attempts"])
        counts["matches"] += matches
        if suite == "exp4":
            counts[row["source"] + "_matches"] += matches
        for key, evidence in row["checks"].items():
            gates[f"{system}/{suite}/{case}/{key}"] = evidence["passes"]
    paired = Counter()
    for (system, suite, case), left in rows.items():
        if system != SYSTEMS[0]:
            continue
        right = rows.get((SYSTEMS[1], suite, case))
        if right is None:
            continue
        paired[suite] += len(left["attempts"])
        project_attempts = lambda row: [(a["attempt_id"], a["actual"], a["expected"], a["flags"]) for a in row["attempts"]]
        if project_attempts(left) != project_attempts(right) or left["check_reuses_by_role"] != right["check_reuses_by_role"]:
            pair_errors.append({"suite": suite, "case": case, "flat": left["attempts"], "graph": right["attempts"]})
    gates["paired_agreement"] = not pair_errors and paired == {"exp2": 80, "exp4": 30, "rollback": 2, "race": 3}
    for system, suites in metrics.items():
        gates[f"{system}/exp2_regression"] = (suites["exp2"]["units"] == 52
                and suites["exp2"]["matches"] == suites["exp2"]["attempts"] == 80
                and not any(suites["exp2"][key] for key in exp2.COUNTERS))
        gates[f"{system}/external_agreement"] = (suites["exp4"]["units"] == 22
                and suites["exp4"]["matches"] == suites["exp4"]["attempts"] == 30
                and [suites["exp4"][source + "_matches"] for source in "ABC"] == [9, 13, 8]
                and not any(suites["exp4"][key] for key in exp4.CATEGORIES))
        gates[f"{system}/supplemental"] = (suites["rollback"]["units"] == 1 and suites["race"]["units"] == 2
                and suites["rollback"]["matches"] == suites["rollback"]["attempts"] == 2
                and suites["race"]["matches"] == suites["race"]["attempts"] == 3
                and not any(suites[suite][key] for suite in ("rollback", "race") for key in exp4.CATEGORIES))
    original = original_scores()
    gates["frozen_exp4_baseline"] = original == {"B_cache_2x2": 28, "CSR_2x2": 28}
    return {"record": "exp5b_summary", "gate_B": all(gates.values()) and not problems, "gates": gates,
            "system_metrics": metrics, "original_exp4_agreement": original, "paired_attempts": paired,
            "pair_disagreements": pair_errors, "completed_units": len(rows), "planned_units": PLANNED,
            "problems": problems, "model_api_calls": 0, "external_provider_api_calls": 0}


def render(summary, evidence, lock_hash, run_id, raw):
    lines = ["# Exp 5b · 解耦签发期语义与提交期快照锁", "",
             f"**门禁 B {'通过' if summary['gate_B'] else '未通过'}**。真实 etcd v3.5.5 共完成 "
             f"{summary['completed_units']}/{PLANNED} 个隔离单元。", "",
             "| 系统 | 子集 | 单元 | 与判定器一致 | U | F | D | R | Idemp | 检查复用 |",
             "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for system, suites in summary["system_metrics"].items():
        for suite, item in suites.items():
            errors = " | ".join(str(item[key]) for key in exp4.CATEGORIES)
            lines.append(f"| {system} | {suite} | {item['units']} | {item['matches']}/{item['attempts']} | "
                         f"{errors} | {item['check_reuses']} |")
    lines.extend(("", "U 为未授权接受，F 为误拒，D 为重复消费，R 为不必要重批，Idemp 为幂等分歧。", "",
                  "## 外部规则与关键轨迹", ""))
    for system, suites in summary["system_metrics"].items():
        counts = suites["exp4"]
        lines.append(f"- {system} 在 GitHub、AWS 和 Google Cloud 回放中的一致数依次为 "
                     f"{counts['A_matches']}/9、{counts['B_matches']}/13 和 {counts['C_matches']}/8。")
    original = summary["original_exp4_agreement"]
    lines.append(f"- 冻结 Exp 4 平坦缓存与图实现的基准分别为 {original.get('B_cache_2x2', 0)}/30 和 "
                 f"{original.get('CSR_2x2', 0)}/30。")
    for row in evidence:
        if row["case"] in ("B04", "B09") or row["checks"] and row["suite"] != "exp2":
            outcomes = "、".join(f"`{step['attempt_id']}`={step['actual']}" for step in row["attempts"])
            suffix = ""
            if "C06" in row["checks"]:
                history = row["checks"]["C06"]["artifact_history"]
                suffix = "。制品修改版本 " + " → ".join(str(cell["rev"]) for cell in history)
                txn = row["attempts"][-1]["txn"]
                suffix += f"，r2 wire compare 为 {txn['compares'][ARTIFACT]}" if txn else "，r2 无事务"
            if "atomic_abort" in row["checks"]:
                check = row["checks"]["atomic_abort"]
                txn = row["attempts"][-1]["txn"]
                suffix = f"。`{check['key']}` 在求值后变化，事务 succeeded={txn['succeeded'] if txn else None}"
            lines.append(f"- {row['system']} / {row['case']} 为 {outcomes}{suffix}。")
    lines.extend(("", f"平坦缓存与图的配对分歧单元为 {len(summary['pair_disagreements'])}。"
                  "Exp 2 的检查复用数也逐配对核验。S04 与两条补充并发轨迹均使用测试命名空间内受控的正常状态写入。"
                  "结论限于预注册回放和实测线性化次序。Exp 2 冻结判定器仍按签发期制品修订号判定，"
                  "现有 Exp 2 语料只覆盖制品内容变化。等 digest 回滚由外部判定器单独评分。", "",
                  f"运行 ID 为 `{run_id}`，冻结清单 SHA-256 为 `{lock_hash}`。"
                  f"[完整事务、快照与账本]({raw.name})", ""))
    failures = [key for key, passed in summary["gates"].items() if not passed]
    if failures or summary["problems"]:
        lines.extend(("## 未通过项", "", *(f"- {item}" for item in failures + summary["problems"]), ""))
    return "\n".join(lines)


def run():
    lock_hash = verify()
    _, policy = exp4.load_frozen_policies()
    specs = case_matrix(policy)
    cases = [("exp2", {"contract": contract, "scenario": scenario}) for contract, scenario in product(CONTRACTS, exp2.SCENARIOS)]
    cases += [(suite, {"spec": spec}) for suite, spec in specs]
    raw = ROOT / "reports" / f"{BASENAME}_raw.jsonl"
    report = ROOT / "reports" / f"{BASENAME}_report.md"
    require(not report.exists() and len(cases) * len(SYSTEMS) == PLANNED, "Existing report or invalid matrix")
    run_id = uuid4().hex
    rows, evidence, errors = [], [], []
    with raw.open("x", encoding="utf-8") as stream:
        emit(stream, {"record": "exp5b_design", "freeze_sha256": lock_hash, "run_id": run_id, "endpoint": exp4.ENDPOINT,
                      "planned_units": PLANNED, "systems": SYSTEMS, "external_fixtures": specs})
        for index, (suite, kwargs) in enumerate(cases, 1):
            for system in SYSTEMS:
                try:
                    row = capture(run_id, system, suite, **kwargs)
                    emit(stream, row)
                    rows.append(row)
                except (ValueError, OSError, RuntimeError, KeyError) as error:
                    case = kwargs["spec"]["id"] if "spec" in kwargs else f"{kwargs['contract']}/{kwargs['scenario']}"
                    detail = f"{suite}/{case}/{system}: {type(error).__name__}: {error}"
                    errors.append(detail)
                    emit(stream, {"record": "exp5b_capture_error", "detail": detail})
            if index % 20 == 0:
                print(f"Exp 5b captured {len(rows)}/{PLANNED}", flush=True)
        emit(stream, {"record": "exp5b_capture_lock", "prefix_sha256": fingerprint(raw), "prefix_bytes": raw.stat().st_size})
        for row in rows:
            try:
                result = adjudicate(row)
                emit(stream, result)
                evidence.append(result)
            except (ValueError, OSError, RuntimeError, KeyError, TypeError) as error:
                detail = f"{row['suite']}/{row['case']}/{row['system']}: {type(error).__name__}: {error}"
                errors.append(detail)
                emit(stream, {"record": "exp5b_adjudication_error", "detail": detail})
        try:
            locks_ok = verify() == lock_hash
        except (OSError, ValueError) as error:
            locks_ok = False
            errors.append(f"Frozen inputs: {error}")
        summary = summarize(evidence, errors, locks_ok)
        emit(stream, summary)
    with report.open("x", encoding="utf-8") as stream:
        stream.write(render(summary, evidence, lock_hash, run_id, raw))
    print(f"Exp 5b gate_B={summary['gate_B']} units={summary['completed_units']}/{PLANNED}", flush=True)
    return summary["gate_B"]


if __name__ == "__main__":
    raise SystemExit(not run())
