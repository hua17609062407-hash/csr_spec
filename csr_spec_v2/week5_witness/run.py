"""Re-evaluate frozen witness choices without changing the compiler or commit gate."""

import argparse
from collections import Counter
from hashlib import sha256
from itertools import product
from math import ceil
from pathlib import Path

from csr_spec_exp.archive_paths import DATA_DIR, SPEC_DIR
from statistics import mean, median
from time import perf_counter_ns
from uuid import uuid4

from csr_spec_exp.backends.real_etcd_client import RealEtcd
from csr_spec_v2.audit_adapter_loc import core_lines, diff_loc
from csr_spec_v2.compiler import compile_contract, read_definition
from csr_spec_v2.week1_common import ENDPOINT, ROOT, emit, read, require, seed, sha, write
from csr_spec_v2.week2_kargo import native_capture as kargo_native
from csr_spec_v2.week2_kargo import pass1 as kargo
from csr_spec_v2.week2_kargo import posthoc
from csr_spec_v2.week2_kargo.score import rows
from csr_spec_v2.week3_sigstore import native as sigstore_native
from csr_spec_v2.week3_sigstore import pass1 as sigstore
from csr_spec_v2.week4_duel import run as week4
from csr_spec_v2.witness import winning

from .inventory import inventory


STORE = DATA_DIR / "csr_spec_v2_week5"
SPEC = SPEC_DIR / "csr_spec_v2_week5_witness_spec.md"
PLAN = STORE / "w5_design.lock.json"
FINAL = STORE / "w5_freeze.json"
RAW = ROOT / "reports/csr_spec_v2_w5_witness_raw.jsonl"
REPORT = ROOT / "reports/csr_spec_v2_w5_witness_report.md"
FULL, FIRST, MINIMAL = "Full_ReadSet", "First_Satisfying", "Minimal_Witness"
STRATEGIES = (FULL, FIRST, MINIMAL)
DEPTHS = (2, 4, 6, 8, 10, 12)
A_REPEATS = 41
CURVE_REPEATS = 7

MINIMAL_TITLE = "CSR-Spec: Compiling Heterogeneous Release-Evidence Contracts into Minimal-Witness Atomic Commit Checks"
WITNESS_TITLE = "CSR-Spec: Compiling Release-Evidence Contracts into Witness-Based Atomic Commit Checks"


def first_satisfying(tree, evaluate):
    """Visit candidate branches in order and roll back supports from failed paths."""
    support = []

    def visit(node):
        kind, value = node
        if kind == "ref":
            fact = evaluate(value)
            if fact["accepted"]:
                support.extend(fact["dependencies"])
            return fact["accepted"]
        mark = len(support)
        predicate = any if kind == "any_of" else all
        if predicate(visit(child) for child in value):
            return True
        del support[mark:]
        return False

    return frozenset(support) if visit(tree) else None


def supports(tree, evaluate):
    """Enumerate distinct effective supports for the small, fixed archived trees."""
    kind, value = tree
    if kind == "ref":
        leaf = evaluate(value)
        return {frozenset(leaf["dependencies"])} if leaf["accepted"] else set()
    children = [supports(child, evaluate) for child in value]
    if kind == "any_of":
        return set().union(*children)
    return {frozenset().union(*chosen) for chosen in product(*children)}


def truth(tree, facts):
    kind, value = tree
    if kind == "ref":
        return facts[value]["accepted"]
    quantifier = any if kind == "any_of" else all
    return quantifier(truth(child, facts) for child in value)


def peak(trace):
    """Largest retained inclusion-minimal antichain at any one subtree."""
    size = trace.get("candidate_supports", int(trace["accepted"]))
    return max((size, *(peak(child) for child in trace.get("children", ()))))


def selector(strategy, tree, evaluate, mandatory, read_set):
    if strategy == FULL:
        return read_set, None
    if strategy == FIRST:
        result = first_satisfying(tree, evaluate)
        return result | mandatory if result is not None else None, None
    support, trace = winning(tree, evaluate, mandatory)
    return support | mandatory if support is not None else None, trace


def timing(values, factor):
    ordered = sorted(values)
    return {"p50": median(ordered) / factor, "p95": ordered[ceil(.95 * len(ordered)) - 1] / factor}


def time_select(arms, tree, facts, mandatory, read_set, repeats, factor):
    evaluate = facts.__getitem__
    reference = {name: selector(name, tree, evaluate, mandatory, read_set) for name in arms}
    samples = {name: [] for name in arms}
    for index in range(repeats):
        offset = index % len(arms)
        for name in arms[offset:] + arms[:offset]:
            start = perf_counter_ns()
            keys, trace = selector(name, tree, evaluate, mandatory, read_set)
            elapsed = perf_counter_ns() - start
            require(keys == reference[name][0], f"Unstable witness result in {name}")
            samples[name].append(elapsed)
            del trace
    return {name: {"compared_keys": sorted(keys), "samples_ns": samples[name], "timing": timing(samples[name], factor),
                   "peak_candidates": peak(trace) if trace else (1 if name == FIRST else None)}
            for name, (keys, trace) in reference.items()}


def verify_archives():
    baseline = kargo_native.frozen()
    previous = posthoc.verify_pass1()
    corrected = read(posthoc.LOCK2)
    require(corrected["pass1_freeze_sha256"] == previous, "Kargo post-hoc seal has the wrong Pass 1")
    sig = read(sigstore.FINAL)
    duel = read(week4.FINAL)
    require(sig["mapping_sha256"] == sha(sigstore.PLAN) and sig["capture_sha256"] == sha(sigstore.CAPTURE)
            and sig["native_sha256"] == sha(sigstore_native.LOCK), "Sigstore freeze drift")
    require(duel["preregistration_sha256"] == sha(week4.LOCK), "Week 4 design drift")
    sources = dict(read(sigstore.PLAN)["inputs_and_sources"])
    resume_file = sigstore.STORE / "pass1_resume.json"
    resume = read(resume_file)
    require(sha256(sigstore.RAW.read_bytes()[:resume["preserved_raw_prefix_bytes"]]).hexdigest()
            == resume["preserved_raw_prefix_sha256"], "Sigstore normal trial prefix drift")
    sources[str(Path(sigstore.__file__).relative_to(ROOT))] = resume["new_source_sha256"]
    ka_truth, si_truth = read(kargo_native.TRUTH_LOCK), read(sigstore_native.LOCK)
    paths = corrected["sha256"] | sources | ka_truth["overlay_sha256"] | {
        str(sigstore.RAW.relative_to(ROOT)): sig["raw_sha256"],
        str(sigstore.REPORT.relative_to(ROOT)): sig["report_sha256"],
        str(week4.RAW.relative_to(ROOT)): duel["raw_sha256"],
        str(week4.REPORT.relative_to(ROOT)): duel["report_sha256"],
        str(kargo_native.TRUTH.relative_to(ROOT)): ka_truth["native_truth_sha256"],
        str(kargo_native.CASES.relative_to(ROOT)): ka_truth["case_inputs_sha256"],
        str(sigstore_native.TRUTH.relative_to(ROOT)): si_truth["truth_sha256"],
        str(sigstore_native.INPUTS.relative_to(ROOT)): si_truth["inputs_sha256"],
        str((sigstore.STORE / "native_overlay_test.go").relative_to(ROOT)): si_truth["capture_sha256"],
    }
    for file, digest in paths.items():
        require(sha(ROOT / file) == digest, f"Frozen input changed: {file}")
    pins = kargo_native.FREEZE_SHA, previous, sha(posthoc.LOCK2), sha(sigstore.FINAL), sha(week4.FINAL)
    return {"freeze_sha256": dict(zip(("week1", "kargo_pass1", "kargo_posthoc", "sigstore", "week4"), pins, strict=True)),
            "inputs_sha256": paths, "core_engine_diff_loc": diff_loc(core_lines(), baseline["core_line_sha256"])}


CORPORA = (
    ("Kargo", "main", posthoc.RAW2, "w2_posthoc_trial", kargo_native.TRUTH, kargo.CONTRACTS),
    ("Sigstore", "main", sigstore.RAW, "w3_pass1_trial", sigstore_native.TRUTH, sigstore.STORE / "declarations"),
    ("Kargo", "original_projection_sensitivity", kargo.RAW, "w2_pass1_trial", kargo_native.TRUTH, kargo.CONTRACTS),
)


def compare_frozen(stream, project, cohort, raw, record, truth_file, declarations):
    trials = [item for item in rows(raw) if item["record"] == record]
    labels = {item["case_id"]: item for item in rows(truth_file)}
    require(len(trials) == len(labels) == (26 if project == "Kargo" else 80) and
            {item["case_id"] for item in trials} == set(labels), "Wrong frozen case population")
    observations = []
    for item in trials:
        ident, result = item["case_id"], item["result"]
        native = labels[ident]["native"]
        row = {"record": "w5_a_case", "project": project, "cohort": cohort, "case_id": ident,
               "native": native, "gate": result["outcome"], "source": item["source"],
               "frozen_raw": str(raw.relative_to(ROOT))}
        is_accepted = result["outcome"] == "committed"
        if result["outcome"] != "UNEXPRESSIBLE":
            contract_id = result["contract_id"]
            path = declarations / (contract_id + ".json")
            spec = compile_contract(read_definition(path))
            facts = {p["clause_id"]: p for p in result["predicates"]}
            cells = result["gate_snapshot"]["cells"]
            require(truth(spec.proof, facts) == is_accepted, f"{ident} disagrees with frozen facts")
            row |= {"contract_id": contract_id, "contract_sha256": sha(path),
                    "snapshot_revision": result["gate_snapshot"]["revision"],
                    "predicate_observations": list(facts.values())}
        if is_accepted:
            require(native == "NATIVE_ALLOW", f"{ident} is a frozen false allow")
            require(not spec.grant and not spec.authentication and not spec.ledger_fields and spec.consumption == "unspecified",
                    f"Unexpected mandatory-key semantics for {ident}")
            declared = {template.render({}) for template in spec.states.values()}
            read_set = frozenset(cells)
            mandatory = read_set - declared
            require(mandatory == {"/release_ledger/" + ident, "/revoked/" + project.lower() + "-admission"}
                    and read_set == declared | mandatory, "Archived gate snapshot is missing a mandatory key")
            witnesses = supports(spec.proof, facts.__getitem__)
            effective = {keys | mandatory for keys in witnesses}
            compared = time_select(STRATEGIES, spec.proof, facts, mandatory, read_set, A_REPEATS, 1_000)
            require(set(compared[MINIMAL]["compared_keys"]) == set(result["compares"]) and
                    len(compared[MINIMAL]["compared_keys"]) == min(map(len, effective)) and
                    frozenset(compared[FIRST]["compared_keys"]) in effective, "Witness replay disagrees with the frozen gate")
            first_keys, min_keys = (set(compared[arm]["compared_keys"]) for arm in (FIRST, MINIMAL))
            removed, added = first_keys - min_keys, min_keys - first_keys
            warning_prefixes = tuple("/sigstore/a_" + name.removesuffix("_warning_only") + "_a"
                                     for name, fact in facts.items()
                                     if name.endswith("_warning_only") and fact["accepted"])
            row |= {"compare": compared, "mandatory_keys": sorted(mandatory), "snapshot_keys": sorted(cells),
                    "effective_witness_count": len(effective),
                    "effective_witnesses": sorted(sorted(w) for w in effective),
                    "first_vs_min_diff": first_keys != min_keys, "removed_keys": sorted(removed), "added_keys": sorted(added),
                    "strictly_fewer_keys": len(min_keys) < len(first_keys),
                    "warn_only_reduction": bool(removed) and not added and all(k.startswith(warning_prefixes) for k in removed)}
        emit(stream, row)
        observations.append(row)
    return observations


def leaf(name):
    return {"ref": name}


def any_of(*children):
    return {"any_of": list(children)}


def all_of(*children):
    return {"all_of": list(children)}


def controlled_fixtures():
    return (
        {"id": "Algebra_Shared_Conjunct", "proof": all_of(any_of(leaf("local"), leaf("shared")), leaf("shared")),
         "values": {"local": True, "shared": True}, "local": "local", "shared": "shared"},
        {"id": "Sigstore_Shared_Authority",
         "proof": all_of(any_of(leaf("auth1"), leaf("auth2")), any_of(leaf("auth2"), leaf("auth3"))),
         "values": {"auth1": True, "auth2": True, "auth3": False}, "local": "auth1", "shared": "auth2"},
        {"id": "Kargo_Shared_Upstream",
         "proof": all_of(any_of(all_of(leaf("local_upstream"), leaf("soak_completed")), leaf("shared_upstream")),
                         all_of(leaf("shared_upstream"), leaf("target_stage_binding"))),
         "values": {"local_upstream": True, "soak_completed": True, "shared_upstream": True, "target_stage_binding": True},
         "local": "local_upstream", "shared": "shared_upstream"},
    )


def controlled_key(alias):
    return "/w5/state/" + alias


def controlled_contract(fixture):
    keys = {name: {"etcd_key": controlled_key(name), "observability": "etcd_native_linearizable"}
            for name in fixture["values"]}
    predicates = {name: {"kind": "runtime_predicate", "state_ref": name, "expr": "value == true"} for name in keys}
    return {"contract_id": fixture["id"].lower(), "schema_version": "csr-spec-v2", "grant_key_template": None,
            "state_keys": keys, "predicates": predicates, "justification": fixture["proof"],
            "consumption": {"mode": "unspecified"}, "idempotency": {"mode": "unspecified"}}


def controlled_trial(run_id, fixture, mutation_role, strategy):
    ident = fixture["id"]
    store = RealEtcd(ENDPOINT, f"/csr-spec-stage3/csr-v2-week5-{run_id}/{ident}/{mutation_role}/{strategy}/")
    require(store.server_version == "3.5.5", "Week 5 requires real etcd v3.5.5")
    spec = compile_contract(controlled_contract(fixture))
    request = {"request_id": "r1", "action": {"request_id": "r1"}}
    grant = "witness-control"
    frame = {"request": request, "grant": {"id": grant}, "evidence": {}}
    ledger, revoke = spec.ledger.render(frame), spec.revoke.render(frame)
    mandatory = frozenset({ledger, revoke})
    aliases = {alias: key.render(frame) for alias, key in spec.states.items()}
    seed(store, {aliases[name]: value for name, value in fixture["values"].items()})
    read_set = mandatory | set(aliases.values())
    cells = store.read(read_set, purpose="commit_snapshot", request="r1")
    eval_revision = store.events[-1]["read_revision"]

    def predicates(observed):
        local = frame | {"state": {alias: cell["value"] for alias, cell in observed.items()}}
        return {name: {"clause_id": name, "accepted": pred.test(local, observed),
                       "dependencies": [aliases[alias] for alias in sorted(pred.aliases)]}
                for name, pred in spec.predicates.items()}

    facts = predicates({alias: cells[key] for alias, key in aliases.items()})
    require(truth(spec.proof, facts) and all(cells[k]["rev"] == 0 for k in mandatory), "Bad initial control state")
    compared, _ = selector(strategy, spec.proof, facts.__getitem__, mandatory, read_set)
    require(compared is not None, "No witness in an accepted fixture")
    key = aliases[fixture[mutation_role]]
    require(cells[key]["value"] is True, "Race target must start valid")
    locks = {k: cells[k]["rev"] for k in compared}
    write(store, {key: False}, "external:controlled_evidence_change", {key: cells[key]["rev"]})
    cas = store.txn(locks, {ledger: {"action": request["action"], "grant": grant}},
                    purpose="release", request="r1")
    txn_seq = store.events[-1]["seq"]
    journal = store.revision_log()
    receipt = next(event for event in journal if event["seq"] == txn_seq)
    revisions = {store.initial_revision, eval_revision, store.revision,
                 receipt["before_etcd_revision"], receipt["revision"]}
    snapshots = {str(rev): store.snapshot(rev)[1] for rev in sorted(revisions)}
    before_commit = snapshots[str(receipt["before_etcd_revision"])]
    published = snapshots[str(max(revisions))].get(ledger)
    after = predicates({alias: before_commit[k] for alias, k in aliases.items()})
    policy_after = truth(spec.proof, after)
    result = {"outcome": "committed" if cas else "rejected", "gate_snapshot": {"revision": eval_revision, "cells": cells},
              "txn_seq": txn_seq, "compares": locks, "witness_keys": sorted(compared - mandatory)}
    evidence = {"historical_snapshots": snapshots, "etcd_revision_log": journal,
                "wire_compares": receipt["wire_compares"], "ledger_entry": published}
    checked = sigstore.audit({"case_id": "r1", "grant": grant, "namespace": store.namespace,
                              "full_read_control": strategy == FULL, "result": result, "evidence": evidence})
    expected_cas = mutation_role == "local" and strategy == MINIMAL
    require(policy_after == (mutation_role == "local") and cas is expected_cas and checked["cas"] is expected_cas,
            f"{ident}/{mutation_role}/{strategy} violates expected compare semantics")
    require(checked["changed"] == ([] if expected_cas else [key]) and
            checked["read"] == sorted(read_set) and checked["wire"] == sorted(compared), "Race audit mismatch")
    return {"record": "w5_b_race", "fixture": ident, "strategy": strategy, "mutation_role": mutation_role,
            "mutated_key": key, "namespace": store.namespace, "etcd_version": store.server_version,
            "post_mutation_policy_allows": policy_after, "false_abort": policy_after and not cas,
            "unauthorized_write": bool(published) and not policy_after, "result": result, "wire_audit": checked,
            "evidence": evidence}


def curve(d):
    facts = {}
    clauses = []
    for i in range(d):
        pair = (f"a{i:02}", f"b{i:02}")
        clauses.append(("any_of", tuple(("ref", name) for name in pair)))
        for name in pair:
            facts[name] = {"clause_id": name, "accepted": True, "dependencies": [controlled_key(name)]}
    tree = ("all_of", tuple(clauses))
    mandatory = frozenset({"/release_ledger/curve", "/revoked/curve"})
    read_set = mandatory | {item["dependencies"][0] for item in facts.values()}
    compared = time_select((FIRST, MINIMAL), tree, facts, mandatory, read_set, CURVE_REPEATS, 1_000_000)
    require(compared[MINIMAL]["peak_candidates"] == 2**d and
            compared[FIRST]["compared_keys"] == compared[MINIMAL]["compared_keys"], "Bad worst-case construction")
    return {"record": "w5_b_curve", "d": d, "leaves": len(facts), "strategies": compared,
            "cpu_timer": "perf_counter_ns elapsed, isolated in-process"}


def a_summary(rows_for_project):
    accepted = [r for r in rows_for_project if r["native"] == "NATIVE_ALLOW" and r["gate"] == "committed"]
    counts = Counter(r["gate"] for r in rows_for_project)
    return {"cases": len(rows_for_project), "native_allows": sum(r["native"] == "NATIVE_ALLOW" for r in rows_for_project),
            "gate_allows": counts["committed"], "passing_cases": len(accepted), "unsupported": counts["UNEXPRESSIBLE"],
            "multi_witness_cases": sum(r["effective_witness_count"] > 1 for r in accepted),
            "first_vs_min_diff_cases": sum(r["first_vs_min_diff"] for r in accepted),
            "first_vs_min_diff_ids": [r["case_id"] for r in accepted if r["first_vs_min_diff"]],
            "strict_reduction_ids": [r["case_id"] for r in accepted if r["strictly_fewer_keys"]],
            "changed_cases": [{"case_id": r["case_id"], "removed": r["removed_keys"], "added": r["added_keys"],
                               "warn_only": r["warn_only_reduction"]} for r in accepted if r["first_vs_min_diff"]],
            "strategies": {name: {
                "mean_cmp": mean(len(r["compare"][name]["compared_keys"]) for r in accepted),
                "max_cmp": max(len(r["compare"][name]["compared_keys"]) for r in accepted),
                "selection_us": timing([ns for r in accepted for ns in r["compare"][name]["samples_ns"]], 1_000),
                "peak_candidates": max((r["compare"][name]["peak_candidates"] for r in accepted), default=None)
                if name != FULL else None} for name in STRATEGIES}}


def render(corpora, races, scale, measured, title, decision, elapsed):
    line = ["# CSR-Spec v2 · Week 5 见证策略微实验", "",
            f"**论文标题裁决：{decision}。**", "", f"> {title}", "",
            "## W5-A · 冻结契约与快照", "",
            "使用 Kargo 26 条、Sigstore 80 条封存样本。Kargo 主对照沿用 Week 4 使用的冻结事后字段投影，"
            "另以原始 Pass 1 投影做敏感性对照。对比从已核验的叶子和同一读取快照开始。"
            "通过数要求原生允许且门禁提交。多见证数按合并强制键后的不同键集计，包括包含冗余键的满足见证。"
            "拒绝及超出 DSL 的用例保留在 JSONL，键数和选择耗时以通过用例为分母。", "",
            "| 项目 | 用例数 | 原生允许 | 门禁提交 | passing_cases | multi_witness_cases | first_vs_min_diff_cases | 严格少锁键 ID |",
            "|---|---:|---:|---:|---:|---:|---|---|"]
    for name, s in corpora.items():
        changed = s["first_vs_min_diff_ids"]
        smaller = s["strict_reduction_ids"]
        line.append(f"| {name} | {s['cases']} | {s['native_allows']} | {s['gate_allows']} | {s['passing_cases']} | "
                    f"{s['multi_witness_cases']} | {len(changed)}（{', '.join(changed) or '无'}） | {', '.join(smaller) or '无'} |")
    sig_changes = corpora["Sigstore"]["changed_cases"]
    warn_count = sum(c["warn_only"] for c in sig_changes)
    line += ["", f"Sigstore {len(sig_changes)} 例键集差异中，{warn_count} 例只移除了 `warn` 策略的授权键。"
             "冻结契约按顺序先尝试授权分支，警告模式另有允许提交的分支。最小见证仍锁定策略布局，因此该结果描述警告模式下的提交充分性。"]
    line += ["", "| 项目 | 策略 | 平均 / 最大比较键数 | 选择 p50 / p95（μs） | 峰值反链候选数 |",
             "|---|---|---:|---:|---:|"]
    for name, s in corpora.items():
        for arm, m in s["strategies"].items():
            t = m["selection_us"]
            line.append(f"| {name} | {arm} | {m['mean_cmp']:.2f} / {m['max_cmp']} | "
                        f"{t['p50']:.3f} / {t['p95']:.3f} | {m['peak_candidates'] if m['peak_candidates'] else '—'} |")
    line += ["", f"每个通过用例每臂计时 {A_REPEATS} 次，按轮旋转执行顺序，p95 取最近秩。"
             "Full_ReadSet 使用现成的快照键集，First_Satisfying 保留单条路径，Minimal_Witness 直接调用冻结实现并生成解释树。"
             "计时包含两者各自的选择开销，排除谓词求值、历史读取和 etcd I/O。"
             "峰值取解释树中任一子树保留的最大反链大小，临时排序输入未计入。", "",
             "## W5-B · 共享依赖与最坏情况", "",
             f"在真实 etcd v3.5.5 完成 **{len(races)} 次**原子提交对照。"
             f"共 **{sum(r['false_abort'] for r in races)} 次**虚假中止、"
             f"**{sum(r['unauthorized_write'] for r in races)} 次**越权写入。"
             "非共享键和必需共享键分别在快照求值后、提交前改写。判定器复核了真实 ModRevision、提交比较条件和历史账本。", "",
             "| 夹具 | 改写 | Full_ReadSet CAS | First_Satisfying CAS | Minimal_Witness CAS |",
             "|---|---|---:|---:|---:|"]
    for fixture in controlled_fixtures():
        for role in ("local", "shared"):
            by_arm = {r["strategy"]: r["wire_audit"]["cas"] for r in races
                      if r["fixture"] == fixture["id"] and r["mutation_role"] == role}
            line.append(f"| {fixture['id']} | {fixture[role]} | " + " | ".join(str(by_arm[a]).lower() for a in STRATEGIES) + " |")
    line += ["", "Sigstore 第三授权在夹具中初始未通过，使共享授权成为第二条策略的必要条件。"
             "Kargo 夹具的第二个阶段明确要求共享上游键。以上均为独立受控试验。", "",
             "| d | First 峰值 | First p50 / p95（ms） | Minimal 峰值 | Minimal p50 / p95（ms） |",
             "|---:|---:|---:|---:|---:|"]
    for row in scale:
        f, m = (row["strategies"][s] for s in (FIRST, MINIMAL))
        line.append(f"| {row['d']} | {f['peak_candidates']} | {f['timing']['p50']:.4f} / {f['timing']['p95']:.4f} | "
                    f"{m['peak_candidates']} | {m['timing']['p50']:.4f} / {m['timing']['p95']:.4f} |")
    line += ["", f"每种规模计时 {CURVE_REPEATS} 次。不同 OR 节点的键互不重叠，根反链随 2^d 增长。冻结实现还需排序及检测集合包含关系。"
             "候选上限可以作为后续设计参数，超限时可回退到带强制键的已满足见证。本轮只测冻结算法。", "",
             "## W5-C · 按平台统计完整移植代码", "",
             "| 平台 | 字段适配 LOC | 归一化／生成／提交接线 LOC | 原生取证 LOC | 平台实验接线 LOC | 专用代码总 LOC | 契约物理／展开 LOC | 适配器 AST 分支 |",
             "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for item in measured["platforms"]:
        counts = item["categories"]
        dsl = item["declarations"]
        branches = item["adapter_decision_branches"]
        line.append(f"| {item['platform']} | {counts['adapter']} | {counts['projection']} | {counts['native']} | "
                    f"{counts['platform_harness']} | {item['platform_code_loc']} | "
                    f"{sum(x['physical_loc'] for x in dsl)} / {sum(x['expanded_loc'] for x in dsl)} | "
                    f"{branches if branches is not None else '—'} |")
    line += ["", "统计非空、非纯注释代码行并排除 Python docstring。混合文件按 AST 定位符号区间，外部平台共享接线单列。"
             "YAML 按源码行计，紧凑 JSON 同时列物理行与两空格展开行。"
             "Kargo 与 Sigstore 的上游测试复制体单列，作者编写的 Go 捕获逻辑计入取证 LOC。"
             "GitHub、AWS 与 GCP 采用封存文档回放。平台清单不计通用核心、共享测试工具、第三方库和 Week 4 手写对照臂。"
             "逐文件、符号及生成 overlay 行数在原始日志中。", "",
             f"冻结核心差分 **0 LOC**。运行耗时 **{elapsed:.1f} s**。实验计划 SHA-256 `{sha(PLAN)}`。"
             f"原始记录 SHA-256 `{sha(RAW)}`。", ""]
    return "\n".join(line)


def execute():
    require(not any(p.exists() for p in (PLAN, FINAL, RAW, REPORT)), "Week 5 archive already exists")
    start = perf_counter_ns()
    archive = verify_archives()
    require(archive["core_engine_diff_loc"] == 0, "Core changed")
    fixtures = controlled_fixtures()
    STORE.mkdir(exist_ok=True)
    kargo_native.save(PLAN, {"locked_at_utc": kargo_native.now(), "specification_sha256": sha(SPEC),
                            "archive": archive, "source_sha256": {
                                str(p.relative_to(ROOT)): sha(p) for p in sorted(Path(__file__).parent.glob("*.py"))},
                            "corpora": [c[:2] for c in CORPORA], "strategies": STRATEGIES,
                            "timing_repeats": {"corpus": A_REPEATS, "curve": CURVE_REPEATS}, "depths": DEPTHS,
                            "race_fixtures": fixtures})
    run_id = uuid4().hex
    grouped = {}
    races, scale = [], []
    with RAW.open("x", encoding="utf-8") as stream:
        emit(stream, {"record": "w5_design", "run_id": run_id, "plan_sha256": sha(PLAN)})
        for project, cohort, *remaining in CORPORA:
            name = project if cohort == "main" else "Kargo 原始投影敏感性"
            grouped[name] = a_summary(compare_frozen(stream, project, cohort, *remaining))
        for fixture in fixtures:
            for role in ("local", "shared"):
                for arm in STRATEGIES:
                    race = controlled_trial(run_id, fixture, role, arm)
                    emit(stream, race)
                    races.append(race)
        for d in DEPTHS:
            result = curve(d)
            emit(stream, result)
            scale.append(result)
        measured = inventory()
        emit(stream, {"record": "w5_c_loc", **measured})
        different = sum(len(grouped[name]["first_vs_min_diff_ids"]) for name in ("Kargo", "Sigstore"))
        title, decision = (MINIMAL_TITLE, "保留 Minimal-Witness") if different else (WITNESS_TITLE, "采用 Witness-Based")
        emit(stream, {"record": "w5_summary", "corpora": grouped, "races": len(races), "title": title,
                      "first_vs_min_diff_cases": different, "core_engine_diff_loc": 0})
    require(verify_archives() == archive, "Prior archives drifted during Week 5")
    elapsed = (perf_counter_ns() - start) / 1e9
    with REPORT.open("x", encoding="utf-8") as output:
        output.write(render(grouped, races, scale, measured, title, decision, elapsed))
    kargo_native.save(FINAL, {"locked_at_utc": kargo_native.now(), "raw_sha256": sha(RAW), "report_sha256": sha(REPORT),
                             "plan_sha256": sha(PLAN), "title": title})
    print(decision, sha(FINAL), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--preflight", action="store_true", help="check sealed inputs and a small local replay")
    if parser.parse_args().preflight:
        from io import StringIO
        verify_archives()
        for project, cohort, *rest in CORPORA:
            print(project, cohort, a_summary(compare_frozen(StringIO(), project, cohort, *rest))["passing_cases"])
        for fixture in controlled_fixtures():
            compile_contract(controlled_contract(fixture))
        inventory()
    else:
        execute()
