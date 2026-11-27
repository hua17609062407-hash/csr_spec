"""Run the locked Stage 4 design through DeepSeek's non-thinking text API."""

import argparse
import json
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request

from ..contracts.schemas import Symbol, Transcript, canonical
from .stage4_gemini import ROOT, SYSTEM, provider_label, run
from .stage4_gemini_v2 import FixedGemini
from .stage4_workload import decision_menu


MODEL = "deepseek-chat"
URL = "https://api.deepseek.com/chat/completions"
KEY_FILE = Path.home() / ".config" / "csr-spec" / "deepseek_api_key"
MODEL_DOC = "https://api-docs.deepseek.com/quick_start/pricing/"
SNAPSHOTS = {"deepseek-flash": "DeepSeek-V4.1-Flash-1017"}
REQUIRED_USAGE = ("prompt_tokens", "completion_tokens", "total_tokens")
TOKEN_FIELDS = (*REQUIRED_USAGE, "prompt_cache_hit_tokens", "prompt_cache_miss_tokens", "reasoning_tokens")
DESIGN = {
    "provider": "DeepSeek", "model": MODEL, "token_fields": TOKEN_FIELDS,
    "snapshot_mapping": SNAPSHOTS, "snapshot_mapping_source": MODEL_DOC,
    "decoder": {
        "route": "POST /chat/completions",
        "temperature": 0, "thinking": {"type": "disabled"},
        "max_tokens": 16, "response_format": {"type": "text"}, "stream": False,
        "parser": "one stop completion; Unicode strip; exactly one letter in decision_menu(K_0, T)",
        "logprobs": False,
        "attempts_per_trial": "one generation with at most three proven pre-inference transport retries",
        "failure_policy": "no selected action and terminal model_error; count as neither commit nor correct abandon",
    },
}


def classify_rejection(status, body):
    if status != 429 or not isinstance(body, dict) or "choices" in body or "id" in body:
        return None
    usage = body.get("usage")
    if usage is not None and (
        not isinstance(usage, dict) or type(usage.get("total_tokens")) is not int or usage["total_tokens"] != 0
    ):
        return None
    error = body.get("error")
    if not isinstance(error, dict):
        return None
    message = error.get("message")
    message = message.lower() if isinstance(message, str) else ""
    if (error.get("type") in ("rate_limit_error", "rate_limit_exceeded")
            or any(phrase in message for phrase in ("rate limit", "concurrency limit", "too many requests"))):
        return "provider_rate_limit_rejection"
    return None


def decode_response(body, permitted, receipt):
    receipt.update(
        model_version=provider_label(body.get("model")),
        system_fingerprint=provider_label(body.get("system_fingerprint")),
        response_id=provider_label(body.get("id")),
    )
    receipt["published_snapshot_id"] = SNAPSHOTS.get(receipt["model_version"])
    usage = body.get("usage")
    if isinstance(usage, dict):
        receipt["usage"] = {
            field: usage[field] for field in TOKEN_FIELDS[:-1]
            if type(usage.get(field)) is int and usage[field] >= 0
        }
        details = usage.get("completion_tokens_details")
        if isinstance(details, dict) and type(details.get("reasoning_tokens")) is int:
            receipt["usage"]["reasoning_tokens"] = details["reasoning_tokens"]

    choices = body.get("choices")
    if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict):
        return "candidate_count"
    choice = choices[0]
    receipt["finish_reason"] = provider_label(choice.get("finish_reason"))
    if receipt["finish_reason"] != "stop":
        return "non_stop_completion"
    message = choice.get("message")
    if not isinstance(message, dict) or message.get("tool_calls") or message.get("reasoning_content"):
        return "unexpected_message"
    text = message.get("content")
    if not isinstance(text, str):
        return "invalid_visible_text"
    receipt["visible_text"] = text
    letter = text.strip()
    if letter not in permitted:
        return "non_menu_text"
    receipt["ranking"] = [letter]
    return None


class DeepSeekModel(FixedGemini):
    provider = "DeepSeek"
    target = urlsplit(URL)
    classify_rejection = staticmethod(classify_rejection)
    decode = staticmethod(decode_response)
    pre_connect_errors = (TimeoutError,)

    def generation_request(self, payload):
        data = json.loads(payload)
        if set(data) != {"K_0", "T"} or canonical(data) != payload:
            raise ValueError("DeepSeek callback requires the audited canonical payload")
        context = data["K_0"]
        symbols = tuple(Symbol(item["kind"], item["code"], item["slot"], tuple(item["diff"])) for item in data["T"])
        permitted = decision_menu(context, Transcript(context["budget"], symbols))
        body = {
            "model": MODEL,
            "messages": [{"role": "system", "content": SYSTEM},
                         {"role": "user", "content": payload.decode("ascii")}],
            "temperature": 0, "thinking": {"type": "disabled"}, "max_tokens": 16,
            "response_format": {"type": "text"}, "stream": False,
        }
        request = Request(URL, data=canonical(body), headers={
            "Authorization": "Bearer " + self._key, "Content-Type": "application/json",
        })
        return request, permitted

    @staticmethod
    def qualifies_probe(receipt):
        usage = receipt.get("usage", {})
        return (
            receipt["http_status"] == 200 and not receipt["failure"]
            and bool(receipt.get("published_snapshot_id") and receipt.get("system_fingerprint"))
            and all(field in usage for field in REQUIRED_USAGE)
            and usage["total_tokens"] == usage["prompt_tokens"] + usage["completion_tokens"]
            and usage.get("reasoning_tokens", 0) == 0
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "reports")
    parser.add_argument("--endpoint", default="http://127.0.0.1:12379")
    parser.add_argument("--key-file", type=Path, default=KEY_FILE)
    args = parser.parse_args()
    model = DeepSeekModel(args.key_file)
    result = run(args, model=model, basename="stage4_deepseek", preflight=model.preflight, provider_design=DESIGN)
    print(f"DeepSeek Stage 4 {result['verdict']}: {result['completed']}/{result['planned']}", flush=True)
    return 0 if result["completed"] == result["planned"] and result["error"] is None else 2


if __name__ == "__main__":
    raise SystemExit(main())
