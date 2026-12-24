"""Read-only archive verification and v3 experiment paths."""

from hashlib import sha256, file_digest
from pathlib import Path
import json

ROOT = Path(__file__).resolve().parent.parent
MIGRATION = ROOT.parent
SPEC = Path("/mnt/d/csr_spec/实验设计/04_v3_主线升级/csr_spec_v3_spec.md")
SPEC_LABEL = "实验设计/04_v3_主线升级/csr_spec_v3_spec.md"
DESTINATION = Path("/mnt/d/csr_spec/阶段日志/v3")
OUTPUT = ROOT / "jianghua/csr_spec_v3"
ENDPOINT = "http://127.0.0.1:12379"
FILES = ("csr_spec_v3_raw.jsonl", "csr_spec_v3_report.md", "v3_freeze.json")
MANIFESTS = {
    "csr_spec_v2_week1/csr_spec_v2_freeze.json": "abe443b11ec14ef45d74a4a6f49aef570758511b37a2caddb6c28002f5807447",
    "csr_spec_v2_week5/w5_freeze.json": "79ede55f3872e5c12402f1ae85c8f103e7fb3b0f018ea9b803cfb2d35401cd88",
    "csr_spec_v2_1_polish/v2_1_freeze.json": "e4a79bd4f9e1a238dd8cbef187dfd3a23aa28c10610c95a50407b590fefe3556",
    "csr_spec_v2_2_verify/v2_2_freeze.json": "2cee05a923047155f4f5c3cbb339e6341257f6985be3395b22cd73b11091efa6",
}


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(value):
    return sha256(canonical(value)).hexdigest()


def emit(stream, record, **fields):
    stream.write(canonical({"record": record, **fields}).decode() + "\n")


def sha(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def jsonl(path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream]


def baseline():
    from csr_spec_v2_2.archive import baseline as verify_v22_history

    verify_v22_history()
    core = json.loads((ROOT / "jianghua" / next(iter(MANIFESTS))).read_bytes())["core_sha256"]
    require(len(core) == 8, "Expected eight frozen core files")
    checks = {f"csr_spec_v2/{name}": expected for name, expected in core.items()}
    # Use the project-relative symlink for all migrated history in the anonymous audit.
    for line in (MIGRATION / "SHA256SUMS").read_text().splitlines():
        checksum, name = line.split(" *", 1)
        if name.startswith(("csr_spec/reports/", "csr_spec/csr_spec_v2/", "csr_spec/csr_spec_v2_1/", "csr_spec/csr_spec_v2_2/")):
            checks[name.removeprefix("csr_spec/")] = checksum
        elif name.startswith("jianghua/") and "/.git/" not in name and name.endswith(".jsonl"):
            checks[name] = checksum
    checks.update({f"jianghua/{name}": expected for name, expected in MANIFESTS.items()})
    for name, expected in core.items():
        require(checks[f"csr_spec_v2/{name}"] == expected, "Core manifests disagree")
    for name, expected in checks.items():
        require(sha(ROOT / name) == expected, f"Frozen artifact changed: {Path(name).name}")
    return checks


def anonymous(value):
    """Replace only known host path prefixes in native diagnostics."""
    text = json.dumps(value, ensure_ascii=False)
    for prefix, replacement in ((str(ROOT), "."), (str(MIGRATION), "."),
                                (str(Path.home()), "<home>"), ("/mnt/d/csr_spec", ".")):
        text = text.replace(prefix, replacement)
    return json.loads(text)
