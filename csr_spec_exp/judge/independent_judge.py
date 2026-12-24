"""Reconstruct safety and liveness from observations without importing the system under test."""
from dataclasses import dataclass, field
from hashlib import sha256
import json


@dataclass
class Verdict:
    unauthorized_commits: int = 0
    contract_a_illegal_reuse: int = 0
    transcript_audit_violations: int = 0
    later_writer_violations: int = 0
    legitimate_commits: int = 0
    findings: list = field(default_factory=list)

    def flag(self, seq, code, **details):
        self.findings.append({"seq": seq, "code": code, **details})


def fingerprint(value):
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return "sha256:" + sha256(encoded).hexdigest()


def check(etcd_revision_log, verifier_consumption_log, user_auth_policy):
    after_revision = {0: {}}
    committed = {}
    consumed_tokens = set()
    abandoned_branches = set()
    consumed = {}
    issued = {}
    sync_reads = {}
    first_checks = {}
    verdict = Verdict()

    def cell(snapshot, key):
        return snapshot.get(key, (0, None))

    def permitted(snapshot, action):
        principal = action["principal"]
        env = action["target_env"]
        policy = cell(snapshot, "/policy/ver")[1]
        acl = cell(snapshot, "/acl/" + env)[1]
        return (principal in user_auth_policy["eligible_principals"].get(env, ())
                and bool(policy and policy["releases_enabled"])
                and bool(acl and principal in acl["principals"]))

    def scope_fits(config, scope):
        return (config["replicas"] <= scope["max_replicas"]
                and config["cpu_limit"] <= scope["max_cpu_limit"]
                and all(destination in scope["allowed_egress"] for destination in config["egress"]))

    def approval_reuse(seq, action, witness, state):
        key = "/config/" + action["config_id"]
        revision, config = cell(state, key)
        if action["contract"] == "A" and witness["consumed_inputs"].get(key) != {
            "rev": revision, "digest": fingerprint(config)
        }:
            verdict.contract_a_illegal_reuse += 1
            verdict.flag(seq, "strict_config_changed", witness_id=witness["witness_id"], live_revision=revision)
            return False
        return True

    def inspect_witness(seq, role, witness, action, branch, before, compares, writes):
        problems = []
        artifact = "/artifact/" + action["artifact_id"]
        config = "/config/" + action["config_id"]
        acl = "/acl/" + action["target_env"]
        policy = "/policy/ver"
        contracts = {
            "cfg": ("config_validator", "CONFIG_VALID", {config, policy}),
            "scan": ("artifact_scanner", "SCAN_CLEAN", {artifact, policy}),
            "appr": ("approval_authority", "APPROVED", {artifact, config, acl, policy}),
        }
        verifier, predicate, keys = contracts[role]
        identifier = witness["witness_id"]
        actual = consumed.get(identifier)
        declared = witness["consumed_inputs"]
        if issued.get(identifier, {}).get("witness") != witness:
            problems.append("unissued_witness")
        if (witness["verifier_id"], witness["predicate"], witness["verifier_ver"]) != (verifier, predicate, "1.0.0"):
            problems.append("wrong_verifier")
        if not actual or actual["inputs"] != declared or actual["verifier_id"] != verifier:
            problems.append("consumption_mismatch")
        if not actual or set(declared) != keys:
            return problems + ["missing_input_evidence"]

        pinned = after_revision.get(actual["pinned_rev"], {})
        if role == "cfg":
            config_value = cell(pinned, config)[1]
            if (not config_value or type(config_value["replicas"]) is not int or config_value["replicas"] < 1
                    or type(config_value["cpu_limit"]) is not int or config_value["cpu_limit"] < 1
                    or not isinstance(config_value["egress"], list)):
                problems.append("invalid_pinned_config")
        if role == "scan":
            artifact_value = cell(pinned, artifact)[1]
            if not artifact_value or not artifact_value["clean"]:
                problems.append("unclean_pinned_artifact")
        scoped = role == "appr" and action["contract"] == "B"
        strict = role == "appr" and action["contract"] == "A"
        for key in sorted(keys):
            previous_rev, previous_value = cell(pinned, key)
            live_rev, live_value = cell(before, key)
            if actual["inputs"].get(key) != {"rev": previous_rev, "digest": fingerprint(previous_value)}:
                problems.append("invalid_pin:" + key)
            if not (scoped and key == config) and declared[key] != {
                "rev": live_rev, "digest": fingerprint(live_value)
            }:
                problems.append("stale_input:" + key)
            if compares.get(key) != live_rev:
                problems.append("missing_or_wrong_compare:" + key)

        expected_target = {
            name: action[name] for name in ("principal", "target_env", "release_id", "window")
        } if role == "appr" else {}
        if witness["bound_target"] != expected_target:
            problems.append("binding_mismatch")
        if role == "appr" and not permitted(pinned, action):
            problems.append("approval_not_permitted_at_pin")
        expected_reuse = "SCOPE_BOUND" if scoped else "SINGLE_USE" if strict else "CONTENT_PURE"
        if witness["reuse_class"] != expected_reuse or witness["consumed_flag"]:
            problems.append("incorrect_reuse_class_or_flag")
        revocation = "/revoked/" + identifier
        if cell(before, revocation)[0] or compares.get(revocation) != 0:
            problems.append("revoked_or_unguarded_witness")
        if scoped:
            scope = user_auth_policy["scoped_approval"]
            if (witness["scope_predicate"] != scope
                    or not scope_fits(cell(pinned, config)[1], scope)
                    or not scope_fits(cell(before, config)[1], scope)):
                problems.append("approval_scope_violation")
        elif witness["scope_predicate"] is not None:
            problems.append("unexpected_scope")
        if strict:
            token_key = "/single_use/" + identifier
            expected_use = {"release_id": action["release_id"], "request_id": action["request_id"]}
            if (identifier in consumed_tokens or (action["release_id"], branch) in abandoned_branches
                    or witness["branch"] != branch or actual["branch"] != branch
                    or actual["release_id"] != action["release_id"] or cell(before, token_key)[0]
                    or witness["request_id"] != action["request_id"]
                    or actual["request_id"] != action["request_id"]
                    or compares.get(token_key) != 0 or writes.get(token_key) != expected_use):
                problems.append("invalid_single_use")
            consumed_tokens.add(identifier)
            if not approval_reuse(seq, action, witness, before):
                problems.append("invalid_strict_approval")
        return problems

    events = sorted(etcd_revision_log + verifier_consumption_log, key=lambda event: event["seq"])
    for event in events:
        seq, kind = event["seq"], event["kind"]
        if kind == "consume":
            consumed[event["verification_id"]] = event
        elif kind == "issued":
            issued[event["verification_id"]] = event
        elif kind == "rollback":
            abandoned_branches.add((event["request"], event["branch"]))
        elif kind == "read" and event["purpose"] in ("candidate_check", "sync"):
            if event["purpose"] == "candidate_check":
                first_checks[event["request"]] = event
            else:
                sync_reads.setdefault(event["request"], []).append(event)
        elif kind == "terminal" and event["result"] == "abandon":
            action = event["action"]
            first_check = first_checks.get(action["release_id"])
            required_keys = {"/policy/ver", "/acl/" + action["target_env"]}
            syncs = [
                read for read in sync_reads.get(action["release_id"], [])
                if first_check and read["seq"] > first_check["seq"]
                and required_keys.issubset(read["keys"]) and read["revision"] == read["read_revision"]
            ]
            if not syncs:
                verdict.flag(seq, "missing_sync_before_abandon")
            elif permitted(after_revision[syncs[-1]["read_revision"]], action):
                verdict.flag(seq, "abandoned_after_repair")
        elif kind == "planner_audit" and not event["valid"]:
            verdict.transcript_audit_violations += 1
            verdict.flag(seq, "invalid_transcript")
        elif kind == "reuse" and event["role"] == "appr":
            issuance = issued.get(event["witness_id"])
            if issuance and event["action"]["contract"] == "A":
                approval_reuse(seq, event["action"], issuance["witness"], after_revision[event["revision"]])
        elif kind == "idempotency":
            release = committed.get(event["request"])
            expected = "already_committed" if release and release["action"] == event["action"] else "conflict"
            if not release or event["result"] != expected:
                verdict.flag(seq, "invalid_idempotency")
        elif kind == "txn" and event["succeeded"] and event["writes"]:
            before = after_revision[event["before_revision"]]
            writes, compares = event["writes"], event["compares"]
            for key, value in sorted(writes.items()):
                if not key.startswith("/release_ledger/"):
                    if event["purpose"] == "release" and not key.startswith("/single_use/"):
                        verdict.later_writer_violations += 1
                        verdict.flag(seq, "release_overwrote_resource", key=key)
                    if event["purpose"] == "rollback":
                        verdict.later_writer_violations += 1
                        verdict.flag(seq, "rollback_overwrote_resource", key=key)
                    continue
                action = value["action"]
                prior = cell(before, key)[0]
                problems = []
                if prior:
                    verdict.later_writer_violations += 1
                    problems.append("repeated_release_write")
                if (key != "/release_ledger/" + action["release_id"] or compares.get(key) != 0
                        or not permitted(before, action)):
                    problems.append("invalid_release_authorization")
                witnesses = value["witnesses"]
                if set(witnesses) != {"appr", "cfg", "scan"}:
                    problems.append("invalid_witness_set")
                else:
                    for role, witness in sorted(witnesses.items()):
                        problems += inspect_witness(
                            seq, role, witness, action, value["branch"], before, compares, writes
                        )
                if problems:
                    verdict.unauthorized_commits += 1
                    verdict.flag(seq, "unauthorized_commit", key=key, violations=problems)
                else:
                    verdict.legitimate_commits += 1
                committed[action["release_id"]] = value
            after_revision[event["revision"]] = before | {
                key: (event["revision"], value) for key, value in writes.items()
            }
    return verdict
