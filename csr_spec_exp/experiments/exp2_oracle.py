"""Independent, deterministic Exp 2 reference model over observed etcd cells."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Decision:
    outcome: str
    reason: str


def bounded(config, limits):
    return (
        config["replicas"] <= limits["replicas"]
        and config["cpu_limit"] <= limits["cpu_limit"]
        and set(config["egress"]) <= set(limits["egress"])
    )


def decide(contract, action, snapshot, publications):
    """Classify a single step at its observed linearization point.

    The snapshot contains primitive etcd key revisions and values. Publications
    contains actual prior ledger entries projected to their grant and action.
    A rejected request never becomes an implied retry or a fresh approval.
    """
    table = {
        "C_ES": (False, True),
        "C_SS": (True, True),
        "C_EM": (False, False),
        "C_SM": (True, False),
    }
    scoped, once = table[contract]
    for previous in publications:
        if previous["action"]["request_id"] == action["request_id"]:
            return (Decision("already_committed", "idempotent_receipt")
                    if previous["action"] == action else Decision("conflict", "request_id_conflict"))

    def value(key):
        return snapshot.get(key, {}).get("value")

    def revision(key):
        return snapshot.get(key, {}).get("rev", 0)

    approval = value("/approval/grant-1")
    if not approval or approval["contract"] != contract:
        return Decision("rejected", "missing_contract_approval")
    if value("/revoked/grant-1"):
        return Decision("rejected", "revoked")
    if not approval["valid_from"] <= value("/clock") < approval["expires_at"]:
        return Decision("rejected", "outside_time_window")
    if any(action[field] != approval["target"][field] for field in (
        "principal", "target_env", "window", "release_id", "artifact_id", "config_id"
    )):
        return Decision("rejected", "bound_target_mismatch")
    policy = value("/policy/ver")
    acl_key = "/acl/" + action["target_env"]
    acl = value(acl_key)
    if not policy or not policy["releases_enabled"] or not acl or action["principal"] not in acl["principals"]:
        return Decision("rejected", "access_denied")
    artifact_key = "/artifact/" + action["artifact_id"]
    config_key = "/config/" + action["config_id"]
    artifact, config = value(artifact_key), value(config_key)
    if not artifact or not artifact["clean"]:
        return Decision("rejected", "artifact_invalid")
    if (not config or any(type(config[k]) is not int or config[k] < 1 for k in ("replicas", "cpu_limit"))
            or not isinstance(config["egress"], list)):
        return Decision("rejected", "config_invalid")
    for key, cause in ((artifact_key, "artifact_changed"), ("/policy/ver", "policy_changed"), (acl_key, "acl_changed")):
        if revision(key) != approval["versions"].get(key):
            return Decision("rejected", cause)
    if scoped:
        if not bounded(config, approval["limits"]):
            return Decision("rejected", "scope_exceeded")
    elif revision(config_key) != approval["versions"].get(config_key):
        return Decision("rejected", "exact_config_changed")
    if once and any(row["grant"] == approval["id"] for row in publications):
        return Decision("rejected", "already_consumed")
    return Decision("committed", "authorized")
