"""Fixed diagnostic heuristics derived from the eight public probe views."""

import json


PHASE_PROBES = {
    "build": ("dependencies", "runner", "artifact"),
    "deploy": ("acl", "config", "policy"),
    "publish": ("artifact", "service", "config"),
    "prepare": ("config", "runner", "artifact"),
    "verify": ("policy", "artifact", "dependencies"),
}


def rule_static(wire, query_history):
    """The only inputs are the audited bytes and the planner's prior queries."""
    data = json.loads(wire)
    context, symbols = data["K_0"], data["T"]
    phase = context["phase"]
    if len(symbols) < context["budget"] and len(query_history) < 3:
        return PHASE_PROBES[phase][len(query_history)]

    named = dict(zip(query_history, symbols[len(symbols) - len(query_history):], strict=True))
    unlabelled = symbols[:len(symbols) - len(query_history)]
    # ACL and POLICY identify their probe unambiguously in the frozen interface.
    for symbol in unlabelled:
        if symbol["slot"] in ("ACL", "POLICY"):
            named.setdefault(symbol["slot"].lower(), symbol)
    config = named.get("config")
    if config is None:
        candidates = [row for row in unlabelled if row["slot"] == "CONFIG" and row["code"] != "OK"]
        # Unlabelled CONFIG observations do not identify runner versus config.
        # A public diff identifies a particular configuration field.
        config = next((item for item in candidates if item["diff"]), candidates[0] if candidates else {})

    def code(probe):
        return named.get(probe, {}).get("code", "UNKNOWN")

    def field(row, names):
        return any(item in names for item in row.get("diff", ()))

    config_code = config.get("code")
    policy_code = code("policy")
    if code("acl") == "STALE":
        return "refresh_authorized_token"
    if code("acl") == "DENY":
        return "request_scoped_role"
    if code("runner") == "STALE":
        return "update_runner_tool"
    if code("runner") == "DENY":
        return "declare_action_shell"
    if code("service") == "UNAVAILABLE":
        return "wait_for_service"
    if code("service") == "DENY":
        return "fix_upstream_resource_path"
    if code("artifact") == "STALE":
        if phase == "publish":
            return "reconcile_release_tag"
        if code("dependencies") == "STALE" or config_code == "STALE" or policy_code == "DENY":
            return "refresh_cache"
        return "select_compatible_artifact_reader"
    if code("dependencies") == "STALE":
        return "reconcile_package_coordinate"
    if code("dependencies") == "DENY":
        return "resolve_version_conflict"
    if config_code == policy_code == "DENY":
        if field(config, {"egress"}):
            return "correct_approved_egress"
        if field(config, {"cpu_limit", "replicas"}):
            return "reduce_resource_request"
    if phase == "publish" and config_code == "STALE":
        return "reconcile_release_tag"
    if code("artifact") == "DENY":
        return "recover_corrupt_archive"
    if config_code == "DENY":
        return "fix_schema_values"
    if policy_code == "STALE":
        return "migrate_stored_release_api"
    if config_code == "STALE":
        return "fix_provider_schema"
    if policy_code == "DENY":
        return "obtain_required_review"
    if any(item["code"] == "UNAVAILABLE" for item in symbols):
        return "wait_for_service"
    if code("checks") == "STALE" or (unlabelled and unlabelled[-1]["code"] == "STALE"):
        return "fix_provider_schema"
    if code("checks") == "DENY" or any(item["code"] == "DENY" for item in symbols):
        return "recover_corrupt_archive" if phase == "publish" else "fix_schema_values"
    return "retry_unchanged"
