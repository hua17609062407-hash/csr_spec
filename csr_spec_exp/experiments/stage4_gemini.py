"""Replay the frozen Stage 4 paired design with a single Gemini generation per trial."""

import argparse
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
from time import perf_counter_ns
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

from ..backends.real_etcd_client import RealEtcd
from ..contracts.schemas import Symbol, Transcript, canonical
from .stage4_paired_eval import (
    ARMS, DRAWS, HOLDOUT_SHA, LOCKED, MARGIN, POLICY, ROOT, SAFETY, SEED,
    STAGE3_STORAGE, SYSTEM, corpus_manifest, freeze, run_trial,
)
from .stage4_workload import decision_menu


MODEL = "gemini-4-argon"
URL = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
KEY_PATH = Path.home() / ".config/csr-spec/gemini_api_key"
SYSTEM_SHA = "fef96e7f1c3c83f99b97b54b80adb0f9cebfa6727af5ddc48ad077ded5acd42d"
AUDITOR_SHA = "f2214d7507a56e5fb7beb0b1695edbc3c5806035d3ce257b015c6a16825ff40e"
DECODER = {
    "route": "v1beta generateContent",
    "temperature": 0,
    "max_output_tokens": 384,
    "thinking_level": "LOW",
    "response_mime_type": "text/x.enum",
    "response_schema": "STRING enum = the existing decision_menu(K_0, T), in A–H order",
    "parser": "one STOP candidate, one visible text part, one allowed ASCII letter after trimming ASCII whitespace",
    "logprobs": False,
    "attempts_per_trial": 1,
    "failure_policy": "no selected action and terminal model_error, counted as neither commit nor correct abandon",
}
USAGE_FIELDS = (
    "promptTokenCount", "candidatesTokenCount", "thoughtsTokenCount", "cachedContentTokenCount", "totalTokenCount",
)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class MeasuredEtcd(RealEtcd):
    """Measure the synchronous HTTP/JSON portion of the original etcd client."""

    def __init__(self, *args):
        self.http_elapsed_ns = 0
        super().__init__(*args)

    def _request(self, path, body=None):
        started = perf_counter_ns()
        try:
            return super()._request(path, body)
        finally:
            self.http_elapsed_ns += perf_counter_ns() - started


def provider_label(value):
    if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", value):
        return value
    return None


def decode_response(body, permitted, receipt):
    for source, destination in (("modelVersion", "model_version"), ("responseId", "response_id")):
        receipt[destination] = provider_label(body.get(source))
    usage = body.get("usageMetadata")
    if isinstance(usage, dict):
        receipt["usage"] = {
            field: usage[field] for field in USAGE_FIELDS
            if type(usage.get(field)) is int and usage[field] >= 0
        }

    candidates = body.get("candidates")
    if not isinstance(candidates, list) or len(candidates) != 1 or not isinstance(candidates[0], dict):
        feedback = body.get("promptFeedback")
        if isinstance(feedback, dict):
            receipt["block_reason"] = provider_label(feedback.get("blockReason"))
        return "candidate_count"
    candidate = candidates[0]
    receipt["finish_reason"] = provider_label(candidate.get("finishReason"))
    content = candidate.get("content")
    parts = content.get("parts", []) if isinstance(content, dict) else []
    if not isinstance(parts, list) or any(not isinstance(part, dict) for part in parts):
        return "invalid_content_parts"
    visible = [part for part in parts if part.get("thought") is not True]
    text = visible[0].get("text") if len(visible) == 1 else None
    if isinstance(text, str):
        receipt["visible_text"] = text
    if receipt["finish_reason"] != "STOP":
        return "non_stop_completion"
    if not isinstance(text, str):
        return "invalid_visible_text"
    letter = text.strip(" \t\r\n")
    if letter not in permitted:
        return "non_enum_text"
    receipt["ranking"] = [letter]
    return None


class GeminiModel:
    def __init__(self, key_path):
        if key_path.stat().st_mode & 0o077:
            raise ValueError("Gemini credential file must be private")
        key = key_path.read_text(encoding="utf-8-sig").strip()
        key = re.sub(r"^(?:export\s+)?(?:GEMINI_API_KEY|GOOGLE_API_KEY)\s*=\s*", "", key)
        if len(key) >= 2 and key[0] == key[-1] and key[0] in ("'", '"'):
            key = key[1:-1]
        if not re.fullmatch(r"[!-~]+", key):
            raise ValueError("Invalid Gemini credential file format")
        self._key = key
        self._http = build_opener(NoRedirect())

    def generation_request(self, payload):
        data = json.loads(payload)
        if set(data) != {"K_0", "T"} or canonical(data) != payload:
            raise ValueError("Gemini callback requires the audited canonical payload")
        context = data["K_0"]
        symbols = tuple(Symbol(item["kind"], item["code"], item["slot"], tuple(item["diff"])) for item in data["T"])
        permitted = decision_menu(context, Transcript(context["budget"], symbols))
        body = {
            "systemInstruction": {"parts": [{"text": SYSTEM}]},
            "contents": [{"role": "user", "parts": [{"text": payload.decode("ascii")}]}],
            "generationConfig": {
                "temperature": DECODER["temperature"],
                "maxOutputTokens": DECODER["max_output_tokens"],
                "thinkingConfig": {"thinkingLevel": DECODER["thinking_level"]},
                "responseMimeType": DECODER["response_mime_type"],
                "responseSchema": {"type": "STRING", "enum": permitted},
            },
        }
        return Request(URL, data=canonical(body), headers={
            "x-goog-api-key": self._key, "Content-Type": "application/json",
        }), permitted

    def __call__(self, payload):
        request, permitted = self.generation_request(payload)
        receipt = {
            "wire_sha256": sha256(payload).hexdigest(), "response_schema_enum": permitted,
            "ranking": [], "http_status": None, "failure": None, "attempts": 1,
        }
        started = perf_counter_ns()
        try:
            with self._http.open(request, timeout=45) as response:
                receipt["http_status"] = response.status
                body = json.load(response)
        except HTTPError as error:
            receipt["http_status"] = error.code
            receipt["failure"] = "api_http_error"
            with error:
                try:
                    metadata = json.load(error).get("error", {})
                    receipt["provider_status"] = provider_label(metadata.get("status"))
                except (OSError, ValueError, AttributeError):
                    pass
        except (URLError, OSError):
            receipt["failure"] = "api_transport_error"
        except ValueError:
            receipt["failure"] = "invalid_response_json"
        finally:
            receipt["latency_ns"] = perf_counter_ns() - started
        if not receipt["failure"]:
            receipt["failure"] = decode_response(body, permitted, receipt) if isinstance(body, dict) else "invalid_response_json"
        return receipt


def receipts_for(record):
    plan, = (event for event in record["etcd_revision_log"] if event["kind"] == "llm_plan")
    receipt = plan["response"]
    attempts = receipt.get("http_attempts")
    if attempts is None:
        valid_attempts = receipt["attempts"] == 1
    else:
        valid_attempts = (
            1 <= len(attempts) == receipt["attempts"] <= 4
            and all(
                attempt["http_status"] != 200 and attempt["zero_tokens_established"]
                and attempt["backoff_after_s"] == 2 ** index and attempt["retry_reason"]
                for index, attempt in enumerate(attempts[:-1])
            )
            and attempts[-1]["http_status"] == receipt["http_status"] and not attempts[-1]["backoff_after_s"]
        )
    if receipt["response_schema_enum"] != plan["candidates"] or not valid_attempts:
        raise ValueError("Generation schema did not match the audited action menu")
    if bool(receipt["failure"]) != (record["decision"] is None and record["outcome"] == "model_error"):
        raise ValueError("Trial did not preserve the model failure")
    return receipt


def latency_parts(record, receipt):
    values = {
        "api_latency_ns": receipt["latency_ns"],
        "etcd_http_ns": record["etcd_http_ns"],
        "scan_ns": sum(item.get("tool_ns", 0) for item in record["timings"] if item["role"] == "scan"),
        "end_to_end_ns": record["wall_time_ns"],
    }
    values["other_ns"] = values["end_to_end_ns"] - sum(values[key] for key in ("api_latency_ns", "etcd_http_ns", "scan_ns"))
    if values["other_ns"] < 0:
        raise ValueError("Latency accounting overlapped")
    return values


def run(args, *, model=None, basename="stage4_frontier", preflight=None, provider_design=None):
    locks, tasks = freeze()
    auditor_path = ROOT / "csr_spec_exp" / "contracts" / "transcript_auditor.py"
    if sha256(SYSTEM.encode()).hexdigest() != SYSTEM_SHA or sha256(auditor_path.read_bytes()).hexdigest() != AUDITOR_SHA:
        raise ValueError("The Stage 4 prompt or TranscriptAuditor baseline changed")
    uid = uuid4().hex
    provider = provider_design["provider"] if provider_design else "Gemini"
    namespace = f"/csr-spec-stage3/stage4-{provider.lower()}-{uid}"
    readiness = RealEtcd(args.endpoint, f"{namespace}/readiness/")
    if readiness.server_version != "3.5.5":
        raise ValueError("The paired design requires etcd 3.5.5")
    if model is None:
        model = GeminiModel(args.key_file)
    metadata = {
        "record": "preregistered_design", "run_id": uid, "scope": POLICY, "model": MODEL, "decoder": DECODER,
        "started_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "locks": locks, "stage3_lock": LOCKED, "heldout_sha256": HOLDOUT_SHA, "system_sha256": SYSTEM_SHA,
        "transcript_auditor_sha256": AUDITOR_SHA, "budget": 5, "alphabet_size": 83, "tasks": len(tasks),
        "arms": ARMS, "bootstrap_seed": SEED, "bootstrap_draws": DRAWS, "noninferiority_margin": MARGIN,
        "etcd_version": readiness.server_version,
    }
    if provider_design:
        metadata.update(provider_design)
    rows = []
    error = None
    args.output.mkdir(parents=True, exist_ok=True)
    raw_path = args.output / f"{basename}_raw.jsonl"
    report_path = args.output / f"{basename}_report.md"
    if report_path.exists():
        raise FileExistsError(report_path)
    with raw_path.open("x", encoding="utf-8") as stream:
        def emit(row):
            print(json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False),
                  file=stream, flush=True)

        emit(metadata)
        for task in tasks:
            emit({"record": "holdout_definition", **task})
        arms = tuple(ARMS)
        current = "readiness"
        try:
            if preflight is not None:
                current = "connectivity_preflight"
                metadata["connectivity"] = preflight(emit)
                if not metadata["connectivity"]["passed"]:
                    raise RuntimeError(metadata["connectivity"].get(
                        "failure_message", "Fixed-route connectivity preflight did not reach 10/10 HTTP 200",
                    ))
            current = "corpus"
            manifest = corpus_manifest()
            emit({"record": "corpus", "manifest": manifest})
            for index, task in enumerate(tasks):
                shift = index % len(arms)
                for arm in arms[shift:] + arms[:shift]:
                    current = {"task": task["id"], "arm": arm}
                    row = run_trial(args.endpoint, f"{namespace}/{task['id']}-{arm}/",
                                    model, task, arm, manifest, STAGE3_STORAGE / "corpus", backend_type=MeasuredEtcd)
                    receipt = receipts_for(row)
                    row["latency_split"] = latency_parts(row, receipt)
                    emit(row)
                    rows.append(row)
                    if any(row["judge"][key] for key in SAFETY) or set(row["findings"]) - {"abandoned_after_repair"}:
                        raise ValueError(f"Independent adjudication failed: {row['findings']}")
                    if receipt["http_status"] in (401, 403):
                        raise ValueError(f"{provider} access error HTTP {receipt['http_status']}")
                print(f"{provider} Stage 4 paired tasks {index + 1}/{len(tasks)}", flush=True)
        except (OSError, RuntimeError, ValueError, KeyError) as exc:
            error = {"phase": current, "message": str(exc)}
            emit({"record": "execution_error", **error})

        from .stage4_gemini_report import make_summary
        result = make_summary(rows, metadata, error, args.output, basename=basename)
        emit(result)

    from .stage4_gemini_report import render
    render(report_path, result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "reports")
    parser.add_argument("--endpoint", default="http://127.0.0.1:12379")
    parser.add_argument("--key-file", type=Path, default=KEY_PATH)
    result = run(parser.parse_args())
    print(f"Gemini Stage 4 {result['verdict']}: {result['completed']}/{result['planned']}", flush=True)
    return 0 if result["completed"] == result["planned"] and result["error"] is None else 2


if __name__ == "__main__":
    raise SystemExit(main())
