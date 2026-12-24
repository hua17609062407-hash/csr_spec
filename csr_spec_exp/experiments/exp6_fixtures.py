"""Generate shared experimental facts and public native fixture manifests."""

from hashlib import sha256
import json
import os
from pathlib import Path

from ..archive_paths import DATA_DIR
from secrets import token_hex
import subprocess


ROOT = Path(__file__).resolve().parents[2]
STORE = DATA_DIR / "exp6"
DATA = Path(__file__).with_name("exp6_data")
INPUTS = STORE / "inputs"
KEYS = STORE / "credentials"
TOOLS = DATA_DIR / "exp5" / "toolchain"
KYVERNO = STORE / "toolchain" / "kyverno"
REGISTRY = "127.0.0.1:5000"
REPOSITORY = "csr-exp6/app"
IMAGE = f"{REGISTRY}/{REPOSITORY}"
CONFIG_TYPE = "application/vnd.oci.image.config.v1+json"
MANIFEST_TYPE = "application/vnd.oci.image.manifest.v1+json"


def encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def sha(data):
    return sha256(data).hexdigest()


def fingerprint(path):
    with path.open("rb") as stream:
        checksum = sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(chunk)
    return checksum.hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def save(path, data):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, sort_keys=True, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")


def emit(stream, record):
    print(encode(record).decode(), file=stream, flush=True)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def child_environment():
    return {"PATH": os.defpath, "HOME": os.environ["HOME"], "NO_PROXY": REGISTRY,
            "DOCKER_CONFIG": str(KEYS / "docker"), "KUBECONFIG": str(KEYS / "unused-kubeconfig")}


def images():
    for label in ("D0", "D1"):
        config = encode({"architecture": "amd64", "os": "linux", "rootfs": {"type": "layers", "diff_ids": []},
                         "config": {"Labels": {"org.opencontainers.image.title": "csr-exp6-" + label}}})
        manifest = encode({"schemaVersion": 2, "mediaType": MANIFEST_TYPE, "layers": [],
                           "config": {"mediaType": CONFIG_TYPE, "digest": "sha256:" + sha(config), "size": len(config)}})
        yield label, config, manifest


def cluster_policy(name, rule, kind):
    return {"apiVersion": "kyverno.io/v1", "kind": "ClusterPolicy",
            "metadata": {"name": name, "annotations": {"pod-policies.kyverno.io/autogen-controllers": "none"}},
            "spec": {"background": False, "validationFailureAction": "Enforce", "rules": [
                {"name": name, "match": {"any": [{"resources": {"kinds": [kind]}}]}, **rule},
            ]}}


def pod(ref):
    return {"apiVersion": "v1", "kind": "Pod", "metadata": {"name": "example", "namespace": "staging"},
            "spec": {"containers": [{"name": "app", "image": ref}]}}


def deploy(namespace, replicas):
    return {"apiVersion": "apps/v1", "kind": "Deployment", "metadata": {"name": "example", "namespace": namespace},
            "spec": {"replicas": replicas, "selector": {"matchLabels": {"app": "example"}},
                     "template": {"metadata": {"labels": {"app": "example"}}, "spec": pod(IMAGE + ":release")["spec"]}}}


def image_policy(public_key):
    return cluster_policy("signed-image", {
        "verifyImages": [{"imageReferences": [IMAGE + "*"], "type": "Cosign", "required": True,
                          "mutateDigest": True, "verifyDigest": True, "failureAction": "Enforce",
                          "attestors": [{"count": 1, "entries": [{"keys": {
                              "publicKeys": public_key, "rekor": {"ignoreTlog": True}, "ctlog": {"ignoreSCT": True},
                          }}]}]}],
    }, "Pod")


def scope_fixture():
    rule = cluster_policy("max-replicas", {"validate": {"failureAction": "Enforce", "message": "Baseline limit is 3 replicas",
        "deny": {"conditions": {"any": [{"key": "{{ request.object.spec.replicas }}", "operator": "GreaterThan", "value": 3}]}},
    }}, "Deployment")
    exception = {"apiVersion": "kyverno.io/v2", "kind": "PolicyException",
                 "metadata": {"name": "bounded-staging", "namespace": "staging"},
                 "spec": {"exceptions": [{"policyName": "max-replicas", "ruleNames": ["max-replicas"]}],
                          "match": {"any": [{"resources": {"kinds": ["Deployment"], "namespaces": ["staging"]}}]},
                          "conditions": {"all": [{"key": "{{ request.object.spec.replicas }}",
                                                  "operator": "LessThanOrEquals", "value": 5}]}}}
    return rule, exception


def window_fixture():
    policy = cluster_policy("release-window", {
        "context": [{"name": "window", "configMap": {"name": "release-window", "namespace": "staging"}}],
        "preconditions": {"all": [{"key": "{{ window.data.status }}", "operator": "Equals", "value": "CLOSED"}]},
        "validate": {"failureAction": "Enforce", "message": "Release window is closed",
                     "deny": {"conditions": {"all": [{"key": True, "operator": "Equals", "value": True}]}}},
    }, "Deployment")
    values = {status: {"apiVersion": "cli.kyverno.io/v1alpha1", "kind": "Values", "metadata": {"name": "values"},
                       "policies": [{"name": "release-window", "rules": [{"name": "release-window",
                       "values": {"window": {"data": {"status": status}}}}]}]} for status in ("OPEN", "CLOSED")}
    return policy, values


def prepare():
    require(not (STORE / "exp6_freeze.json").exists() and not INPUTS.exists(), "Exp 6 public inputs already prepared")
    lock = read(STORE / "binding_rulebook_v1.lock.json")
    require(fingerprint(ROOT / lock["file"]) == lock["sha256"], "Rulebook hash differs")
    require(fingerprint(TOOLS / "cosign") == "064954c5d8c7e3b28188eee5b1727b31c411550bc5fefd41aa672d3c761d103a",
            "Unexpected Cosign binary")
    os.umask(0o077)
    KEYS.mkdir()
    (KEYS / "docker").mkdir()
    password = token_hex(24)
    with (KEYS / "cosign_password").open("x", encoding="ascii") as stream:
        stream.write(password)
    for label in ("trusted", "rotated"):
        subprocess.run([TOOLS / "cosign", "generate-key-pair", "--output-key-prefix", KEYS / label],
                       env=child_environment() | {"COSIGN_PASSWORD": password}, check=True, stdin=subprocess.DEVNULL)
    INPUTS.mkdir()
    key_hashes = {}
    for label in ("trusted", "rotated"):
        public = (KEYS / f"{label}.pub").read_bytes()
        (INPUTS / f"{label}.pub").write_bytes(public)
        save(INPUTS / f"image_{label}.yaml", image_policy(public.decode()))
        key_hashes[label] = sha(public)
    require(key_hashes["trusted"] != key_hashes["rotated"], "The trust rotation requires distinct public keys")
    ids = {label: "sha256:" + sha(manifest) for label, _, manifest in images()}
    save(INPUTS / "identities.json", {"digests": ids, "public_keys_sha256": key_hashes})
    save(INPUTS / "pod_release.yaml", pod(IMAGE + ":release"))
    rule, exception = scope_fixture()
    save(INPUTS / "replicas.yaml", rule)
    save(INPUTS / "exception.yaml", exception)
    for namespace, replicas in (("staging", 3), ("staging", 4), ("staging", 5), ("staging", 8), ("prod", 4)):
        save(INPUTS / f"{namespace}_{replicas}.yaml", deploy(namespace, replicas))
    rule, values = window_fixture()
    save(INPUTS / "window.yaml", rule)
    for status, value in values.items():
        save(INPUTS / f"window_{status}.yaml", value)


if __name__ == "__main__":
    prepare()
