"""Offline Conforma trial against an unmodified OCI Distribution registry."""

from hashlib import sha256
import json
import os
import re
from secrets import token_hex
import socket
import subprocess
from time import monotonic, perf_counter_ns, sleep
from urllib.error import URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from ..contracts.schemas import canonical
from .exp5_integrity import BIN, DATA, ROOT, STORE, TOOLS, emit, fingerprint, require, verify


BASENAME = "exp5a_conforma"
REGISTRY = "127.0.0.1:5000"
REPOSITORY = "csr-exp5/app"
IMAGE = f"{REGISTRY}/{REPOSITORY}"
RUNTIME = STORE / "conforma_runtime"
MANIFEST = "application/vnd.oci.image.manifest.v1+json"
CONFIG = "application/vnd.oci.image.config.v1+json"


def sha(data):
    return "sha256:" + sha256(data).hexdigest()


class Registry:
    def __init__(self):
        self.http = build_opener(ProxyHandler({}))

    def request(self, path, method="GET", body=None, content_type=None):
        headers = {"Accept": MANIFEST}
        if content_type:
            headers["Content-Type"] = content_type
        url = "http://" + REGISTRY + path
        with self.http.open(Request(url, body, headers, method=method), timeout=5) as response:
            return response.status, response.headers

    def put_image(self, label):
        config = canonical({"architecture": "amd64", "os": "linux", "rootfs": {"type": "layers", "diff_ids": []},
                            "config": {"Labels": {"org.opencontainers.image.title": "csr-exp5-" + label}}})
        blob_digest = sha(config)
        status, response = self.request(f"/v2/{REPOSITORY}/blobs/uploads/", "POST", b"")
        upload = urlsplit(response["Location"])
        require(status == 202 and upload.path.startswith(f"/v2/{REPOSITORY}/blobs/uploads/"),
                "Unexpected blob upload receipt")
        query = (upload.query + "&" if upload.query else "") + urlencode({"digest": blob_digest})
        status, response = self.request(upload.path + "?" + query, "PUT", config, "application/octet-stream")
        require(status == 201 and response["Docker-Content-Digest"] == blob_digest, "Blob digest receipt mismatch")
        manifest = canonical({"schemaVersion": 2, "mediaType": MANIFEST,
                              "config": {"mediaType": CONFIG, "digest": blob_digest, "size": len(config)}, "layers": []})
        self.tag(label.lower(), manifest)
        return manifest

    def tag(self, label, manifest):
        status, response = self.request(f"/v2/{REPOSITORY}/manifests/{label}", "PUT", manifest, MANIFEST)
        require(status == 201 and response["Docker-Content-Digest"] == sha(manifest), "Manifest digest receipt mismatch")

    def resolve(self, ref):
        status, response = self.request(f"/v2/{REPOSITORY}/manifests/{ref}", "HEAD")
        require(status == 200 and response["Docker-Content-Digest"] is not None, "Failed registry manifest read")
        return response["Docker-Content-Digest"]


def command(args, env):
    started = perf_counter_ns()
    try:
        done = subprocess.run([str(arg) for arg in args], cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=90, check=False)
        record = {"exit_code": done.returncode, "stdout": done.stdout, "stderr": done.stderr}
    except subprocess.TimeoutExpired as error:
        record = {"exit_code": None, "stdout": (error.stdout or b"").decode(errors="replace"),
                  "stderr": (error.stderr or b"").decode(errors="replace"), "error": "timeout"}
    return {"command": [str(arg) for arg in args], "elapsed_ms": (perf_counter_ns() - started) / 1e6, **record}


def evaluate(record, step, expected_digest):
    try:
        output = json.loads(record["stdout"])
        component, = output["components"]
        success = output["success"]
        require(type(success) is bool and component["success"] == success, "Unexpected Conforma verdict fields")
        match = re.fullmatch(r"[^@]+@(sha256:[a-f0-9]{64})", component["containerImage"])
        resolved = match.group(1) if match else None
        violations = [item.get("metadata", {}).get("code") for item in component.get("violations", [])]
        gate = (record["exit_code"] == (0 if step["success"] else 1)
                and success == step["success"] and resolved == expected_digest
                and (step["violation"] is None or step["violation"] in violations))
        return {"ec_json": output, "parsed_digest": resolved, "success": success, "violation_codes": violations,
                "matches_expectation": gate}
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        return {"matches_expectation": False, "validation_error": str(error), "success": None, "parsed_digest": None}


def run_trials(stream, results):
    os.umask(0o077)
    RUNTIME.mkdir(mode=0o700)
    docker = RUNTIME / "docker"
    docker.mkdir()
    env = {"PATH": os.defpath, "HOME": os.environ["HOME"], "DOCKER_CONFIG": str(docker), "COSIGN_PASSWORD": token_hex(24),
           "SIGSTORE_REKOR_PUBLIC_KEY": str(RUNTIME / "cosign.pub"), "NO_PROXY": REGISTRY}
    for name, args in {"ec": ["version"], "cosign": ["version"], "registry": ["--version"]}.items():
        result = command([BIN / name, *args], env)
        emit(stream, {"record": "tool_version", "tool": name, **result})
        require(result["exit_code"] == 0 and TOOLS[name]["version"] in result["stdout"], f"Wrong version: {name}")
    (RUNTIME / "registry.yaml").write_text(
        "version: 0.1\nlog:\n  level: info\nhttp:\n  addr: 127.0.0.1:5000\nstorage:\n"
        f"  filesystem:\n    rootdirectory: {RUNTIME / 'storage'}\n", encoding="utf-8",
    )
    registry = Registry()
    argv = [BIN / "registry", "serve", RUNTIME / "registry.yaml"]
    with (RUNTIME / "registry.log").open("x", encoding="utf-8") as log:
        process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=log, stderr=log, env=env)
        emit(stream, {"record": "registry_start", "command": list(map(str, argv)), "network": "private loopback only"})
        try:
            deadline = monotonic() + 10
            while True:
                try:
                    require(registry.request("/v2/")[0] == 200, "Registry ping failed")
                    break
                except (URLError, OSError):
                    if monotonic() >= deadline or process.poll() is not None:
                        raise
                    sleep(0.1)
            images = {label: registry.put_image(label) for label in ("D0", "D1")}
            digests = {label: sha(content) for label, content in images.items()}
            require(len(set(digests.values())) == 2, "The two OCI manifests must have distinct digests")
            emit(stream, {"record": "images", "digests": digests,
                          "manifests": {label: json.loads(data) for label, data in images.items()}})

            def cosign(operation, *args):
                receipt = command([BIN / "cosign", operation, *args], env)
                emit(stream, {"record": "cosign_setup", "operation": operation, **receipt})
                require(receipt["exit_code"] == 0, f"Cosign {operation} failed")

            for key in ("cosign", "strict"):
                cosign("generate-key-pair", "--output-key-prefix", RUNTIME / key)
            keys = {name: fingerprint(RUNTIME / f"{name}.pub") for name in ("cosign", "strict")}
            require(len(set(keys.values())) == 2, "Strict policy needs a distinct public key")
            emit(stream, {"record": "public_keys", "sha256": keys})
            predicate = {"buildDefinition": {"buildType": "https://csr-spec.invalid/exp5/scratch/v1",
                                             "externalParameters": {}, "internalParameters": {}, "resolvedDependencies": []},
                         "runDetails": {"builder": {"id": "https://csr-spec.invalid/exp5/local-builder"},
                                        "metadata": {"invocationId": "csr-exp5-d0"}}}
            predicate_file = RUNTIME / "slsa-v1.json"
            predicate_file.write_bytes(canonical(predicate))
            immutable_d0 = f"{IMAGE}@{digests['D0']}"
            flags = ("--key", RUNTIME / "cosign.key", "--allow-http-registry", "--tlog-upload=false", "--yes")
            cosign("sign", *flags, immutable_d0)
            cosign("attest", *flags, "--predicate", predicate_file, "--type", "slsaprovenance1", immutable_d0)

            steps = json.loads((DATA / "exp5a_expected.json").read_bytes())
            for step in steps:
                expected_digest = digests[step["artifact"]]
                if step["id"] != "T4_policy_drift":
                    registry.tag("release", images[step["artifact"]])
                observed = registry.resolve("release")
                emit(stream, {"record": "registry_step", "step": step["id"], "release_digest": observed})
                require(observed == expected_digest, "Tag resolution disagrees with the fixture")
                for form, ref in (("tag", f"{IMAGE}:release"), ("digest", f"{IMAGE}@{expected_digest}")):
                    record = command([BIN / "ec", "validate", "image", "--image", ref,
                                      "--policy", DATA / step["policy"], "--ignore-rekor", "--output", "json",
                                      "--show-successes"], env)
                    verdict = {"record": "exp5a_trial", "step": step["id"], "reference": form, "expected": step,
                               "expected_digest": expected_digest, **record, **evaluate(record, step, expected_digest)}
                    emit(stream, verdict)
                    results.append(verdict)
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            emit(stream, {"record": "registry_exit", "status": process.returncode,
                          "log": str((RUNTIME / "registry.log").relative_to(ROOT))})


def run():
    require([name for _, name in socket.if_nameindex()] == ["lo"], "Exp 5a requires an isolated loopback network")
    lock_hash = verify()
    results = []
    failure = None
    raw = ROOT / "reports" / f"{BASENAME}_raw.jsonl"
    report = ROOT / "reports" / f"{BASENAME}_report.md"
    require(not report.exists(), "Report already exists")
    with raw.open("x", encoding="utf-8") as stream:
        emit(stream, {"record": "exp5a_design", "freeze_sha256": lock_hash, "registry": IMAGE})
        try:
            run_trials(stream, results)
        except (OSError, ValueError, KeyError, RuntimeError) as error:
            failure = f"{type(error).__name__}: {error}"
            emit(stream, {"record": "exp5a_error", "detail": failure})
        lock_ok = verify() == lock_hash
        hits = sum(row["matches_expectation"] for row in results)
        gate = lock_ok and failure is None and hits == len(results) == 8
        emit(stream, {"record": "exp5a_summary", "gate_A": gate, "matches": hits, "validated": len(results),
                      "planned": 8, "failure": failure, "frozen_baselines_verified": lock_ok, "model_api_calls": 0})
    lines = ["# Exp 5a · Conforma 的镜像 digest 回滚对照", "",
             f"**门禁 A {'通过' if gate else '未通过'}**。命中预注册判决和 digest 的调用为 {hits}/8。",
             "实测运行在仅有环回网络的命名空间，使用真实 OCI Distribution、Cosign 和 Conforma。"
             "D0 仅签发一次签名及 SLSA v1 in-toto 证明。严格策略使用独立生成的公钥。", "",
             "| 步骤 | 引用 | 预期 | Conforma | 从 JSON 解析的 digest | 退出码 | 耗时 ms |",
             "|---|---|---|---|---|---|---|"]
    for row in results:
        outcome = {True: "PASS", False: "FAIL", None: "未解析"}[row["success"]]
        lines.append(f"| {row['step']} | {row['reference']} | {'PASS' if row['expected']['success'] else 'FAIL'} | "
                     f"{outcome} | `{row['parsed_digest']}` | {row['exit_code']} | {row['elapsed_ms']:.1f} |")
    if failure:
        lines.extend(("", f"执行错误 `{failure}`。详情见原始日志。"))
    lines.extend(("", "Conforma 检验签名和证明关联的镜像内容，随后由 Rego 检查证明的 subject。"
                  "这个无状态验证过程的测量范围是供应链证据校验。单次消费、校验后到部署前的标签并发变更及"
                  "幂等冲突由 Exp 5b 的控制面回放评估。"
                  "[Conforma 签名文档](https://conforma.dev/docs/cli/signing.html)", "",
                  f"冻结清单 SHA-256 为 `{lock_hash}`。[原始日志]({raw.name})", "",
                  "工具版本和二进制哈希见冻结清单，完整版本输出见 JSONL。"
                  "[Conforma v0.10.69](https://github.com/conforma/cli/releases/tag/v0.10.69) · "
                  "[Cosign v2.6.1](https://github.com/sigstore/cosign/releases/tag/v2.6.1) · "
                  "[Distribution v3.1.2](https://github.com/distribution/distribution/releases/tag/v3.1.2)", ""))
    with report.open("x", encoding="utf-8") as stream:
        stream.write("\n".join(lines))
    print(f"Exp 5a gate_A={gate} matches={hits}/8", flush=True)
    return gate


if __name__ == "__main__":
    raise SystemExit(not run())
