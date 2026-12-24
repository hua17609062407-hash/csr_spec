"""Pinned Go probes and the isolated native Conforma worker."""

from json import loads
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from csr_spec_v2.week4_duel.bench import native_worker

from .common import ROOT, anonymous, canonical, emit, require

SIG = ROOT / "jianghua/csr_spec_v2_week3"
KARGO = ROOT / "jianghua/csr_spec_v2_week2"
PROBE = Path(__file__).parent


def a(ident, verified):
    return {"id": ident, "verified": verified}


def g(ident, mode, *authorities):
    return {"id": ident, "mode": mode, "authorities": authorities}


def specimens():
    p = a("pass", True)
    f = a("fail", False)
    shared = a("shared", True)
    definitions = {
        "V3S01": [g("a", "warn", f, p)],
        "V3S02": [g("a", "warn", f, a("second", False), a("third", False))],
        "V3S03": [g("a", "enforce", p, f), g("b", "warn", f)],
        "V3S04": [g("a", "enforce", shared, p), g("b", "warn", shared, f)],
        "V3S05": [g("a", "warn", f), g("b", "warn", p)],
        "V3S06": [g("a", "warn", f), g("b", "warn", a("other", False))],
        "V3S07": [g("a", "warn", p, f), g("b", "warn", p, a("other", False))],
        "V3S08": [],
    }
    return [{"id": ident, "noMatch": "warn" if not groups else "deny", "groups": groups}
            for ident, groups in definitions.items()]


def go_probe(project, cases):
    is_sigstore = project == "Sigstore"
    base = (SIG if is_sigstore else KARGO).resolve()
    tree = base / ("policy-controller" if is_sigstore else "kargo")
    go = base / "toolchain/go/bin/go"
    if is_sigstore:
        source = tree / "pkg/webhook/validator_test.go"
        probe = source.read_bytes() + b"\n" + (PROBE / "sigstore_probe.go.txt").read_bytes()
    else:
        source = tree / "api/v1alpha1/csr_spec_v3_test.go"
        probe = (PROBE / "kargo_probe.go.txt").read_bytes()
    prefix = "CSR_V3_SIGSTORE " if is_sigstore else "CSR_V3_KARGO "
    with TemporaryDirectory(prefix="csr-v3-native-") as temp:
        scratch = Path(temp)
        overlay, overlay_src, probe_input = (scratch / name for name in ("overlay.json", "probe_test.go", "inputs.json"))
        overlay_src.write_bytes(probe)
        overlay.write_bytes(canonical({"Replace": {str(source): str(overlay_src)}}))
        probe_input.write_bytes(canonical(cases))
        # A private working cache lets Go update its metadata without touching the archived cache.
        cache = scratch / "build"
        subprocess.run(["cp", "-a", "--reflink=auto", str(base / "gocache"), str(cache)], check=True)
        env = os.environ | {"GOENV": "off", "GOTOOLCHAIN": "local", "GOWORK": "off", "GOFLAGS": "",
                            "GOTELEMETRY": "off", "GOPROXY": (base / "gomodcache/cache/download").as_uri(),
                            "GOSUMDB": "off", "GONOPROXY": "none", "GOVCS": "*:off",
                            "GOMODCACHE": str(scratch / "mod"), "GOCACHE": str(cache), "CGO_ENABLED": "0",
                            "CSR_V3_PROBE_INPUT": str(probe_input), "GOMAXPROCS": "6"}
        command = ["unshare", "-Urn", "sh", "-c", 'ip link set lo up && exec "$@"', "native-probe",
                   str(go), "test", "-mod=readonly", "-p", "6", "-count=1", "-timeout", "90s",
                   "-overlay", str(overlay), "-v", "-run", "^TestCSRSpecV3Native$",
                   "./pkg/webhook" if is_sigstore else "./api/v1alpha1"]
        result = subprocess.run(command, cwd=tree, env=env, capture_output=True, text=True, timeout=720)
        require(result.returncode == 0, anonymous(f"{project} Go probe failed: {result.stdout[-6000:]}\n{result.stderr[-6000:]}"))
        records = {row["id"]: row for line in result.stdout.splitlines() if line.startswith(prefix)
                   for row in (loads(line.removeprefix(prefix)),)}
        require(len(records) == len(cases), anonymous(f"{project} probe returned {len(records)}/{len(cases)} cases: {result.stdout[-4200:]}"))
        return records


def sigstore_cases(stream):
    cases = specimens()
    extra = [
        {"id": "L1_mode_native", "noMatch": "deny", "groups": [g("guard", "enforce", a("required", False))]},
        {"id": "L1_layout_native", "noMatch": "deny", "groups": [
            g("good", "enforce", a("pass", True)), g("bad", "enforce", a("fail", False))]},
    ]
    evidence = go_probe("Sigstore", cases + extra)
    for case in cases + extra:
        emit(stream, "e1_native_sigstore", origin="native_supplement",
             cohort="native_supplement_v3" if case in cases else "e2_mapping_control",
             fixture=case, observation=evidence[case["id"]])
    require(all(evidence[case["id"]]["allowed"] for case in cases), "A preregistered Sigstore supplement failed natively")
    require(evidence["V3S02"]["warnings"] and evidence["V3S08"]["warnings"], "Warn mode did not expose native WarningLevel")
    return cases, evidence


@contextmanager
def conforma(stream, temporary):
    with native_worker(temporary) as (ready, call):
        emit(stream, "e1_conforma_native_setup", evidence=anonymous(ready), network="private loopback")
        call("tag", image="D0")
        yield ready, call
