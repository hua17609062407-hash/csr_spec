"""Run a real registry, Cosign and Conforma inside a private loopback namespace."""

from hashlib import sha256
import json
import os
from pathlib import Path

from csr_spec_exp.archive_paths import DATA_DIR
import re
from secrets import token_hex
import socket
import subprocess
import sys
from time import monotonic, perf_counter_ns, sleep
from urllib.request import Request

from csr_spec_exp.experiments.exp5a_conforma import IMAGE, MANIFEST, REGISTRY, REPOSITORY, Registry

from .week1_common import ROOT, STORE, emit, require, sha


BIN = DATA_DIR / "exp5/toolchain"
POLICY = ROOT / "csr_spec_exp/experiments/exp5_data/exp5a_conforma_policy.yaml"
REGO = ROOT / "csr_spec_exp/experiments/exp5_data/rego/subject.rego"
RUNTIME = STORE / "conforma_registry"
EXPECTED_EC = "ba66bd55224298ddea1055fad153625d980c8fadfa16437885949cabbe2ad959"
DIGEST = re.compile(r"sha256:[0-9a-f]{64}\Z")


def execute(args, env):
    argv = list(map(str, args))
    start = perf_counter_ns()
    try:
        result = subprocess.run(argv, cwd=ROOT, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=75)
        receipt = {"exit_code": result.returncode, "stdout": result.stdout.decode(), "stderr": result.stderr.decode(errors="replace")}
    except subprocess.TimeoutExpired as error:
        receipt = {"exit_code": None, "stdout": (error.stdout or b"").decode(errors="replace"),
                   "stderr": (error.stderr or b"").decode(errors="replace"), "error": "timeout"}
    return {"command": argv, "elapsed_ms": (perf_counter_ns() - start) / 1e6, **receipt}


def manifest_sha(bytestring):
    return "sha256:" + sha256(bytestring).hexdigest()


class VerificationWorker:
    def __init__(self, env, signature_env):
        self.env = env
        self.registry = Registry()
        self.policy_hash = sha(POLICY)
        self.rego_hash = sha(REGO)
        deadline = monotonic() + 10
        while True:
            try:
                require(self.registry.request("/v2/")[0] == 200, "Registry not ready")
                break
            except OSError:
                if monotonic() > deadline:
                    raise
                sleep(0.1)
        self.manifests = {name: self.registry.put_image(name) for name in ("D0", "D1")}
        self.digests = {name: manifest_sha(value) for name, value in self.manifests.items()}
        self.setup = []
        for name, args in (("ec", ["version"]), ("cosign", ["version"]), ("registry", ["--version"])):
            result = execute([BIN / name, *args], env)
            require(result["exit_code"] == 0, f"{name} version query failed")
            self.setup.append(result)
        require("v0.10.69" in self.setup[0]["stdout"], "Conforma binary does not report the frozen version")
        for key in ("trusted", "rotated"):
            result = execute([BIN / "cosign", "generate-key-pair", "--output-key-prefix", RUNTIME / key], signature_env)
            self.setup.append(result)
            require(result["exit_code"] == 0, "Local signing key generation failed")
        self.keys = {name: sha(RUNTIME / f"{name}.pub") for name in ("trusted", "rotated")}
        require(self.keys["trusted"] != self.keys["rotated"], "Expected separate trust roots")
        predicate = {"buildDefinition": {"buildType": "https://csr-spec.invalid/week1/scratch/v1",
                        "externalParameters": {}, "internalParameters": {}, "resolvedDependencies": []},
                     "runDetails": {"builder": {"id": "https://csr-spec.invalid/week1/builder"},
                        "metadata": {"invocationId": "csr-spec-v2-week1-d0"}}}
        predicate_file = RUNTIME / "slsa.json"
        predicate_file.write_text(json.dumps(predicate, sort_keys=True), encoding="utf-8")
        flags = ["--key", RUNTIME / "trusted.key", "--allow-http-registry", "--tlog-upload=false", "--yes"]
        d0 = IMAGE + "@" + self.digests["D0"]
        for operation, args in (("sign", []), ("attest", ["--predicate", predicate_file, "--type", "slsaprovenance1"])):
            result = execute([BIN / "cosign", operation, *flags, *args, d0], signature_env)
            self.setup.append(result)
            require(result["exit_code"] == 0, f"Cosign {operation} failed")

    def verify(self, key):
        public = RUNTIME / f"{key}.pub"
        result = execute([BIN / "ec", "validate", "image", "--image", IMAGE + ":release", "--policy", POLICY,
                          "--public-key", public, "--ignore-rekor", "--output", "json", "--show-successes"], self.env)
        return result | {"policy_sha256": self.policy_hash, "rego_sha256": self.rego_hash,
                         "public_key_sha256": sha(public), "public_key": public.read_text(encoding="utf-8"),
                         "tag_digest": self.registry.resolve("release")}

    def pull(self, ref):
        prefix = IMAGE + "@"
        require(ref.startswith(prefix), "Deployment reference must use the experimental repository")
        expected = ref.removeprefix(prefix)
        require(DIGEST.fullmatch(expected) is not None, "Deployment requires an immutable SHA-256 digest")
        manifest_url = f"http://{REGISTRY}/v2/{REPOSITORY}/manifests/{expected}"
        with self.registry.http.open(Request(manifest_url, headers={"Accept": MANIFEST}), timeout=5) as response:
            manifest = response.read()
            require(response.headers["Docker-Content-Digest"] == expected == manifest_sha(manifest),
                    "Immutable manifest digest validation failed")
        descriptor = json.loads(manifest)
        config_digest = descriptor["config"]["digest"]
        require(DIGEST.fullmatch(config_digest) is not None and not descriptor["layers"], "Fixture must be a scratch image")
        config_url = f"http://{REGISTRY}/v2/{REPOSITORY}/blobs/{config_digest}"
        with self.registry.http.open(config_url, timeout=5) as response:
            require(manifest_sha(response.read()) == config_digest, "Config blob digest validation failed")
        return {"immutable_image": ref, "pulled_manifest_digest": expected, "pulled_config_digest": config_digest}

    def handle(self, command):
        operation = command["op"]
        if operation == "tag":
            name = command["image"]
            self.registry.tag("release", self.manifests[name])
            return {"tag_digest": self.registry.resolve("release"), "image": name}
        if operation == "resolve":
            return {"tag_digest": self.registry.resolve("release")}
        if operation == "verify":
            return self.verify(command["key"])
        if operation == "pull":
            return self.pull(command["image"])
        raise ValueError(f"Unknown worker operation: {operation}")


def run():
    require([name for _, name in socket.if_nameindex()] == ["lo"], "Native worker must be loopback-only")
    require(sha(BIN / "ec") == EXPECTED_EC, "Conforma binary differs from Exp 5")
    os.umask(0o077)
    RUNTIME.mkdir()
    (RUNTIME / "docker").mkdir()
    cfg = RUNTIME / "registry.yaml"
    cfg.write_text("version: 0.1\nhttp:\n  addr: 127.0.0.1:5000\nstorage:\n  filesystem:\n"
                   f"    rootdirectory: {RUNTIME / 'storage'}\n", encoding="utf-8")
    env = {"PATH": os.defpath, "HOME": os.environ["HOME"], "DOCKER_CONFIG": str(RUNTIME / "docker"),
           "SIGSTORE_REKOR_PUBLIC_KEY": str(RUNTIME / "trusted.pub"), "NO_PROXY": REGISTRY}
    with (RUNTIME / "registry.log").open("x", encoding="utf-8") as log:
        proc = subprocess.Popen([BIN / "registry", "serve", cfg], env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log)
        try:
            worker = VerificationWorker(env, env | {"COSIGN_PASSWORD": token_hex(24)})
            emit(sys.stdout, {"kind": "ready", "digests": worker.digests, "keys": worker.keys, "policy_sha256": worker.policy_hash,
                              "rego_sha256": worker.rego_hash, "setup": worker.setup})
            for line in sys.stdin:
                try:
                    result = worker.handle(json.loads(line))
                except (OSError, ValueError, KeyError, TypeError) as error:
                    result = {"error": f"{type(error).__name__}: {error}"}
                emit(sys.stdout, result)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


if __name__ == "__main__":
    run()
