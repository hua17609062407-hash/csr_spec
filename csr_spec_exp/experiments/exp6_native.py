"""Role A. Run only native CLI verdicts and document-derived expectations."""

from contextlib import contextmanager
import json
import os
import re
import socket
import subprocess
from time import monotonic, perf_counter_ns, sleep
from urllib.parse import urlencode, urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from .exp6_fixtures import DATA, IMAGE, INPUTS, KEYS, KYVERNO, MANIFEST_TYPE, REGISTRY, REPOSITORY, ROOT, STORE, TOOLS
from .exp6_fixtures import child_environment, emit, images, read, require, sha
from .exp6_integrity import verify


OUTPUT = STORE / "native_raw.jsonl"
RUNTIME = STORE / "native_registry"


def execute(args, env):
    argv = list(map(str, args))
    start = perf_counter_ns()
    try:
        result = subprocess.run(argv, cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                                capture_output=True, text=True, errors="replace", timeout=75)
        receipt = {"exit_code": result.returncode, "stdout": result.stdout, "stderr": result.stderr}
    except subprocess.TimeoutExpired as error:
        receipt = {"exit_code": None, "stdout": (error.stdout or b"").decode(errors="replace"),
                   "stderr": (error.stderr or b"").decode(errors="replace"), "error": "timeout"}
    return {"command": argv, "elapsed_ms": (perf_counter_ns() - start) / 1e6, **receipt}


class Registry:
    def __init__(self):
        self.http = build_opener(ProxyHandler({}))

    def request(self, path, method="GET", data=None, content_type=None):
        headers = {"Accept": MANIFEST_TYPE}
        if content_type:
            headers["Content-Type"] = content_type
        with self.http.open(Request("http://" + REGISTRY + path, data, headers, method=method), timeout=3) as response:
            return response.status, response.headers

    def upload(self, label, config, manifest):
        status, headers = self.request(f"/v2/{REPOSITORY}/blobs/uploads/", "POST", b"")
        location = urlsplit(headers["Location"])
        require(status == 202 and location.path.startswith(f"/v2/{REPOSITORY}/blobs/uploads/"), "Unexpected upload receipt")
        config_digest = "sha256:" + sha(config)
        query = "&".join(filter(None, (location.query, urlencode({"digest": config_digest}))))
        status, headers = self.request(location.path + "?" + query, "PUT", config, "application/octet-stream")
        require(status == 201 and headers["Docker-Content-Digest"] == config_digest, "Unexpected config blob receipt")
        self.tag(label, manifest)

    def tag(self, name, manifest):
        status, headers = self.request(f"/v2/{REPOSITORY}/manifests/{name}", "PUT", manifest, MANIFEST_TYPE)
        require(status == 201 and headers["Docker-Content-Digest"] == "sha256:" + sha(manifest), "Unexpected image receipt")

    def resolve(self):
        status, headers = self.request(f"/v2/{REPOSITORY}/manifests/release", "HEAD")
        require(status == 200 and bool(headers["Docker-Content-Digest"]), "Registry could not resolve release tag")
        return headers["Docker-Content-Digest"]


@contextmanager
def registry_session(env):
    RUNTIME.mkdir(mode=0o700)
    settings = RUNTIME / "registry.yaml"
    settings.write_text("version: 0.1\nhttp:\n  addr: 127.0.0.1:5000\nstorage:\n"
                        f"  filesystem:\n    rootdirectory: {RUNTIME / 'storage'}\n", encoding="utf-8")
    log = RUNTIME / "registry.log"
    with log.open("x", encoding="utf-8") as stream:
        server = subprocess.Popen([TOOLS / "registry", "serve", settings], env=env,
                                  stdin=subprocess.DEVNULL, stdout=stream, stderr=stream)
        try:
            registry = Registry()
            deadline = monotonic() + 10
            while True:
                try:
                    require(registry.request("/v2/")[0] == 200, "Registry ping did not return HTTP 200")
                    break
                except OSError:
                    if monotonic() > deadline or server.poll() is not None:
                        raise
                    sleep(0.1)
            yield registry
        finally:
            if server.poll() is None:
                server.terminate()
                try:
                    server.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()


def parse(output, policy):
    decoder = json.JSONDecoder()
    reports = []
    for match in re.finditer(r"(?m)^\{", output):
        try:
            record, _ = decoder.raw_decode(output[match.start():])
        except ValueError:
            continue
        if isinstance(record, dict) and record.get("kind") in ("ClusterReport", "ClusterPolicyReport", "PolicyReport"):
            reports.append(record)
    results = [item for report in reports for item in report.get("results", [])
               if item["policy"] == policy and item["rule"] == policy]
    statuses = {item["result"] for item in results}
    if not statuses or not statuses <= {"pass", "skip", "fail"}:
        return "INVALID", reports, results
    return next(status for status in ("fail", "pass", "skip") if status in statuses), reports, results


def evaluate(stream, step, expected, env, policy, resource, *flags, registry=None, image=None):
    prefix = policy.removesuffix(".yaml")
    policy_name = {"image_trusted": "signed-image", "image_rotated": "signed-image",
                   "replicas": "max-replicas", "window": "release-window"}[prefix]
    before_digest = registry.resolve() if registry else None
    receipt = execute([KYVERNO, "apply", INPUTS / policy, "--resource", INPUTS / resource, "--policy-report",
                       "--output-format", "json", "--remove-color", *flags], env)
    after_digest = registry.resolve() if registry else None
    result, reports, details = parse(receipt["stdout"], policy_name)
    admission = ("allow" if receipt["exit_code"] == 0 and result in ("pass", "skip") else
                 "deny" if receipt["exit_code"] == 1 and result == "fail" else "INVALID")
    require_ok = not registry or (image == before_digest == after_digest)
    record = {"record": "exp6_native_trial", "step": step, "expected": expected[step], "native_report": result,
              "admission": admission, "reports": reports, "rule_results": details, "registry_digest_before": before_digest,
              "registry_digest_after": after_digest, "expected_image_digest": image,
              "matches_expectation": require_ok and admission == expected[step]["admission"]
              and result == expected[step]["report"], **receipt}
    emit(stream, record)
    return record["matches_expectation"]


def artifact_cases(stream, expected, env):
    ids = read(INPUTS / "identities.json")["digests"]
    with registry_session(env) as registry:
        manifest = {}
        for label, config, blob in images():
            registry.upload(label.lower(), config, blob)
            manifest[label] = blob
        key_env = env | {"COSIGN_PASSWORD": (KEYS / "cosign_password").read_text(encoding="ascii")}
        signature = execute([TOOLS / "cosign", "sign", "--key", KEYS / "trusted.key", "--allow-http-registry",
                             "--tlog-upload=false", "--yes", IMAGE + "@" + ids["D0"]], key_env)
        emit(stream, {"record": "exp6_cosign_sign_D0", **signature})
        require(signature["exit_code"] == 0, "Local signing failed")
        for step, label, policy in (
            ("K01_initial", "D0", "image_trusted.yaml"),
            ("K01_changed", "D1", "image_trusted.yaml"),
            ("K01_restored", "D0", "image_trusted.yaml"),
            ("K02_rotated", "D0", "image_rotated.yaml"),
        ):
            if step != "K02_rotated":
                registry.tag("release", manifest[label])
            yield evaluate(stream, step, expected, env, policy, "pod_release.yaml", "--registry",
                           registry=registry, image=ids[label])


def other_cases(stream, expected, env):
    for step, resource in (("K03_staging_4", "staging_4.yaml"), ("K03_staging_5", "staging_5.yaml"),
                           ("K04_staging_8", "staging_8.yaml"), ("K04_prod_4", "prod_4.yaml"),
                           ("K06_repeat_1", "staging_4.yaml"), ("K06_repeat_2", "staging_4.yaml")):
        yield evaluate(stream, step, expected, env, "replicas.yaml", resource, "--exception", INPUTS / "exception.yaml")
    for step, status in (("K05_initial_open", "OPEN"), ("K05_closed", "CLOSED"), ("K05_reopened", "OPEN")):
        yield evaluate(stream, step, expected, env, "window.yaml", "staging_3.yaml",
                       "--values-file", INPUTS / f"window_{status}.yaml")


def run():
    require([name for _, name in socket.if_nameindex()] == ["lo"], "Role A must run in a loopback-only network")
    lock = verify("A")
    expected = read(DATA / "native_expectations.json")
    env = child_environment()
    results, errors = [], []
    with OUTPUT.open("x", encoding="utf-8") as stream:
        emit(stream, {"record": "exp6_native_design", "freeze_sha256": lock, "expectations": expected})
        for tool, command in (("kyverno", [KYVERNO, "version"]), ("cosign", [TOOLS / "cosign", "version"]),
                              ("registry", [TOOLS / "registry", "--version"])):
            receipt = execute(command, env)
            emit(stream, {"record": "exp6_tool_version", "tool": tool, **receipt})
            if receipt["exit_code"] != 0 or (tool == "kyverno" and "1.18.2" not in receipt["stdout"]):
                errors.append(f"Unexpected {tool} version response")
        for batch in (artifact_cases, other_cases):
            try:
                results.extend(batch(stream, expected, env))
            except (OSError, ValueError, KeyError, TypeError) as error:
                errors.append(f"{batch.__name__}: {type(error).__name__}: {error}")
                emit(stream, {"record": "exp6_native_error", "detail": errors[-1]})
        emit(stream, {"record": "exp6_native_summary", "attempted": len(results), "matched": sum(results), "errors": errors,
                      "frozen_reverified": verify("A") == lock})
    print(f"Exp 6 Role A matched {sum(results)}/{len(results)}, problems={len(errors)}", flush=True)


if __name__ == "__main__":
    run()
