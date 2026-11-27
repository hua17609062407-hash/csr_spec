"""One-decision DeepSeek adapter for the frozen Stage 4 bytes interface."""
from hashlib import sha256
import json
import math
import os
import re
from time import perf_counter_ns
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from ..contracts.schemas import Symbol, Transcript, canonical
from .stage4_llm_worker import SYSTEM
from .stage4_workload import decision_menu


API_ROOT = "https://api.deepseek.com"
MODEL_ID = "deepseek-v4-pro"
PUBLISHED_SNAPSHOT = "DeepSeek-V4-Pro-0813"
DOCUMENTATION = "https://api-docs.deepseek.com/quick_start/pricing/"
LETTERS = "ABCDEFGH"


class FrontierUnavailable(RuntimeError):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def api_key(name):
    if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", name):
        raise ValueError("Invalid environment variable name")
    value = os.environ.get(name, "").strip()
    if not value:
        raise FrontierUnavailable(f"Environment variable {name} is not exported to this process")
    if "\r" in value or "\n" in value:
        raise FrontierUnavailable(f"Environment variable {name} contains an invalid API credential")
    return value


def token_scores(choice):
    try:
        position, = choice["logprobs"]["content"]
    except (KeyError, TypeError, ValueError) as exc:
        raise FrontierUnavailable("API did not return one first-token logprob with its alternatives") from exc
    scores = {}
    for item in [position, *position.get("top_logprobs", [])]:
        token = item.get("token")
        score = item.get("logprob")
        if (isinstance(token, str) and len(token) == 1 and token in LETTERS
                and item.get("bytes") in (None, [ord(token)])
                and isinstance(score, (int, float)) and math.isfinite(score) and score > -9999.0):
            if token in scores and abs(scores[token] - score) > 1e-6:
                raise FrontierUnavailable("API reported inconsistent scores for the same action token")
            scores[token] = score
    return scores


def input_menu(payload):
    data = json.loads(payload)
    context = data["K_0"]
    values = tuple(Symbol(item["kind"], item["code"], item["slot"], tuple(item["diff"])) for item in data["T"])
    if canonical(data) != payload or set(data) != {"K_0", "T"}:
        raise FrontierUnavailable("Model transport request is not the audited canonical input")
    return decision_menu(context, Transcript(context["budget"], values))


def response_receipt(payload, body, elapsed_ns):
    model = body.get("model")
    if model not in (MODEL_ID, PUBLISHED_SNAPSHOT, PUBLISHED_SNAPSHOT.lower()):
        raise FrontierUnavailable("Unexpected model identifier in the DeepSeek response")
    fingerprint = body.get("system_fingerprint")
    if not isinstance(fingerprint, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", fingerprint):
        raise FrontierUnavailable("API returned no verifiable deployment fingerprint")
    usage = body.get("usage")
    token_fields = ("prompt_tokens", "completion_tokens", "total_tokens")
    if not isinstance(usage, dict) or any(type(usage.get(key)) is not int or usage[key] < 0 for key in token_fields):
        raise FrontierUnavailable("API response does not contain valid usage counters")
    if usage["completion_tokens"] != 1 or usage["total_tokens"] != usage["prompt_tokens"] + 1:
        raise FrontierUnavailable("API did not report a single non-thinking output token")
    try:
        choice, = body["choices"]
    except (KeyError, TypeError, ValueError) as exc:
        raise FrontierUnavailable("API response did not contain exactly one completion") from exc
    if choice.get("message", {}).get("reasoning_content") or choice.get("finish_reason") in ("content_filter", "tool_calls"):
        raise FrontierUnavailable("Unexpected reasoning, moderation, or tool action from the API")
    response_id = body.get("id")
    if not isinstance(response_id, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", response_id):
        raise FrontierUnavailable("API returned no usable response ID")
    scores = token_scores(choice)
    ranking = sorted(scores, key=lambda letter: (-scores[letter], letter))
    permitted = input_menu(payload)
    if not set(ranking).intersection(permitted):
        raise FrontierUnavailable("No permitted A–H token is observable in the first-token top-20; no score was substituted")
    return {
        "wire_sha256": sha256(payload).hexdigest(), "ranking": ranking, "scores": scores,
        "unobserved_letters": [letter for letter in LETTERS if letter not in scores],
        "latency_ns": elapsed_ns, "usage": {key: usage[key] for key in token_fields},
        "cache_tokens": {key: usage[key] for key in ("prompt_cache_hit_tokens", "prompt_cache_miss_tokens")
                         if type(usage.get(key)) is int and usage[key] >= 0},
        "api_response_id": response_id, "api_model_id": model, "published_snapshot": PUBLISHED_SNAPSHOT,
        "system_fingerprint": fingerprint, "finish_reason": choice.get("finish_reason"),
    }


class DeepSeekModel:
    """Matches the existing model(payload) callback without modifying its input."""

    def __init__(self, key_name):
        self._key = api_key(key_name)
        self._http = build_opener(NoRedirect())
        self.fingerprints = set()
        self.receipts = []

    def _request(self, payload):
        request = Request(API_ROOT + "/chat/completions", data=canonical(payload), headers={
            "Authorization": "Bearer " + self._key, "Content-Type": "application/json",
        })
        try:
            with self._http.open(request, timeout=45) as response:
                return json.load(response)
        except HTTPError as error:
            raise FrontierUnavailable(f"DeepSeek chat completions returned HTTP {error.code}") from None
        except (URLError, OSError, ValueError):
            raise FrontierUnavailable("DeepSeek chat completions transport or JSON response failed") from None

    def __call__(self, payload):
        input_menu(payload)
        request = {
            "model": MODEL_ID,
            "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": payload.decode("ascii")}],
            "temperature": 0,
            "thinking": {"type": "disabled"},
            "max_tokens": 1,
            "logprobs": True,
            "top_logprobs": 20,
            "stream": False,
        }
        start = perf_counter_ns()
        body = self._request(request)
        elapsed = perf_counter_ns() - start
        receipt = response_receipt(payload, body, elapsed)
        self.receipts.append(receipt)
        self.fingerprints.add(receipt["system_fingerprint"])
        if len(self.fingerprints) != 1:
            raise FrontierUnavailable("Provider deployment fingerprint changed during the run")
        return receipt
