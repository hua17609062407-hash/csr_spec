"""Freeze both Exp 5 designs before either runner touches experimental state."""

from datetime import datetime, timezone
import json
from pathlib import Path

from ..archive_paths import DATA_DIR, SPEC_DIR
from .exp4b_digest_rollback import frozen_inputs
from .exp4_external_policy import ROOT, fingerprint, require


EXP = Path(__file__).parent
DATA = EXP / "exp5_data"
STORE = DATA_DIR / "exp5"
BIN = STORE / "toolchain"
LOCK = STORE / "exp5_freeze.json"
TOOLS = {
    "ec": {"version": "v0.10.69", "sha256": "ba66bd55224298ddea1055fad153625d980c8fadfa16437885949cabbe2ad959",
           "url": "https://github.com/conforma/cli/releases/tag/v0.10.69"},
    "cosign": {"version": "v2.6.1", "sha256": "064954c5d8c7e3b28188eee5b1727b31c411550bc5fefd41aa672d3c761d103a",
               "url": "https://github.com/sigstore/cosign/releases/tag/v2.6.1"},
    "registry": {"version": "3.1.2", "sha256": "7f9e0df42bd028efb1a11eb7f92ef494156bf308770303a256d3acdcadb378cd",
                 "release_archive_sha256": "40df2224d410f72ae425c3371873b078bbdbda3b8b612be9571f0e6751f3acc8",
                 "url": "https://github.com/distribution/distribution/releases/tag/v3.1.2"},
}
EXP4B = {
    "csr_spec_exp/experiments/exp4b_digest_rollback.py": "fb2e7dbc6e56eb82ed2685f28514dee415162d64c3fecc63d0c0c756c2ab2609",
    "reports/exp4b_digest_rollback_report.md": "b8b283a12b01a1f4a79161c0ea2791de392efb584b274fc2a51d3e78f0f8cd45",
    "reports/exp4b_digest_rollback_raw.jsonl": "30ad9186688902dd051337cf81a0d1c4a72e6348574759b71b9d1e1ace711522",
}


def evidence_paths():
    paths = set((ROOT / "csr_spec_exp").rglob("*.py"))
    paths = {p for p in paths if not p.name.startswith(("exp5_", "exp5a_", "exp5b_"))}
    paths.update((EXP / "stage2_data").glob("*.json"))
    for pattern in ("stage[1-4]_*", "exp2_*", "exp3*", "exp4_*", "exp4b_*"):
        paths.update(p for p in (ROOT / "reports").glob(pattern) if p.is_file())
    return paths


def collect():
    _, prior = frozen_inputs()
    historical = {str(path.relative_to(ROOT)): fingerprint(path) for path in sorted(evidence_paths())}
    require(all(historical[name] == expected for name, expected in EXP4B.items()), "Frozen Exp 4b bytes changed")
    paths = set(DATA.rglob("*")) | {SPEC_DIR / "exp5_preregistration_plan.md"}
    for name in ("exp5_integrity.py", "exp5_decoupled.py", "exp5a_conforma.py", "exp5b_decoupled.py"):
        path = EXP / name
        require(path.is_file(), f"Missing Exp 5 source: {path}")
        paths.add(path)
    for name, pinned in TOOLS.items():
        require(fingerprint(BIN / name) == pinned["sha256"], f"Invalid tool binary: {name}")
    return {"new_inputs_sha256": {str(path.relative_to(ROOT)): fingerprint(path) for path in sorted(paths) if path.is_file()},
            "frozen_history_sha256": historical, "inherited_locks": prior, "tools": TOOLS}


def verify():
    locked = json.loads(LOCK.read_bytes())
    require({key: value for key, value in locked.items() if key != "frozen_at_utc"} == collect(),
            "Exp 5 or an inherited archive has changed since preregistration")
    return fingerprint(LOCK)


def emit(stream, record):
    print(json.dumps(record, ensure_ascii=False, separators=(",", ":"), sort_keys=True, allow_nan=False),
          file=stream, flush=True)


def freeze():
    require(not any((ROOT / "reports").glob("exp5[a-b]_*")), "Exp 5 outputs already exist")
    pins = collect()
    with LOCK.open("x", encoding="utf-8") as stream:
        json.dump(pins | {"frozen_at_utc": datetime.now(timezone.utc).isoformat()}, stream,
                  ensure_ascii=False, sort_keys=True, indent=2)
        stream.write("\n")
    print(fingerprint(LOCK), flush=True)


if __name__ == "__main__":
    freeze()
