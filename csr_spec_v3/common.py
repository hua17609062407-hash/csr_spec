"""Read-only archive verification and v3 experiment paths."""

from hashlib import sha256, file_digest
from os import environ
from pathlib import Path, PurePosixPath
import json

from csr_spec_exp.archive_paths import ARCHIVE_NAME, DATA_DIR, ROOT, SPEC_DIR

MIGRATION = ROOT.parent
MIGRATION_MANIFEST = Path(environ.get("CSR_SPEC_MIGRATION_MANIFEST", MIGRATION / "SHA256SUMS"))
SPEC = Path(environ.get("CSR_SPEC_SPEC", SPEC_DIR / "csr_spec_v3_spec.md")).expanduser()
SPEC_LABEL = f"{ARCHIVE_NAME}/specifications/csr_spec_v3_spec.md"
OUTPUT = DATA_DIR / "csr_spec_v3"
DESTINATION = Path(environ.get("CSR_SPEC_OUTPUT_DIR", OUTPUT)).expanduser()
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
    first_manifest = next(iter(MANIFESTS))
    core = json.loads((DATA_DIR / first_manifest).read_bytes())["core_sha256"]
    require(len(core) == 8, "Expected eight frozen core files")
    checks = {f"csr_spec_v2/{name}": expected for name, expected in core.items()}
    entries = [line.split(" *", 1) for line in MIGRATION_MANIFEST.read_text().splitlines()]
    old_prefixes = {PurePosixPath(name).parts[0] for _, name in entries if name.endswith("/" + first_manifest)}
    require(len(old_prefixes) == 1, "Could not identify the archived-data root in the migration manifest")
    source_prefix = old_prefixes.pop() + "/"
    for checksum, name in entries:
        if name.startswith(("csr_spec/reports/", "csr_spec/csr_spec_v2/", "csr_spec/csr_spec_v2_1/", "csr_spec/csr_spec_v2_2/")):
            checks[name.removeprefix("csr_spec/")] = checksum
        elif name.startswith(source_prefix) and "/.git/" not in name and name.endswith(".jsonl"):
            checks[f"{ARCHIVE_NAME}/{name.removeprefix(source_prefix)}"] = checksum
    checks.update({f"{ARCHIVE_NAME}/{name}": expected for name, expected in MANIFESTS.items()})
    for name, expected in core.items():
        require(checks[f"csr_spec_v2/{name}"] == expected, "Core manifests disagree")
    for name, expected in checks.items():
        path = DATA_DIR / name.removeprefix(f"{ARCHIVE_NAME}/") if name.startswith(f"{ARCHIVE_NAME}/") else ROOT / name
        require(sha(path) == expected, f"Frozen artifact changed: {path.name}")
    return checks


def anonymous(value):
    """Replace only known host path prefixes in native diagnostics."""
    text = json.dumps(value, ensure_ascii=False)
    prefixes = {str(ROOT): ".", str(MIGRATION): ".", str(Path.home()): "<home>",
                str(DATA_DIR): ARCHIVE_NAME, str(SPEC.resolve()): SPEC_LABEL,
                str(DESTINATION.resolve()): "artifacts"}
    for prefix in sorted(prefixes, key=len, reverse=True):
        text = text.replace(prefix, prefixes[prefix])
    return json.loads(text)
