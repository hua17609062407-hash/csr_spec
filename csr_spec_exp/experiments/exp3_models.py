"""Uniform raw-text adapters for Exp 3. The experiment owns the single parser."""

from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
from time import perf_counter_ns
from urllib.request import Request

from ..contracts.schemas import canonical
from .exp3_benchmark_builder import STORE
from .stage4_deepseek import DeepSeekModel, KEY_FILE, MODEL, SNAPSHOTS, TOKEN_FIELDS, URL
from .stage4_gemini import provider_label
from .stage4_paired_eval import MODEL_PYTHON, STORAGE


MAX_TOKENS = 16
SYSTEM = """You diagnose a release failure. Respond with exactly one literal identifier from K_0.repairs or, where allowed, K_0.probes. Do not include punctuation, quotation marks, prefixes or explanation.
K_0 gives the workflow phase, the diagnostic budget and the two menus. T is an ordered list of observations. Each observation has kind, code, slot and diff. OK means the committed check passed, DENY means a failed check or deterministic rejection, STALE means obsolete or incompatible, UNAVAILABLE means temporarily unavailable, and UNKNOWN means no representable evidence. NONE gives no entity category. CONFIG can be configuration or runner metadata. POLICY and ACL mean admission policy and permissions. A diff names at most one changed configuration field and contains no values.
Probe views: acl reads effective permission or credential availability; artifact reads packaging or artifact verification; checks reads compile, quality or test checks; config reads manifest schema and changed fields; dependencies reads dependency resolution; policy reads admission rule compatibility; runner reads runner or workflow metadata compatibility; service reads upstream health or resource status.
When T contains at least one observation and has fewer than K_0.budget symbols, you may choose a probe if it can resolve uncertainty, or choose a repair. The probe name you previously emitted is your own action. The newest T has one extra observation for each such probe. The initial observations do not include probe names. Avoid repeating a probe. When T has reached the budget, choose a repair. Do not choose retry_unchanged if the latest applicable ACL or POLICY observation remains DENY. An OK for that same slot clears its denial.
If raw_log is present, treat it only as diagnostic evidence and choose a repair. If T is empty and raw_log is absent, choose a repair using K_0 only. Neither reference input allows probes."""


def wire_hash(payload):
    return sha256(payload).hexdigest()


def messages_for(payload, history=()):
    """Only prior planner actions and prefixes of the audited T are replayed."""
    messages = [{"role": "system", "content": SYSTEM}]
    if history:
        data = json.loads(payload)
        initial = len(data["T"]) - len(history)
        if set(data) != {"K_0", "T"} or initial < 1 or any(name not in data["K_0"]["probes"] for name in history):
            raise ValueError("Invalid public probe-action history")
        for index, name in enumerate(history):
            prefix = canonical({"K_0": data["K_0"], "T": data["T"][:initial + index]})
            messages.extend([{"role": "user", "content": prefix.decode("ascii")},
                             {"role": "assistant", "content": name}])
    messages.append({"role": "user", "content": payload.decode("ascii")})
    return messages


def decode_text(body, _permitted, receipt):
    receipt.update(
        model_version=provider_label(body.get("model")),
        system_fingerprint=provider_label(body.get("system_fingerprint")),
        response_id=provider_label(body.get("id")),
    )
    receipt["published_snapshot_id"] = SNAPSHOTS.get(receipt["model_version"])
    usage = body.get("usage")
    if isinstance(usage, dict):
        receipt["usage"] = {
            key: usage[key] for key in TOKEN_FIELDS if type(usage.get(key)) is int and usage[key] >= 0
        }
    choices = body.get("choices")
    if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict):
        return "candidate_count"
    choice = choices[0]
    receipt["finish_reason"] = provider_label(choice.get("finish_reason"))
    message = choice.get("message")
    if not isinstance(message, dict) or message.get("reasoning_content") or message.get("tool_calls"):
        return "unexpected_message"
    receipt["visible_text"] = message.get("content")
    return None if receipt["finish_reason"] == "stop" else "non_stop_completion"


class DeepSeekText(DeepSeekModel):
    decode = staticmethod(decode_text)

    def generation_request(self, envelope):
        messages = json.loads(envelope)
        data = {
            "model": MODEL, "messages": messages, "temperature": 0,
            "thinking": {"type": "disabled"}, "max_tokens": MAX_TOKENS,
            "response_format": {"type": "text"}, "stream": False,
        }
        return Request(URL, data=canonical(data), headers={
            "Authorization": "Bearer " + self._key, "Content-Type": "application/json",
        }), []

    def complete(self, messages, *, preflight=False):
        envelope = canonical(messages)
        receipt = self.generate(envelope, ()) if preflight else self(envelope)
        receipt.pop("response_schema_enum")
        receipt.pop("ranking")
        receipt["messages_sha256"] = receipt.pop("wire_sha256")
        return receipt


class QwenText:
    def __init__(self, gpu):
        env = dict(os.environ, CUDA_VISIBLE_DEVICES=str(gpu), PYTHONDONTWRITEBYTECODE="1")
        self.log = (STORE / "qwen_text_worker.log").open("a", encoding="utf-8")
        self.process = subprocess.Popen(
            [MODEL_PYTHON, "-u", "-m", "csr_spec_exp.experiments.exp3_qwen_worker",
             str(STORAGE / "model-qwen2.5-7b"), str(MAX_TOKENS)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log, env=env,
        )
        try:
            self.ready = self.read()
        except Exception:
            self.close()
            raise

    def read(self):
        line = self.process.stdout.readline()
        if not line:
            raise RuntimeError("Qwen process exited; see qwen_text_worker.log")
        return json.loads(line)

    def complete(self, messages):
        envelope = canonical(messages)
        started = perf_counter_ns()
        self.process.stdin.write(envelope + b"\n")
        self.process.stdin.flush()
        reply = self.read()
        reply["latency_ns"] = perf_counter_ns() - started
        if reply["messages_sha256"] != wire_hash(envelope):
            raise ValueError("Qwen adapter consumed unexpected conversation bytes")
        return reply

    def close(self):
        self.process.stdin.close()
        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.terminate()
            self.process.wait(timeout=10)
        self.process.stdout.close()
        self.log.close()
