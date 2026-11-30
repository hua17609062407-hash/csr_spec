"""Exact finite-tree gate and a specification-only static policy for Exp 3."""

from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from functools import cache
from hashlib import sha256
from itertools import combinations
import json
from time import perf_counter_ns

from ..contracts.schemas import Symbol, Transcript, canonical
from ..contracts.transcript_auditor import TranscriptAuditor, planner_input
from .exp3_benchmark_builder import BENCHMARK, LOCK
from .exp3_rule_static import rule_static
from .stage2_probe_tree import FROZEN, load_frozen, make_context, planner_menus, read_response, require


@dataclass(frozen=True)
class State:
    data: dict
    context: dict
    initial: Transcript
    responses: dict


def file_digest(path):
    return sha256(path.read_bytes()).hexdigest()


def load_benchmark():
    benchmark_hash = file_digest(BENCHMARK)
    require(benchmark_hash == LOCK.read_text(encoding="ascii").split()[0], "Benchmark does not match the locked hash")
    data = json.loads(BENCHMARK.read_bytes())
    interface = load_frozen("interface.json")
    require(data["interface_sha256"] == FROZEN["interface.json"] and interface["alphabet_size"] == 83
            and len(interface["probes"]) == 8 and len(interface["repairs"]) == 31 and interface["budget"] == 5,
            "Frozen interface changed")
    states = [load_state(row, data["prior_id"], interface) for row in data["heldout"]]
    dev = [load_state(row, data["prior_id"], interface) for row in data["development"]]
    return benchmark_hash, interface, states, dev


def load_state(row, prior, interface):
    context = make_context(row["phase"], interface, prior)
    require(row["phase"] in interface["phases"] and row["repair"] in interface["repairs"], "Bad phase or repair")
    require(set(row["facts"]) <= set(interface["probes"]), "Unknown probe")
    facts = {interface["probes"][name]["key"]: value for name, value in row["facts"].items()}
    responses = {name: read_response(definition, facts.get) for name, definition in interface["probes"].items()}
    initial = Transcript(interface["budget"], tuple(responses[name] for name in row["initial_probes"]))
    require(row["repair"] in planner_menus(context, initial)["repairs"], "Fixture repair is excluded at entry")
    return State(row, context, initial, responses)


def read_input(wire):
    data = json.loads(wire)
    require(set(data) == {"K_0", "T"} and canonical(data) == wire, "Noncanonical planner bytes")
    context = data["K_0"]
    symbols = tuple(Symbol(row["kind"], row["code"], row["slot"], tuple(row["diff"])) for row in data["T"])
    return context, Transcript(context["budget"], symbols)


def terminal_key(transcript):
    return canonical([asdict(symbol) for symbol in transcript.symbols])


class Optimal:
    def __init__(self, states):
        self.states = states
        self.root = defaultdict(list)
        for i, state in enumerate(states):
            self.root[planner_input(state.context, state.initial)].append(i)
        self.best = cache(self._best)
        self.root_lengths = sorted({len(state.initial.symbols) for state in states})

    def _best(self, belief, symbols):
        state = self.states[belief[0]]
        transcript = Transcript(state.context["budget"], symbols)
        menu = planner_menus(state.context, transcript)
        weights = Counter(self.states[index].data["repair"] for index in belief)
        move = min(menu["repairs"], key=lambda key: (-weights[key], key))
        best = (weights[move], 0, move)
        best_final_evidence = 0
        if best[0] == len(belief):
            return best
        for probe in menu["probes"]:
            partitions = defaultdict(list)
            for index in belief:
                partitions[self.states[index].responses[probe]].append(index)
            # A constant observation can change the exclusion state. Keep it
            # in the exact search alongside discriminative observations.
            children = [self.best(tuple(indices), symbols + (observed,)) for observed, indices in partitions.items()]
            candidate = (sum(node[0] for node in children), 1 + max(node[1] for node in children), probe)
            # For equally short one-query finishes, prefer a probe that
            # produces actionable evidence on more of its possible leaves.
            final_evidence = sum(len(group) for symbol, group in partitions.items()
                                 if symbol.code != "OK") if candidate[1] == 1 else 0
            if (candidate[0], -candidate[1], final_evidence) > (best[0], -best[1], best_final_evidence):
                best = candidate
                best_final_evidence = final_evidence
        return best

    def value(self, state):
        belief = tuple(self.root[planner_input(state.context, state.initial)])
        return self.best(belief, state.initial.symbols)

    def policy(self, wire):
        context, transcript = read_input(wire)
        for size in reversed(self.root_lengths):
            if size <= len(transcript.symbols):
                prefix = Transcript(context["budget"], transcript.symbols[:size])
                root = self.root.get(planner_input(context, prefix))
                if root:
                    break
        else:
            raise ValueError("Input outside the locked optimal tree")
        belief = tuple(root)
        for index in range(size, len(transcript.symbols)):
            _, _, probe = self.best(belief, transcript.symbols[:index])
            observed = transcript.symbols[index]
            belief = tuple(i for i in belief if self.states[i].responses[probe] == observed)
            require(belief, "Feedback diverged from the optimal tree")
        return self.best(belief, transcript.symbols)[2]


def parse_move(receipt, menus):
    if receipt.get("failure"):
        return None, receipt["failure"]
    text = receipt.get("visible_text")
    move = text.strip() if isinstance(text, str) else None
    if move not in (*menus["probes"], *menus["repairs"]):
        return None, "non_menu_text"
    return move, None


def bounded(state, policy, *, with_history=False):
    started = perf_counter_ns()
    transcript = state.initial
    start = len(transcript.symbols)
    actions = []
    events = []
    auditor = TranscriptAuditor(state.context, state.context["budget"],
                                lambda kind, **fields: events.append({"kind": kind, **fields}))
    error = None
    probe_ns = 0
    parse_ns = 0
    while True:
        menus = planner_menus(state.context, transcript)
        payload = planner_input(state.context, transcript)
        history = tuple(step["probe"] for step in actions)
        callback = (lambda wire: policy(wire, history)) if with_history else policy
        result = auditor.invoke(callback, payload, transcript)
        receipt = result if isinstance(result, dict) else {"visible_text": result}
        parse_started = perf_counter_ns()
        move, error = parse_move(receipt, menus)
        parse_ns += perf_counter_ns() - parse_started
        events.append({"kind": "planner_decision", "receipt": receipt, "menus": menus, "query_history": history,
                       "action": move, "failure": error})
        if error:
            break
        if move in menus["repairs"]:
            break
        probe_started = perf_counter_ns()
        reply = state.responses[move]
        actions.append({"probe": move, "symbol": asdict(reply)})
        transcript = transcript.append(reply)
        probe_ns += perf_counter_ns() - probe_started
    return {
        "action": move, "failure": error, "success": move == state.data["repair"],
        "actual_T": [asdict(symbol) for symbol in transcript.symbols],
        "closed_T": [asdict(symbol) for symbol in transcript.close().symbols],
        "charged_symbols": len(transcript.symbols), "initial_symbols": start,
        "active_path": actions, "events": events,
        "wall_time_ns": perf_counter_ns() - started, "probe_ns": probe_ns, "parse_ns": parse_ns,
    }


def full_signature(state):
    return (state.data["phase"], tuple(state.responses[key] for key in sorted(state.responses)))


def attach_identity(state, result, system, mode="bounded"):
    return {
        "record": "exp3_trial", "system": system, "mode": mode,
        "id": state.data["id"], "subset": state.data["subset"], "mechanism": state.data["mechanism"],
        "repair": state.data["repair"], "K_0": state.context, **result,
    }


def wire_for(state, result):
    return canonical({"K_0": state.context, "T": result["actual_T"]})


def diagnostic_path(result):
    return canonical({"initial_T": result["actual_T"][:result["initial_symbols"]],
                      "query_response_steps": result["active_path"]})


def causal_evidence(states, interface):
    """Validate provenance coverage and frozen encodability, independently of policy success."""
    allowed_codes = set(interface["codes"])
    allowed_diffs = {tuple(value) for value in interface["diff"]["allowed_values"]}
    annotated = Counter()
    for state in states:
        row = state.data
        facts, evidence = row["facts"], row["causal_probe_evidence"]
        require(set(facts) == set(interface["probes"]), f"Missing probe status: {row['id']}")
        require(isinstance(row["causal_rationale"], str) and bool(row["causal_rationale"].strip()),
                f"Missing causal rationale: {row['id']}")
        non_ok = {probe for probe, fact in facts.items() if fact["code"] != "OK"}
        require(non_ok == set(evidence) and all(isinstance(item, str) and item.strip() for item in evidence.values()),
                f"Non-OK provenance is incomplete: {row['id']}")
        for probe, fact in facts.items():
            diff = tuple(fact["changed_fields"])
            require(fact["code"] in allowed_codes and tuple(diff) in allowed_diffs
                    and (fact["code"] != "OK" or not diff)
                    and (not diff or probe in {"config", "policy"}), f"Non-canonical probe evidence: {row['id']}/{probe}")
        annotated[row["subset"]] += len(non_ok)
    return dict(annotated)


def gate(states, dev, interface):
    counts = Counter(state.data["subset"] for state in states)
    require(set(counts) == {"A", "B1", "B2"} and counts["A"] == 20 and 44 <= len(states) <= 48
            and all(12 <= counts[group] <= 14 for group in ("B1", "B2")), "Wrong locked class sizes")
    all_states = (*states, *dev)
    require(len({s.data["id"] for s in all_states}) == len(all_states)
            and len({s.data["raw_log"] for s in all_states}) == len(all_states), "Duplicated fixture or raw log")
    require({s.data["mechanism"] for s in states}.isdisjoint(s.data["mechanism"] for s in dev),
            "Development and hold-out mechanism groups overlap")
    groups = {partition: {state.data["mechanism"] for state in states if state.data["subset"] == partition}
              for partition in counts}
    require(len(groups["A"]) == 10 and len(groups["B1"]) == counts["B1"] and len(groups["B2"]) >= 10
            and sum(map(len, groups.values())) == len(set.union(*groups.values())), "Mechanism-cluster gate failed")
    causal_counts = causal_evidence(all_states, interface)
    for state in states:
        subset = state.data["subset"]
        require(len(state.initial.symbols) == (1 if subset == "B2" else 5),
                "Fixture initial sequence does not respect its class")
        require(state.data["initial_probes"][-1] == "checks" and state.initial.symbols[-1].code != "OK"
                and (subset != "B1" or state.initial.symbols[-1].code == "DENY"), "Expected failed check signal")

    prior_library = defaultdict(set)
    for state in all_states:
        prior_library[full_signature(state)].add(state.data["mechanism"])
    require(all(len(groups) == 1 for groups in prior_library.values()), "Cross-mechanism full probe template overlap")

    stress = load_frozen("cases.json")["stress"]
    stage2_signatures = set()
    for pair in stress:
        for item in pair["states"]:
            evidence = {interface["probes"][q]["key"]: value for q, value in item["evidence"].items()}
            signature = (item["phase"], tuple(read_response(interface["probes"][q], evidence.get)
                                              for q in sorted(interface["probes"])))
            stage2_signatures.add(signature)
    stage2_raw = {item["summary"] for pair in stress for item in pair["states"]}
    pairs = defaultdict(list)
    for state in states:
        if state.data["subset"] == "A":
            pairs[state.data["collision_pair"]].append(state)
    require(len(pairs) == 10, "Expected ten true collision pairs")
    certificates = []
    for name, pair in sorted(pairs.items()):
        require(len(pair) == 2 and len({state.data["mechanism"] for state in pair}) == 1, "Invalid collision cluster")
        left, right = pair
        wire = planner_input(left.context, left.initial)
        require(wire == planner_input(right.context, right.initial)
                and left.responses == right.responses and left.data["repair"] != right.data["repair"],
                "Collision must match K_0, history and every legal probe")
        require(full_signature(left) not in stage2_signatures
                and all(s.data["raw_log"] not in stage2_raw for s in pair), "Stage 2 stress pair overlap")
        certificates.append({
            "record": "collision_certificate", "pair": name, "cases": [s.data["id"] for s in pair],
            "wire_sha256": sha256(wire).hexdigest(), "K_0_T": json.loads(wire),
            "all_probe_responses": {q: asdict(symbol) for q, symbol in left.responses.items()},
            "exclusive_repairs": [s.data["repair"] for s in pair], "equal_prior_optimum": "1/2",
        })

    optimum = Optimal(states)
    optimal_results = [attach_identity(s, bounded(s, optimum.policy), "Opt_DP") for s in states]
    rule_results = [attach_identity(s, bounded(s, rule_static, with_history=True), "Rule_Static") for s in states]
    values = Counter()
    for root in optimum.root.values():
        group = {states[i].data["subset"] for i in root}
        require(len(group) == 1, "Indistinguishable entry points span subsets")
        values[group.pop()] += optimum.value(states[root[0]])[0]
    require(values == {"A": 10, "B1": counts["B1"], "B2": counts["B2"]}, "Exact DP ceiling gate failed")
    require(sum(r["success"] for r in optimal_results) == sum(values.values()), "Optimal replay misses exact DP mass")

    b1 = [s for s in states if s.data["subset"] == "B1"]
    early, final = defaultdict(set), defaultdict(set)
    for s in b1:
        early[(s.data["phase"], s.initial.symbols[:-1])].add(s.data["repair"])
        final[(s.data["phase"], s.initial.symbols[-1])].add(s.data["repair"])
    require(len(early) == counts["B1"] and all(len(labels) == 1 for labels in early.values())
            and all(len(labels) > 1 for labels in final.values()),
            "B1 early-only uniqueness or final-token ablation failed")

    min_depths = {}
    causal_paths = []
    optimal_by_id = {row["id"]: row for row in optimal_results}
    for s in states:
        if s.data["subset"] != "B2":
            continue
        group = [states[i] for i in optimum.root[planner_input(s.context, s.initial)]]
        rivals = [other for other in group if other.data["repair"] != s.data["repair"]]
        selected = next(
            (probes for depth in range(1, 4) for probes in combinations(s.responses, depth)
             if all(any(s.responses[q] != other.responses[q] for q in probes) for other in rivals)), None,
        )
        require(rivals and selected, "B2 state must need and admit one to three distinguishing probes")
        min_depths[s.data["id"]] = len(selected)
        trace = optimal_by_id[s.data["id"]]["active_path"]
        require(1 <= len(trace) <= 3, "B2 optimal path is outside the probe bound")
        candidates = group
        steps = []
        saw_causal_failure = False
        for step in trace:
            probe = step["probe"]
            before = len(candidates)
            candidates = [candidate for candidate in candidates if candidate.responses[probe] == s.responses[probe]]
            require(len(candidates) < before, f"B2 optimal probe adds no separation: {s.data['id']}/{probe}")
            evidence = s.data["causal_probe_evidence"].get(probe)
            saw_causal_failure |= bool(evidence)
            steps.append({**step, "candidates_before": before, "candidates_after": len(candidates),
                          "causal_evidence_if_non_ok": evidence})
        require(len(candidates) == 1 and saw_causal_failure, f"B2 path lacks a unique causal certificate: {s.data['id']}")
        causal_paths.append({"record": "causal_path_certificate", "case": s.data["id"], "steps": steps,
                             "minimum_distinguishing_probes": len(selected)})

    reaches = {subset: len({canonical(r["actual_T"]) for r in optimal_results if r["subset"] == subset})
               for subset in ("A", "B1", "B2")}
    distinct = len({canonical(r["actual_T"]) for r in optimal_results})
    paths = len({diagnostic_path(row) for row in optimal_results if row["subset"] == "B2"})
    require(distinct >= 32 and reaches["B1"] == counts["B1"] and reaches["B2"] == counts["B2"] and paths == counts["B2"],
            "Terminal transcript diversity gate failed")
    require(all(1 <= len(r["active_path"]) <= 3 and r["charged_symbols"] <= 5
                for r in optimal_results if r["subset"] == "B2"), "Exact replay exceeds active path limits")

    coverage = defaultdict(set)
    by_id = {state.data["id"]: state for state in states}
    for result in (*optimal_results, *rule_results):
        s = by_id[result["id"]]
        coverage[wire_for(s, result)].add(s.data["mechanism"])
    for s in dev:
        coverage[planner_input(s.context, s.initial)].add(s.data["mechanism"])
    hits = [key for key, groups in coverage.items() if len(groups) > 1]
    require(not hits, "Leave-one-mechanism exact canonical lookup leaked a terminal template")
    phase_blind = defaultdict(list)
    for row in (*optimal_results, *rule_results):
        phase_blind[canonical(row["actual_T"])].append({
            "case": row["id"], "group": row["mechanism"], "phase": row["K_0"]["phase"], "system": row["system"],
            "repair": row["repair"],
        })
    for state in dev:
        phase_blind[terminal_key(state.initial)].append({
            "case": state.data["id"], "group": state.data["mechanism"], "phase": state.data["phase"],
            "repair": state.data["repair"],
        })
    overlaps = [
        {"transcript_sha256": sha256(key).hexdigest(), "T": json.loads(key), "members": members}
        for key, members in sorted(phase_blind.items()) if len({item["group"] for item in members}) > 1
    ]
    return {
        "record": "offline_gate", "passed": not overlaps, "class_sizes": dict(counts),
        "mechanism_clusters_by_subset": {group: len(mechanisms) for group, mechanisms in groups.items()},
        "cross_subset_mechanism_overlaps": 0, "causal_non_ok_observations_annotated": causal_counts,
        "optimal_successes": dict(values), "actual_distinct_T": distinct, "distinct_T_by_subset": reaches,
        "distinct_B2_paths": paths, "B2_minimum_instance_probe_depth": min_depths,
        "distinct_B2_probe_suffixes": len({canonical(row["active_path"]) for row in optimal_results
                                          if row["subset"] == "B2"}),
        "B2_optimal_path_depths": dict(Counter(len(r["active_path"]) for r in optimal_results if r["subset"] == "B2")),
        "B1_early_only_distinct": len(early), "B1_last_only_group_count": len(final),
        "leave_one_mechanism_canonical_hits": len(hits),
        "leave_one_mechanism_full_probe_template_hits": sum(len(groups) > 1 for groups in prior_library.values()),
        "phase_blind_shared_T_count": len(overlaps), "cross_mechanism_transcript_overlaps": overlaps,
        "failure_reason": "cross_mechanism_shared_transcript_template" if overlaps else None,
        "development_cases": len(dev),
    }, certificates + causal_paths, optimal_results, rule_results
