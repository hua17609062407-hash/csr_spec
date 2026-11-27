"""Qualify one Gemini route and repeat Stage 4 with auditable pre-inference retries."""

import argparse
from base64 import b64encode
from hashlib import sha256
from http.client import HTTPException, HTTPSConnection
import json
from pathlib import Path
import re
import socket
from time import perf_counter_ns, sleep
from urllib.parse import unquote, urlsplit
from urllib.request import getproxies

from ..contracts.schemas import Symbol, Transcript
from ..contracts.transcript_auditor import TranscriptAuditor, planner_input
from .stage2_probe_tree import load_frozen
from .stage4_gemini import GeminiModel, KEY_PATH, ROOT, URL, decode_response, provider_label, run
from .stage4_workload import planning_context


BASENAME = "stage4_frontier_v2"
PREFLIGHT_COUNT = 10
BACKOFF = (1, 2, 4)
TARGET = urlsplit(URL)


def pre_inference_rejection(status, body):
    """Recognize only provider decisions that reject admission before inference."""
    if not isinstance(body, dict) or any(key in body for key in ("candidates", "responseId")):
        return None
    usage = body.get("usageMetadata")
    if usage is not None and (
        not isinstance(usage, dict) or type(usage.get("totalTokenCount")) is not int or usage["totalTokenCount"] != 0
    ):
        return None
    error = body.get("error")
    if not isinstance(error, dict):
        return None
    message = error.get("message")
    message = message.lower() if isinstance(message, str) else ""
    if status == 400 and error.get("status") == "FAILED_PRECONDITION" and "user location is not supported" in message:
        return "provider_location_rejection"
    if status == 429 and error.get("status") == "RESOURCE_EXHAUSTED":
        details = error.get("details")
        if (isinstance(details, list) and any(
            isinstance(detail, dict) and detail.get("@type") == "type.googleapis.com/google.rpc.QuotaFailure"
            for detail in details
        )) or "quota exceeded" in message or "rate limit" in message:
            return "provider_quota_rejection"
    return None


class FixedGemini(GeminiModel):
    provider = "Gemini"
    target = TARGET
    classify_rejection = staticmethod(pre_inference_rejection)
    decode = staticmethod(decode_response)
    pre_connect_errors = (socket.gaierror, TimeoutError, ConnectionError)

    def __init__(self, key_file, proxy_file=None, *, direct=False):
        super().__init__(key_file)
        source = "direct" if direct else "https_proxy_at_process_start"
        selected = None if direct else getproxies().get("https")
        if proxy_file:
            if proxy_file.stat().st_mode & 0o077:
                raise ValueError("The proxy file must be private")
            selected = proxy_file.read_text(encoding="utf-8").strip()
            source = "explicit_proxy_file"
            if not selected:
                raise ValueError("The configured proxy file is empty")
        self.proxy = urlsplit(selected) if selected else None
        if self.proxy and (
            self.proxy.scheme != "http" or not self.proxy.hostname
            or self.proxy.path not in ("", "/") or self.proxy.query or self.proxy.fragment
        ):
            raise ValueError("The route requires a fixed HTTP CONNECT proxy URL")
        self.tunnel_headers = {}
        if self.proxy and self.proxy.username is not None:
            user = unquote(self.proxy.username)
            password = unquote(self.proxy.password or "")
            self.tunnel_headers["Proxy-Authorization"] = "Basic " + b64encode(f"{user}:{password}".encode()).decode()
        endpoint = f"{self.proxy.hostname}:{self.proxy.port or 80}" if self.proxy else "direct"
        self.route = {
            "selection": source if self.proxy or direct else "direct_no_configured_proxy",
            "proxy_endpoint_sha256": sha256(endpoint.encode()).hexdigest() if self.proxy else None,
            "origin_host": self.target.hostname,
            "upstream_verified_by": "10 independent same-route generation probes; proxy-managed public egress is not pinned by the client",
        }

    def http_once(self, request):
        attempt = {
            "http_status": None, "stage": "before_request", "provider_status": None,
            "reason": None, "zero_tokens_established": False, "token_evidence": None,
        }
        body = None
        target = self.target
        connection = (HTTPSConnection(self.proxy.hostname, self.proxy.port or 80, timeout=30) if self.proxy
                      else HTTPSConnection(target.hostname, target.port or 443, timeout=30))
        if self.proxy:
            connection.set_tunnel(target.hostname, target.port or 443, headers=self.tunnel_headers)
        started = perf_counter_ns()
        try:
            connection.connect()
            attempt["stage"] = "request_started"
            connection.request("POST", target.path, body=request.data, headers=dict(request.header_items()))
            with connection.getresponse() as response:
                attempt["stage"] = "response_headers"
                attempt["http_status"] = response.status
                body = json.load(response)
        except (OSError, HTTPException) as exc:
            if attempt["stage"] == "before_request":
                match = re.match(r"Tunnel connection failed: (\d{3})", str(exc)) if self.proxy else None
                if match:
                    attempt["proxy_http_status"] = int(match[1])
                    if attempt["proxy_http_status"] == 429 or 500 <= attempt["proxy_http_status"] <= 599:
                        attempt.update(reason="connect_tunnel_rejected", zero_tokens_established=True,
                                       token_evidence="HTTP CONNECT rejected before provider request")
                elif isinstance(exc, self.pre_connect_errors):
                    attempt.update(reason="pre_request_connection_error", zero_tokens_established=True,
                                   token_evidence="connect or TLS failed before provider HTTP request")
            attempt["transport_error_type"] = type(exc).__name__
            attempt["reason"] = attempt["reason"] or "transport_error"
        except ValueError:
            attempt["reason"] = "invalid_response_json"
        finally:
            connection.close()
            attempt["latency_ns"] = perf_counter_ns() - started

        status = attempt["http_status"]
        if status is not None and status != 200 and isinstance(body, dict):
            error = body.get("error")
            if isinstance(error, dict):
                attempt["provider_status"] = provider_label(error.get("status") or error.get("type"))
            usage = body.get("usageMetadata", body.get("usage"))
            if isinstance(usage, dict):
                tokens = usage.get("totalTokenCount", usage.get("total_tokens"))
                if type(tokens) is int:
                    attempt["reported_total_tokens"] = tokens
            admission_reason = self.classify_rejection(status, body)
            if admission_reason:
                attempt.update(reason=admission_reason, zero_tokens_established=True,
                               token_evidence="provider admission rejection")
        if status != 200 and attempt["reason"] is None:
            attempt["reason"] = "api_http_error"
        return attempt, body

    def __call__(self, payload):
        return self.generate(payload, BACKOFF)

    def generate(self, payload, backoff):
        request, permitted = self.generation_request(payload)
        attempts = []
        started = perf_counter_ns()
        for index in range(len(backoff) + 1):
            attempt, body = self.http_once(request)
            attempts.append(attempt)
            retry = index < len(backoff) and attempt["http_status"] != 200 and attempt["zero_tokens_established"]
            delay = backoff[index] if retry else 0
            attempt.update(index=index + 1, retry_reason=attempt["reason"] if retry else None, backoff_after_s=delay)
            if not retry:
                break
            sleep(delay)

        final = attempts[-1]
        receipt = {
            "wire_sha256": sha256(payload).hexdigest(), "response_schema_enum": permitted, "ranking": [],
            "http_status": final["http_status"], "provider_status": final["provider_status"],
            "attempts": len(attempts), "http_attempts": attempts,
        }
        if final["http_status"] == 200:
            if not isinstance(body, dict):
                receipt["failure"] = final["reason"] or "invalid_response_json"
            else:
                receipt["failure"] = self.decode(body, permitted, receipt)
        else:
            receipt["failure"] = final["reason"]
        receipt["latency_ns"] = perf_counter_ns() - started
        return receipt

    def preflight(self, emit):
        emit({"record": "connectivity_route", **self.route,
              "retry_policy": {"max_retries": len(BACKOFF), "exponential_backoff_seconds": BACKOFF,
                               "requires_pre_inference_evidence": True, "http_200_retry": False}})
        context = planning_context(load_frozen("interface.json"), "scoped")
        evidence = Transcript(context["budget"]).append(Symbol.observation("OK", "ACL"))
        payload = planner_input(context, evidence)
        statuses = []
        versions = set()
        qualified = 0
        for number in range(1, PREFLIGHT_COUNT + 1):
            events = []
            auditor = TranscriptAuditor(context, evidence.budget, lambda kind, **data: events.append({"kind": kind, **data}))
            receipt = auditor.invoke(lambda wire: self.generate(wire, ()), payload, evidence)
            statuses.append(receipt["http_status"])
            qualified += self.qualifies_probe(receipt)
            if receipt.get("model_version"):
                versions.add(receipt["model_version"])
            emit({"record": "connectivity_probe", "number": number, "audit": events, "receipt": receipt})
            print(f"{self.provider} connectivity {number}/{PREFLIGHT_COUNT} HTTP {receipt['http_status']}", flush=True)

        result = {
            "route": self.route, "expected_probes": PREFLIGHT_COUNT, "http_200": statuses.count(200),
            "http_statuses": statuses, "observed_model_versions": sorted(versions),
            "passed": qualified == PREFLIGHT_COUNT,
            "retry_policy": {"max_retries": len(BACKOFF), "backoff_seconds": BACKOFF},
        }
        if self.provider != "Gemini":
            result.update(qualified_probes=qualified,
                          failure_message="Preflight requires ten HTTP 200 responses with valid actions, version evidence and token usage")
        emit({"record": "connectivity_result", **result})
        return result

    @staticmethod
    def qualifies_probe(receipt):
        return receipt["http_status"] == 200


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "reports")
    parser.add_argument("--endpoint", default="http://127.0.0.1:12379")
    parser.add_argument("--key-file", type=Path, default=KEY_PATH)
    route = parser.add_mutually_exclusive_group()
    route.add_argument("--proxy-file", type=Path, help="0600 file with the authorized fixed HTTP CONNECT proxy URL")
    route.add_argument("--direct", action="store_true")
    args = parser.parse_args()
    model = FixedGemini(args.key_file, args.proxy_file, direct=args.direct)
    result = run(args, model=model, basename=BASENAME, preflight=model.preflight)
    print(f"Gemini Stage 4 v2 {result['verdict']}: {result['completed']}/{result['planned']}", flush=True)
    return 0 if result["completed"] == result["planned"] and result["error"] is None else 2


if __name__ == "__main__":
    raise SystemExit(main())
