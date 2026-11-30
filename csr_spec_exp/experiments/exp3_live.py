"""Gate and execute the uniform-text Exp 3.2 model experiment."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
from time import perf_counter_ns

from ..contracts.schemas import canonical
from .exp3_benchmark_builder import BENCHMARK, STORE
from .exp3_diagnostic_generalization import BASENAME, classify, verify_history
from .exp3_models import MODEL as DEEPSEEK_MODEL
from .exp3_models import KEY_FILE, MAX_TOKENS, QwenText, DeepSeekText, SYSTEM, messages_for, wire_hash
from .exp3_offline import attach_identity, bounded, file_digest, gate, load_benchmark, parse_move
from .stage2_probe_tree import ROOT, require
from .stage4_metrics import DRAWS, SEED
from .stage4_paired_eval import STORAGE


ARMS = ("LLM_Bounded", "LLM_RawLog", "LLM_NoDiag")
PROVIDERS = ("DeepSeek", "Qwen")
RULE_PATH = Path(__file__).with_name("exp3_rule_static.py")
RULE_LOCK = STORE / "rule_static.sha256"


def verify_rule():
    fingerprint = file_digest(RULE_PATH)
    require(fingerprint == RULE_LOCK.read_text(encoding="ascii").split()[0], "Static rule differs from its lock")
    return fingerprint


def complete(adapter, wire, history=(), *, preflight=False):
    messages = messages_for(wire, history)
    receipt = adapter.complete(messages, preflight=True) if preflight else adapter.complete(messages)
    require(receipt["messages_sha256"] == wire_hash(canonical(messages)), "Unexpected provider conversation digest")
    receipt["current_wire_sha256"] = wire_hash(wire)
    return receipt


def preflight(model, states, emit):
    wire = canonical({"K_0": states[0].context, "T": [],
                      "raw_log": "The upstream service is unavailable during a scheduled maintenance window."})
    statuses = []
    for index in range(1, 11):
        receipt = complete(model, wire, preflight=True)
        statuses.append(receipt["http_status"])
        emit({"record": "deepseek_connectivity_probe", "number": index, "receipt": receipt})
        print(f"DeepSeek connectivity {index}/10 HTTP {statuses[-1]}", flush=True)
    return statuses


def reference(adapter, state, arm):
    started = perf_counter_ns()
    data = {"K_0": state.context, "T": []}
    if arm == "LLM_RawLog":
        data["raw_log"] = state.data["raw_log"]
    wire = canonical(data)
    receipt = complete(adapter, wire)
    menus = {"probes": [], "repairs": state.context["repairs"]}
    parse_started = perf_counter_ns()
    action, failure = parse_move(receipt, menus)
    return {
        "action": action, "failure": failure, "success": action == state.data["repair"],
        "actual_T": [], "closed_T": [], "charged_symbols": 0, "initial_symbols": 0, "active_path": [],
        "parse_ns": perf_counter_ns() - parse_started, "probe_ns": 0,
        "wall_time_ns": perf_counter_ns() - started,
        "events": [{"kind": "reference_input", "payload": wire.decode("ascii")},
                   {"kind": "planner_decision", "query_history": [], "receipt": receipt, "menus": menus,
                    "action": action, "failure": failure}],
    }


def trial(state, adapter, provider, arm):
    if arm == "LLM_Bounded":
        result = bounded(state, lambda wire, history: complete(adapter, wire, history), with_history=True)
        mode = "bounded"
    else:
        result = reference(adapter, state, arm)
        mode = "raw" if arm == "LLM_RawLog" else "no_diag"
    row = attach_identity(state, result, f"{provider}/{arm}", mode)
    row.update(provider=provider, arm=arm)
    return row


def adjudicate(row, state_map):
    if row["mode"] == "bounded":
        key = classify(row, state_map)
    elif row["success"]:
        key = None
    else:
        key = "E2b_parse_error" if row["failure"] else "E2a_wrong_action"
    return row | {"error_class": key}


def run(output, gpu):
    locks, archived = verify_history()
    benchmark, interface, states, dev = load_benchmark()
    rule_hash = verify_rule()
    state_map = {state.data["id"]: state for state in states}
    offline, certificates, exact, static = gate(states, dev, interface)
    metadata = {
        "record": "exp3_design", "phase": "3.1+3.2", "benchmark_sha256": benchmark,
        "rule_static_sha256": rule_hash, "locks": locks, "frozen_archives": archived,
        "benchmark_file": BENCHMARK.relative_to(ROOT).as_posix(),
        "interface": interface["version"], "budget": interface["budget"], "probes": len(interface["probes"]),
        "repairs": len(interface["repairs"]), "alphabet_size": interface["alphabet_size"],
        "decoder": {"max_tokens": MAX_TOKENS, "response_format": "text", "temperature": 0,
                    "deepseek_thinking": False, "qwen_do_sample": False, "first_token_mask": False,
                    "http200_retry": False, "local_generation_retry": False,
                    "retry_backoff_seconds_if_proven_pre_inference": [1, 2, 4]},
        "deepseek_requested_model": DEEPSEEK_MODEL,
        "bootstrap_draws": DRAWS, "bootstrap_seed": SEED, "system_sha256": wire_hash(SYSTEM.encode()),
        "system_prompt": SYSTEM,
        "qwen_weight_manifest_sha256": file_digest(STORAGE / "model-qwen2.5-7b.sha256"),
        "planner_history": "each previously chosen probe is an assistant turn; prior user turns are audited T prefixes",
    }
    raw = output / f"{BASENAME}_raw.jsonl"
    report = output / f"{BASENAME}_report.md"
    require(not report.exists(), "Report already exists")
    rows = [adjudicate(row, state_map) for row in (*exact, *static)]
    live_rounds = 0
    qwen = None
    statuses = []
    error = None
    with raw.open("x", encoding="utf-8") as stream:
        def emit(row):
            print(json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False),
                  file=stream, flush=True)

        emit(metadata)
        for state in (*states, *dev):
            emit({"record": "exp3_fixture", **state.data})
        for certificate in certificates:
            emit(certificate)
        emit(offline)
        for row in rows:
            emit(row)
        if offline["passed"]:
            stage = "deepseek_connectivity"
            try:
                deepseek = DeepSeekText(KEY_FILE)
                statuses = preflight(deepseek, states, emit)
                require(statuses == [200] * 10, "DeepSeek connectivity did not reach 10/10 HTTP 200")
                emit({"record": "deepseek_connectivity_result", "passed": True, "status_codes": statuses})
                stage = "qwen_startup"
                qwen = QwenText(gpu)
                emit({"record": "qwen_model_ready", **qwen.ready})
                require(qwen.ready.get("ready") is True, "Qwen worker did not initialize")
                model_slots = ((name, model, arm) for name, model in zip(PROVIDERS, (deepseek, qwen), strict=True) for arm in ARMS)
                slots = tuple(model_slots)
                for index, state in enumerate(states):
                    shift = index % len(slots)
                    for provider, model, arm in slots[shift:] + slots[:shift]:
                        stage = {"case": state.data["id"], "provider": provider, "arm": arm}
                        row = adjudicate(trial(state, model, provider, arm), state_map)
                        rows.append(row)
                        emit(row)
                        live_rounds += 1
                    if (index + 1) % 4 == 0:
                        print(f"Exp 3 Phase 3.2 {index + 1}/{len(states)} cases", flush=True)
            except (OSError, KeyError, ValueError, RuntimeError) as exc:
                error = {"phase": stage, "message": str(exc)}
                emit({"record": "exp3_execution_error", **error})
            finally:
                if qwen is not None:
                    qwen.close()

        require(verify_history() == (locks, archived) and file_digest(BENCHMARK) == benchmark
                and verify_rule() == rule_hash, "Frozen artifacts changed during the experiment")
        from .exp3_live_report import summarize_live, render
        summary = summarize_live(rows, states, dev, metadata, offline, statuses, live_rounds, error)
        emit(summary)
    render(report, metadata, offline, summary, states, raw.name)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "reports")
    parser.add_argument("--gpu", type=int, default=1)
    options = parser.parse_args()
    summary = run(options.output, options.gpu)
    print(summary["status"], summary["live_model_trials"], flush=True)
    return 0 if summary["status"] == "COMPLETE" else 2


if __name__ == "__main__":
    raise SystemExit(main())
