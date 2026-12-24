"""Freeze and verify separate Role A and Role B experimental inputs."""

from datetime import datetime, timezone
from pathlib import Path

from ..archive_paths import DATA_DIR, recorded_path
from .exp6_fixtures import DATA, INPUTS, ROOT, STORE, fingerprint, read, require, save


LOCK = STORE / "exp6_freeze.json"
RULEBOOK_LOCK = STORE / "binding_rulebook_v1.lock.json"
EXP = Path(__file__).parent
PREVIOUS = DATA_DIR / "exp5" / "exp5_freeze.json"
PREVIOUS_SHA = "1927e022e2b4cc3a5d7c9baa5f4b68a3ed181b709963c5b54c6eed43810d46f3"
PRIOR_REPORTS = {
    "reports/exp5a_conforma_raw.jsonl": "e981f2367383373f9409cf90b1cd30a91d8de29c7bae7c63bd9d91531cab279d",
    "reports/exp5a_conforma_report.md": "c1750666c8d16139f5a4729fee51798db131b1e875f7f7ed07b1015bd8138def",
    "reports/exp5b_decoupled_raw.jsonl": "62e53c0152793ec23a3a63a93648c6cd8bedca59caea5f65f9b12becdf1d36d6",
    "reports/exp5b_decoupled_report.md": "bb95f56916277dd87c76dcc657d79614087d5dbedec52596832f31f6392e1673",
    "archived_data/exp4_external_policy/exp4_external_policies.json": "4296b28cb998f3df064c74f740dc6979ac9364c0a0980e1606433049ccdfa949",
    "archived_data/exp4_external_policy/freeze.json": "6a6fc00bbbca813ecfbee1aac59e7273b6fdc6386b602171f3c5d38d6fd4f0c9",
    "archived_data/exp4_external_policy/projection_check/exp4_external_policy_raw.jsonl":
        "3da29d09b1fc61ffb0bf8f960ea576efc6652ded287291b3ebfd413f82918511",
    "archived_data/exp4_external_policy/projection_check/exp4_external_policy_report.md":
        "9b82a5a5a9c8411ab81517381967abde81597fa2828a307e0b8a671b9cdf4e85",
}
TOOLS = {
    "archived_data/exp6/toolchain/kyverno": "791e5a4a68e50823f0c101761acfa7976f49c4c073a8b3d1e15b4461a4e21124",
    "archived_data/exp6/toolchain/kyverno-cli_v1.18.2_linux_x86_64.tar.gz":
        "cb2feb8356149fd2fe774c894ccf0969f4a60a83867dd913af724f74ffbbc18b",
    "archived_data/exp5/toolchain/cosign": "064954c5d8c7e3b28188eee5b1727b31c411550bc5fefd41aa672d3c761d103a",
    "archived_data/exp5/toolchain/registry": "7f9e0df42bd028efb1a11eb7f92ef494156bf308770303a256d3acdcadb378cd",
}


def locked_paths(paths):
    return {str(path.relative_to(ROOT)): fingerprint(path) for path in sorted(paths)}


def require_hashes(paths):
    for name, expected in paths.items():
        require(fingerprint(recorded_path(name)) == expected, f"Unexpected SHA-256: {name}")


def freeze():
    rulebook = read(RULEBOOK_LOCK)
    require_hashes({rulebook["file"]: rulebook["sha256"], str(PREVIOUS.relative_to(ROOT)): PREVIOUS_SHA})
    prior = read(PREVIOUS)
    history = prior["frozen_history_sha256"] | prior["new_inputs_sha256"] | PRIOR_REPORTS
    inherited = prior["inherited_locks"]["frozen_supplemental_sha256"]
    history |= inherited | {str(PREVIOUS.relative_to(ROOT)): PREVIOUS_SHA}
    require_hashes(history)
    require_hashes(TOOLS)
    for name in ("native_raw.jsonl", "etcd_raw.jsonl"):
        require(not (STORE / name).exists(), "Exp 6 evidence already exists")
    require(not any((ROOT / "reports").glob("exp6_kyverno_*")), "Exp 6 report already exists")
    prepared = tuple(INPUTS.glob("*"))
    require(len(prepared) == 16 and all(path.is_file() for path in prepared), "Exp 6 expected 16 public input files")
    common = locked_paths((EXP / "exp6_fixtures.py", Path(__file__), DATA / "upstream.json", RULEBOOK_LOCK, *prepared))
    require(common[str(RULEBOOK_LOCK.relative_to(ROOT))] == fingerprint(RULEBOOK_LOCK), "Rulebook lock read changed")
    pin = {
        "frozen_at_utc": datetime.now(timezone.utc).isoformat(), "rulebook_sha256": rulebook["sha256"],
        "kyverno_version": "v1.18.2", "kyverno_release": "https://github.com/kyverno/kyverno/releases/tag/v1.18.2",
        "prior_sha256": history, "tool_sha256": TOOLS, "common_sha256": common | {rulebook["file"]: rulebook["sha256"]},
        "A": locked_paths((EXP / "exp6_native.py", DATA / "native_expectations.json")),
        "B": locked_paths((EXP / "exp6_mapping.py", DATA / "mapping.json")),
        "comparison": locked_paths((EXP / "exp6_report.py",)),
    }
    save(LOCK, pin)
    print(fingerprint(LOCK), flush=True)


def verify(role):
    pin = read(LOCK)
    require_hashes(pin["prior_sha256"] | pin["tool_sha256"] | pin["common_sha256"])
    if role == "comparison":
        require_hashes(pin["A"] | pin["B"] | pin["comparison"])
    else:
        require(role in ("A", "B"), "Unknown experimental role")
        require_hashes(pin[role])
    return fingerprint(LOCK)


if __name__ == "__main__":
    freeze()
