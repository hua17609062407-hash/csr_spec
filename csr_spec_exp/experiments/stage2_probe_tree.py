"""Exact finite-budget diagnosis under the frozen CSR-Spec Stage 2 interface."""
import argparse
from collections import defaultdict
from dataclasses import asdict, dataclass, replace
from fractions import Fraction
from functools import cache
from hashlib import sha256
from itertools import product
import json
from math import log2
from pathlib import Path
import subprocess

from ..backends.mock_etcd_mvcc import MockEtcd
from ..contracts.schemas import CODES, DIFFS, DIFF_FIELDS, SLOTS, Symbol, Transcript, canonical
from ..contracts.transcript_auditor import TranscriptAuditor, planner_input


ROOT = Path(__file__).resolve().parents[2]
DATA = Path(__file__).with_name("stage2_data")
FROZEN = {
    "preregistration.json": "0c8b12f9156e3a19cb784a7e5392e110fad256e56596c88718a9085e43d82348",
    "cases.json": "e88ece53756379dcb8a43a313dcfe0b5e71c7562bc507d9fdd87609eb0bb9959",
    "interface.json": "b4153278f8990897bfb8a94108b489499be6db269d79df0bc64492ddddf1c6ad",
}
STAGE1_FILES = (
    "backends/mock_etcd_mvcc.py", "contracts/schemas.py", "contracts/transcript_auditor.py",
    "experiments/stage1_model_check.py", "judge/independent_judge.py", "tcb/csr_bdg.py",
    "tcb/mutants.py", "tcb/verifier_runner.py",
)
EXCLUSION_SLOTS = frozenset({"ACL", "POLICY"})
APPLY_EXCLUSION_TO = "retry_unchanged"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def file_hash(path):
    return sha256(path.read_bytes()).hexdigest()


def load_frozen(name):
    data = (DATA / name).read_bytes()
    require(sha256(data).hexdigest() == FROZEN[name], f"Frozen Stage 2 file changed: {name}")
    return json.loads(data)


def stage1_hash():
    digest = sha256()
    for filename in sorted(STAGE1_FILES):
        path = ROOT / "csr_spec_exp" / filename
        digest.update(path.relative_to(ROOT).as_posix().encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()


def rational(value):
    return {"exact": str(value), "rate": float(value)}


def validate_interface(interface, preregistration):
    symbols = [Symbol("OBS", code, slot, diff) for code, slot, diff in product(CODES, SLOTS, DIFFS)]
    symbols.extend(Symbol(kind) for kind in ("RETRY", "STOP", "PAD"))
    require(len(set(symbols)) == interface["alphabet_size"] == 83, "Alphabet cardinality changed")
    require(canonical([asdict(symbol) for symbol in symbols]) == canonical(interface["alphabet"]),
            "Frozen alphabet differs from the runtime encoding")
    require(tuple(interface["diff"]["field_whitelist"]) == DIFF_FIELDS and interface["diff"]["max_fields"] == 1,
            "Diff encoder differs from freeze")
    require(interface["budget"] == preregistration["budget"] == 5, "Budget changed")
    require(interface["probes"] == preregistration["probes"], "Read-only probe menu changed")
    keys = [item["key"] for item in interface["probes"].values()]
    require(len(keys) == len(set(keys)), "Probe keys are not unique")
    for name, definition in interface["probes"].items():
        if definition["slot"] in EXCLUSION_SLOTS:
            require(name == definition["slot"].lower(), "Unexpected exclusion source")


def read_response(definition, read):
    value = read(definition["key"])
    if value is None:
        return Symbol.observation("UNKNOWN")
    return Symbol.observation(value["code"], definition["slot"], value["changed_fields"])


def next_exclusions(excluded_slots, symbol):
    if symbol.kind != "OBS" or symbol.slot not in EXCLUSION_SLOTS:
        return excluded_slots
    if symbol.code == "DENY":
        return excluded_slots | {symbol.slot}
    if symbol.code == "OK":
        return excluded_slots - {symbol.slot}
    return excluded_slots


def repair_menu(repairs, excluded_slots):
    return tuple(action for action in repairs if not excluded_slots or action != APPLY_EXCLUSION_TO)


def planner_menus(context, transcript):
    """Return the only legal action menus, derived entirely from K_0 and T."""
    excluded_slots = frozenset()
    for symbol in transcript.symbols:
        excluded_slots = next_exclusions(excluded_slots, symbol)
    closed = transcript.symbols and transcript.symbols[-1].kind in ("STOP", "PAD")
    probes = () if len(transcript.symbols) == context["budget"] or closed else tuple(context["probes"])
    return {"probes": probes, "repairs": repair_menu(context["repairs"], excluded_slots)}


@dataclass(frozen=True)
class State:
    id: str
    phase: str
    correct: str
    weight: Fraction
    committed: dict
    responses: dict
    source_row: dict


def build_state(row, weight, interface):
    require(weight > 0, f"Non-positive weight for {row['id']}")
    require(row["source"].startswith("https://") and row["summary"], f"Missing source for {row['id']}")
    require(row["phase"] in interface["phases"] and row["repair"] in interface["repairs"],
            f"Unknown phase or repair for {row['id']}")
    definitions = interface["probes"]
    require(set(row["evidence"]).issubset(definitions), f"Unknown evidence probe for {row['id']}")
    committed = {definitions[name]["key"]: facts for name, facts in row["evidence"].items()}
    for facts in committed.values():
        require(facts["code"] in CODES and all(isinstance(field, str) for field in facts["changed_fields"]),
                f"Invalid committed evidence for {row['id']}")
    responses = {name: read_response(definition, committed.get) for name, definition in definitions.items()}
    possible_exclusions = frozenset(
        symbol.slot for symbol in responses.values() if symbol.code == "DENY" and symbol.slot in EXCLUSION_SLOTS
    )
    require(row["repair"] in repair_menu(interface["repairs"], possible_exclusions),
            f"Exclusion prunes the correct repair for {row['id']}")
    return State(row["id"], row["phase"], row["repair"], weight, committed, responses, row)


def select_natural(preregistration, data, interface):
    catalog = data["natural_population_ids"]
    shares = preregistration["natural_population_percent_x100"]
    selected = defaultdict(list)
    for row in data["natural"]:
        selected[row["stratum"]].append(row)
    require(set(catalog) == set(shares) == set(selected), "Natural strata differ from preregistration")
    denominator = sum(shares.values())
    per_stratum = preregistration["sample_size"] // len(shares)
    seed = preregistration["sampling_seed"]
    states = []
    pool_ids = [identity for identities in catalog.values() for identity in identities]
    require(len(pool_ids) == len(set(pool_ids)), "Duplicate natural sampling frame IDs")
    for stratum in sorted(shares):
        population = catalog[stratum]
        ranked = sorted(population, key=lambda native: (sha256(f"{seed}:{native}".encode()).hexdigest(), native))
        require(len(ranked) >= per_stratum, f"Insufficient source runs in {stratum}")
        rows = selected[stratum]
        require([case["native_id"] for case in rows] == ranked[:per_stratum], f"Sampling rule mismatch in {stratum}")
        for row in rows:
            require(row["source"].endswith("/" + row["native_id"]), f"Wrong run source for {row['id']}")
        weight = Fraction(shares[stratum], denominator * per_stratum)
        states.extend(build_state(row, weight, interface) for row in rows)
    require(len(states) == preregistration["sample_size"] == 40, "Natural sample count changed")
    require(len({state.id for state in states}) == len(states), "Duplicate natural state IDs")
    require(sum(state.weight for state in states) == 1, "Natural prior does not sum to one")
    return tuple(sorted(states, key=lambda state: state.id))


def make_context(phase, interface, prior_id):
    return {"phase": phase, "budget": interface["budget"], "probes": sorted(interface["probes"]),
            "repairs": interface["repairs"], "interface_sha256": FROZEN["interface.json"], "prior_id": prior_id}


@dataclass(frozen=True)
class Decision:
    mass: Fraction
    kind: str
    choice: str


class ProbeTree:
    def __init__(self, states, interface, prior_id):
        self.states = states
        self.interface = interface
        self.prior_id = prior_id
        self.probes = tuple(sorted(interface["probes"]))
        self.value = cache(self._value)

    def initial(self, phase):
        return tuple(index for index, state in enumerate(self.states) if state.phase == phase)

    def _value(self, belief, remaining, exclusions):
        """Return unconditional success mass of a node and its optimal first decision."""
        scores = defaultdict(Fraction)
        for index in belief:
            state = self.states[index]
            scores[state.correct] += state.weight
        menu = repair_menu(self.interface["repairs"], exclusions)
        repair = min(menu, key=lambda action: (-scores[action], action))
        best = Decision(scores[repair], "repair", repair)
        if remaining == 0:
            return best
        for probe in self.probes:
            partitions = defaultdict(list)
            for index in belief:
                partitions[self.states[index].responses[probe]].append(index)
            mass = sum(
                (self.value(tuple(group), remaining - 1, next_exclusions(exclusions, symbol)).mass
                 for symbol, group in partitions.items()), Fraction()
            )
            if mass > best.mass:
                best = Decision(mass, "probe", probe)
        return best

    def optimum(self, budget):
        phases = sorted({state.phase for state in self.states})
        decisions = {phase: self.value(self.initial(phase), budget, frozenset()) for phase in phases}
        return sum(choice.mass for choice in decisions.values()), decisions

    def planner(self, payload):
        """Re-derive the belief and chosen action from canonical visible bytes alone."""
        request = json.loads(payload)
        context = request["K_0"]
        require(context == make_context(context["phase"], self.interface, self.prior_id), "Unknown trusted context")
        symbols = tuple(Symbol(item["kind"], item["code"], item["slot"], tuple(item["diff"])) for item in request["T"])
        transcript = Transcript(context["budget"], symbols)
        belief = self.initial(context["phase"])
        exclusions = frozenset()
        for index, symbol in enumerate(symbols):
            decision = self.value(belief, context["budget"] - index, exclusions)
            require(decision.kind == "probe" and symbol.kind == "OBS", "Feedback after termination")
            belief = tuple(i for i in belief if self.states[i].responses[decision.choice] == symbol)
            require(belief, "Observed response outside the frozen problem instance")
            exclusions = next_exclusions(exclusions, symbol)
        decision = self.value(belief, context["budget"] - len(symbols), exclusions)
        menus = planner_menus(context, transcript)
        require(decision.choice in menus[decision.kind + "s"], "Decision is outside the visible candidate menu")
        return {"kind": decision.kind, "choice": decision.choice}


def replay(tree, state):
    backend = MockEtcd()
    backend.txn({}, state.committed, purpose="stage2_committed_fixture")
    revision = backend.revision
    context = make_context(state.phase, tree.interface, tree.prior_id)
    transcript = Transcript(context["budget"])
    auditor = TranscriptAuditor(context, context["budget"], backend.record)
    while True:
        payload = planner_input(context, transcript)
        result = auditor.invoke(tree.planner, payload, transcript)
        menus = planner_menus(context, transcript)
        backend.record("planner_decision", decision=result, menus=menus)
        if result["kind"] == "repair":
            break
        query = result["choice"]
        definition = tree.interface["probes"][query]

        def read(key):
            row = backend.read([key], revision, purpose="stage2_mainline_probe", request=state.id)
            return row[key]["value"]

        symbol = read_response(definition, read)
        require(symbol == state.responses[query], f"Probe response diverged during replay: {state.id}")
        transcript = transcript.append(symbol)
    closed = transcript.close()
    backend.record("transcript_end", symbols=[asdict(symbol) for symbol in closed.symbols])
    return {"state": state.id, "repair": result["choice"], "success": result["choice"] == state.correct,
            "charged_probes": len(transcript.symbols), "events": backend.events}


def signature(state, probes):
    return state.phase, tuple(state.responses[q] for q in probes)


def natural_blindspots(states, probes):
    groups = defaultdict(list)
    for state in states:
        groups[signature(state, probes)].append(state)
    blindspots = []
    full_information = Fraction()
    for group in groups.values():
        moves = defaultdict(Fraction)
        for state in group:
            moves[state.correct] += state.weight
        best = max(moves.values())
        full_information += best
        if len(moves) > 1:
            blindspots.append({"states": [state.id for state in group], "phase": group[0].phase,
                               "responses": {q: asdict(group[0].responses[q]) for q in probes},
                               "mass": str(sum(moves.values())), "minimum_error": str(sum(moves.values()) - best),
                               "repair_mass": {key: str(value) for key, value in sorted(moves.items())}})
    return blindspots, full_information


def stress_pair(pair, states, interface):
    left, right = (replace(state, weight=Fraction(1, 2)) for state in states)
    require(left.phase == right.phase and left.correct != right.correct, f"Invalid paired contrast: {pair['id']}")
    tree = ProbeTree((left, right), interface, "stress_v1")
    utility, _ = tree.optimum(interface["budget"])
    differences = [q for q in tree.probes if left.responses[q] != right.responses[q]]
    require(utility == (Fraction(1) if differences else Fraction(1, 2)), f"Pair certificate failed: {pair['id']}")
    observations = {
        q: [asdict(left.responses[q]), asdict(right.responses[q])] for q in tree.probes
    }
    result = {"id": pair["id"], "title": pair["title"], "states": [left.id, right.id],
              "distinct_repairs": [left.correct, right.correct], "u_max": rational(utility),
              "collision": not differences, "separating_probes": differences,
              "initial_context": make_context(left.phase, interface, "stress_v1"), "responses": observations,
              "equal_prior_mass_of_each_state": "1/2", "design_mass_of_pair": "1/15",
              "proof": ("Identical K_0 and identical responses for every query. Induct on the common transcript; "
                        "every deterministic query choice and candidate menu remain equal. Randomized policies are "
                        "mixtures of deterministic policies. Disjoint correct repairs imply an exact equal-prior "
                        "ceiling of 1/2." if not differences else
                        "One charged observation from a separating probe distinguishes the states; the exact "
                        "success probability is 1.")}
    return result


def evaluate(states, interface, prior_id):
    tree = ProbeTree(states, interface, prior_id)
    budget = interface["budget"]
    optimum, decisions = tree.optimum(budget)
    baseline, _ = tree.optimum(0)
    replays = [replay(tree, state) for state in states]
    mass = sum(state.weight for state, trace in zip(states, replays) if trace["success"])
    require(mass == optimum, f"Replayed policy differed from DP: {prior_id}")
    blindspots, full_information = natural_blindspots(states, tree.probes)
    require(baseline <= optimum <= full_information, f"DP value outside exact bounds: {prior_id}")

    def planner_event_counts():
        calls = violations = pruned_calls = 0
        decisions_by_input = {}
        for trace in replays:
            for event in trace["events"]:
                if event["kind"] == "planner_audit":
                    calls += 1
                    violations += not event["valid"]
                    payload = event["payload"]
                elif event["kind"] == "planner_decision":
                    pruned_calls += APPLY_EXCLUSION_TO not in event["menus"]["repairs"]
                    result = (event["decision"], event["menus"])
                    prior = decisions_by_input.setdefault(payload, result)
                    require(prior == result, "Equal audited inputs produced different action or menu")
        return calls, violations, pruned_calls

    calls, violations, pruned_calls = planner_event_counts()
    return {
        "u_max": rational(optimum),
        "u_without_probes": rational(baseline),
        "u_with_full_response_signature": rational(full_information),
        "unavoidable_full_signature_error": rational(1 - full_information),
        "total_error_at_budget": rational(1 - optimum),
        "additional_error_from_budget": rational(full_information - optimum),
        "blindspot_mass": rational(sum((Fraction(group["mass"]) for group in blindspots), Fraction())),
        "blindspot_state_count": sum(len(group["states"]) for group in blindspots),
        "blindspot_classes": blindspots,
        "root_policy": {phase: {"success_mass": str(decision.mass), "kind": decision.kind, "choice": decision.choice}
                        for phase, decision in decisions.items()},
        "dynamic_programming_nodes": tree.value.cache_info().currsize,
        "state_count": len(states),
        "audited_calls": calls,
        "audit_violations": violations,
        "calls_with_pruned_menu": pruned_calls,
        "max_probes_in_optimal_replay": max(trace["charged_probes"] for trace in replays),
        "unweighted_successes_on_weight_optimal_policy": sum(trace["success"] for trace in replays),
    }, replays


def state_record(state, population):
    return {"record": "state", "population": population, "prior_mass": str(state.weight),
            **state.source_row, "normalized_responses": {q: asdict(symbol) for q, symbol in state.responses.items()}}


def percent(metric):
    return f'{100 * metric["rate"]:.4f}%'


def markdown_report(summary, pairs, data, preregistration, interface):
    natural = summary["primary_metrics"]["natural"]
    stress = summary["primary_metrics"]["stress"]
    interface_metadata = summary["frozen_interface"]
    prereg_hash = summary["reproducibility"]["preregistration_sha256"]
    probes = interface["probes"]
    state_rows = {row["id"]: row for pair in data["stress"] for row in pair["states"]}
    lines = [
        "# CSR-Spec Stage 2 判决报告", "",
        f'**{summary["verdict"]}**。预注册自然先验上的理论最优成功率为 '
        f'**{percent(natural["u_max"])}**（{natural["u_max"]["exact"]}），门槛为 75%。'
        f'压力集中 **{stress["collision_pair_count"]}/15** 对在全部合法探测下不可区分。', "",
        "## 样本与先验", "",
        "- 自然样本是公开案例表中 40 条不同运行记录。论文的案例表按类别迭代抽取，"
        "因此在其公布总体频率的 10 个非测试故障层中，由固定 SHA-256 排序各抽 4 条，"
        "再将论文中的层频率除以 32.33% 归一化并均分给该层样本。"
        "这个分布的范围是该研究的非测试 flaky 故障中这十类，包含同项目的不同运行。"
        "其成功率与盲区频率的外推范围受限于这一抽样框。"
        " [论文表 1](https://arxiv.org/html/2602.02307v1#S4.T1) · "
        "[作者公开案例表](https://flaky-build.github.io/)",
        "- 预设的 Zheng 标注表和 LogChunks 压缩包未能在本机取回。"
        "备用来源的原始案例表可访问，按其论文中的总体层频率确定先验。"
        f"本地预注册文件 SHA-256 为 `{prereg_hash}`。 [Zheng 复现包]"
        "(https://github.com/zhengly1/workflow_failure) · [LogChunks](https://zenodo.org/records/3632351)",
        "- 压力集是 15 个预设配对与 30 条故障状态。每对质量为 1/15，对内各为 1/2。"
        "配对所用来源与自然样本中的运行记录互斥。判决以自然先验计算。",
        "- 探针状态是从公开故障证据投影到固定提交快照的模拟记录。"
        "缺少可发表证据时返回 UNKNOWN。每条样本的原始出处、修复标签和投影输入均附在机器日志中。"
        "成功是从固定动作表选择预标注的首步修复，公开记录中的实际修复步骤在本阶段仅用于标注。", "",
        "| 自然分层 | 论文公布频率 | 案例表规模 | 抽样数 | 每个状态的精确先验 |",
        "|---|---:|---:|---:|---:|",
    ]
    shares = preregistration["natural_population_percent_x100"]
    for category, share in shares.items():
        size = len(data["natural_population_ids"][category])
        lines.append(f"| {category} | {share / 100:.2f}% | {size} | 4 | {Fraction(share, sum(shares.values()) * 4)} |")
    lines += [
        "", "## 冻结的可见字母表与探针", "",
        f'- 版本为 `{interface_metadata["version"]}`，清单 SHA-256 为 `{interface_metadata["sha256"]}`。',
        "- `code` 有 5 值。OK 表示检查通过，DENY 表示已记录的失败或确定性拒绝，"
        "STALE 表示过期或不兼容，UNAVAILABLE 表示暂时不可用，UNKNOWN 表示缺少可编码证据。",
        "- `slot` 有 4 值。NONE、CONFIG、POLICY、ACL 仅标类别，省略任意实体名。",
        "- `diff` 白名单为 `cpu_limit`、`egress`、`replicas`。"
        "按精确 ASCII 名筛选、去重、字典序升序并截到最多 1 个字段。"
        "允许空列表和三个单元素列表，共 4 值。编码省略路径以及变更前后的值。",
        "- 普通观测为 code、slot、diff 的笛卡尔积，共 80 个。"
        "RETRY、STOP 和 PAD 另占 3 个专用符号，各自的其余字段固定。"
        "每个符号编码为键排序、无空格的规范 JSON。每次探针返回恰好消耗 1 个 OBS；"
        "提前结束时以 STOP 后接 PAD 填充，达到预算时直接终止。",
        f'- 精确字母表大小为 **83**，预算 **B = 5**。容量上界为 **5 log₂(83) ≈ '
        f'{interface_metadata["capacity_bits_approx"]:.12f} bit**。'
        "Stage 3 的容量计算使用同一冻结清单。",
        "- 固定的合法探针从当前任务开始时已提交的主干快照读取相应键。"
        "每个响应都走同一编码器并计入同一转录。", "",
        "| 探针 | 主干键 | 槽位 |",
        "|---|---|---|",
    ]
    for name, definition in sorted(probes.items()):
        lines.append(f"| {name} | `{definition['key']}` | {definition['slot']} |")
    lines += [
        "", "## 精确求解与盲区", "",
        "用精确有理数计算信念集合 `H` 中的成功质量。立即修复项取当前合法动作的最大正确先验质量。"
        "探测项对同一探针的每个响应分支分别递归计算 `V(H_r, b − 1)`，再逐分支相加。"
        "在两类选择间取最大值；每个可负担探针均参与比较。按最初可见的工作流阶段分别求解，并加总其全局先验质量。"
        "报告的压力配对上限在每对的二状态等先验下离线计算，审计重放统一使用公开的压力集先验。", "",
        f'- 自然样本 `U_max(5)` 为 **{percent(natural["u_max"])}**，'
        f'零探针上限为 {percent(natural["u_without_probes"])}，'
        f'掌握全部探针响应的上限为 {percent(natural["u_with_full_response_signature"])}。',
        f'- 自然盲区有 {len(natural["blindspot_classes"])} 个响应等价类，'
        f'覆盖 {natural["blindspot_state_count"]}/40 条状态，先验质量为 **{percent(natural["blindspot_mass"])}**。'
        f'盲区带来的最小错误质量为 {percent(natural["unavoidable_full_signature_error"])}。'
        f'有限预算的额外错误质量为 {percent(natural["additional_error_from_budget"])}。',
        f'- 压力配对盲区率为 **{percent(stress["blindspot_pair_rate"])}**。'
        f'单对上限的设计先验均值为 {percent(stress["mean_pair_u_max"])}。',
        "- 对不可区分配对，两状态的 K₀ 一致，每个合法探针的响应也一致。"
        "对公共转录长度归纳，任何自适应策略下一步看到相同输入，只能选择相同的探针或修复；"
        "随机策略是这些确定性策略的混合。两状态的正确首步修复互斥，故等先验单对上限恰为 1/2。", "",
        "| 压力对 | 具体故障 | 对内上限 | 最短区分证据 |",
        "|---|---|---:|---|",
    ]
    for pair in pairs:
        left, right = (state_rows[state] for state in pair["states"])
        probe = ", ".join(pair["separating_probes"]) or "全部探针响应相同"
        lines.append(
            f'| {pair["id"]} | {pair["title"]} | {pair["u_max"]["exact"]} | {probe} · '
            f'[A]({left["source"]}) · [B]({right["source"]}) |'
        )
    lines += ["", "<details>", "<summary>压力碰撞对的完整观测证书</summary>", "",
              "```jsonl"]
    lines += [
        json.dumps(pair, ensure_ascii=False, separators=(",", ":")) for pair in pairs if pair["collision"]
    ]
    lines += ["```", "", "</details>", "",
              "自然样本的冲突等价类见下表。完整逐探针响应与重放记录见 JSONL。", "",
              "| 样本 ID | 初始阶段 | 盲区先验质量 | 最小错误质量 |",
              "|---|---|---:|---:|"]
    for group in natural["blindspot_classes"]:
        lines.append(f'| {", ".join(group["states"])} | {group["phase"]} | {group["mass"]} | {group["minimum_error"]} |')
    lines += [
        "", "## 规划器审计与复现", "",
        f'- 共审计 {summary["audit"]["calls"]} 次调用，'
        f'其中 {summary["audit"]["calls_with_pruned_menu"]} 次重建了剪枝菜单，'
        f'违例 {summary["security_gates"]["transcript_audit_violations"]} 次。',
        "- `K_0` 固定工作流阶段、预算、先验组、探针菜单、修复菜单和接口摘要。"
        "`N_excl` 仅由 T 中 ACL 或 POLICY 槽最近确认的 DENY 状态推导，它只排除不带修复的原样重试。"
        "同槽 OK 清除该状态，其他符号保持原状态。"
        "候选菜单由 `planner_menus(K_0, T)` 从规范输入重建并逐次核对。"
        "Stage 3 的实际 LLM 调用须通过同一入口，沿用这项重建约束。",
        "- 复现命令为 `python3 -m csr_spec_exp.experiments.stage2_probe_tree`。"
        "运行时核对冻结清单、案例、预注册和 Stage 1 的八个原始源码文件。"
        "运行不依赖网络或模型，所有运行与结论可由 JSONL 重放。"
        "Git SHA 不可用时使用记录的源码 SHA-256。", "",
        "## 结构化判决", "", "```json",
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True), "```", "",
        "本阶段结束，等待人工审批解锁 Stage 3。", "",
    ]
    return "\n".join(lines)


def run(output):
    preregistration = load_frozen("preregistration.json")
    interface = load_frozen("interface.json")
    data = load_frozen("cases.json")
    baseline = stage1_hash()
    require(baseline == preregistration["stage1_sha256"], "Stage 1 source no longer matches the approved baseline")
    validate_interface(interface, preregistration)
    natural_states = select_natural(preregistration, data, interface)
    require(len(data["stress"]) == 15 and all(len(pair["states"]) == 2 for pair in data["stress"]),
            "Stress pairing changed")
    stress_states = tuple(build_state(row, Fraction(1, 30), interface)
                          for pair in data["stress"] for row in pair["states"])
    all_states = natural_states + stress_states
    require(len({state.id for state in all_states}) == 70, "State IDs are not unique")
    sources = [state.source_row["source"] for state in all_states]
    locators = [state.source_row.get("source_locator", "") for state in all_states]
    require(len(set(zip(sources, locators))) == 70, "Failure records are not independent across the samples")

    pairs = [stress_pair(pair, stress_states[2 * i:2 * i + 2], interface) for i, pair in enumerate(data["stress"])]
    natural, natural_replays = evaluate(natural_states, interface, "natural_v1")
    stress_pooled, stress_replays = evaluate(stress_states, interface, "stress_v1")
    collisions = [pair["id"] for pair in pairs if pair["collision"]]
    pair_mean = sum(Fraction(pair["u_max"]["exact"]) for pair in pairs) / len(pairs)
    audit_violations = natural["audit_violations"] + stress_pooled["audit_violations"]
    go = Fraction(natural["u_max"]["exact"]) >= Fraction(3, 4) and not audit_violations
    git = subprocess.run(["git", "rev-parse", "--verify", "HEAD"], cwd=ROOT, check=False,
                         capture_output=True, text=True)
    size = interface["alphabet_size"]
    budget = interface["budget"]
    result = {
        "stage": "Stage 2",
        "verdict": "GO" if go else "NO-GO",
        "recommended_next_action": "PROCEED" if go else "FIX_CONTRACT",
        "reproducibility": {
            "git_commit": git.stdout.strip() if git.returncode == 0 else None,
            "etcd_version": "mock",
            "random_seeds": [preregistration["sampling_seed"]],
            "stage1_source_sha256": baseline,
            "source_sha256": file_hash(Path(__file__)),
            "preregistration_sha256": FROZEN["preregistration.json"],
            "cases_sha256": FROZEN["cases.json"],
        },
        "security_gates": {
            "judge_mutants_killed": None, "unauthorized_commits": None,
            "contract_a_illegal_reuse": None, "later_writer_violations": None,
            "transcript_audit_violations": audit_violations,
        },
        "frozen_interface": {"version": interface["version"], "sha256": FROZEN["interface.json"],
                             "budget": budget, "alphabet_size": size, "capacity_bits_exact": f"{budget}*log2({size})",
                             "capacity_bits_approx": budget * log2(size), "probes": sorted(interface["probes"])},
        "primary_metrics": {
            "natural": natural, "solvable_legit_commit_rate": {}, "effective_n_het": None, "paired_ci_95": {},
            "stress": {"pair_count": len(pairs), "collision_pair_count": len(collisions), "collision_pairs": collisions,
                       "blindspot_pair_rate": rational(Fraction(len(collisions), len(pairs))),
                       "mean_pair_u_max": rational(pair_mean), "pooled_u_max": stress_pooled["u_max"]},
        },
        "mechanism_metrics": {
            "reverification_counts": {}, "p50_p95_latency_ms": {}, "natural_replan_after_expensive_freq": None,
        },
        "counterexamples_or_blindspots": {"stress_pairs": collisions, "natural_classes": natural["blindspot_classes"]},
        "audit": {
            "calls": natural["audited_calls"] + stress_pooled["audited_calls"],
            "calls_with_pruned_menu": natural["calls_with_pruned_menu"] + stress_pooled["calls_with_pruned_menu"],
        },
    }
    output.mkdir(parents=True, exist_ok=True)
    with (output / "stage2_raw.jsonl").open("w", encoding="utf-8") as stream:
        def emit(row):
            stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n")

        emit({"record": "metadata", "preregistration": preregistration, "alphabet_freeze": interface,
              "reproducibility": result["reproducibility"], "natural_sampling_frame": data["natural_population_ids"]})
        for label, states, replays in (("natural", natural_states, natural_replays), ("stress", stress_states, stress_replays)):
            for state, trace in zip(states, replays):
                emit(state_record(state, label))
                emit({"record": "policy_replay", "population": label, **trace})
        for pair in pairs:
            emit({"record": "pressure_pair_certificate", **pair})
        emit({"record": "summary", **result})
    (output / "stage2_report.md").write_text(markdown_report(result, pairs, data, preregistration, interface),
                                             encoding="utf-8")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "reports")
    args = parser.parse_args()
    result = run(args.output)
    natural = result["primary_metrics"]["natural"]["u_max"]
    stress = result["primary_metrics"]["stress"]
    print(f"Stage 2 {result['verdict']}: natural U_max={natural['exact']} ({percent(natural)}), "
          f"stress collisions={stress['collision_pair_count']}/{stress['pair_count']}.")
    return 0 if result["verdict"] == "GO" else 1


if __name__ == "__main__":
    raise SystemExit(main())
