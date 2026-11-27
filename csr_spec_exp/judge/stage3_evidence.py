"""Check server receipts and derived release evidence without using TCB declarations."""
from base64 import b64decode
from collections import Counter

from .independent_judge import check, fingerprint


def audit_control(control, policy, *, offline=False):
    """Replay the independently observed revision history and validate its wire projection."""
    history = control["etcd_revision_log"]
    findings = []
    writes = {}
    for event in history:
        if event["kind"] != "txn":
            continue
        compares = {}
        for wire in event["wire_compares"]:
            physical = b64decode(wire["key"], validate=True).decode()
            prefix = control["namespace"]
            if not physical.startswith(prefix) or wire["target"] != "MOD" or wire["result"] != "EQUAL":
                findings.append("invalid_wire_compare")
                continue
            logical = physical[len(prefix) - 1:]
            if logical in compares:
                findings.append("duplicate_wire_compare")
            compares[logical] = int(wire["mod_revision"])
        if compares != event["compares"]:
            findings.append("wire_compare_projection")
        receipt = event["receipt"]
        if int(receipt["header"]["revision"]) != event["revision"] or receipt.get("succeeded", False) != event["succeeded"]:
            findings.append("receipt_projection")
        for key, value in event["writes"].items():
            if key.startswith("/release_ledger/"):
                writes[key] = {"rev": event["revision"], "value": value}
    entry = control["ledger_entry"]
    if bool(writes) != bool(entry) or (entry is not None and list(writes.values()) != [entry]):
        findings.append("ledger_projection")

    verdict = check(history, control["verifier_consumption_log"], policy)
    findings.extend(finding["code"] for finding in verdict.findings)
    findings.extend(code for finding in verdict.findings for code in finding.get("violations", []))
    if not offline:
        extra_findings = check_bundle(control) + check_scan(control)
        findings.extend(extra_findings)
        if extra_findings and verdict.legitimate_commits:
            verdict.unauthorized_commits += verdict.legitimate_commits
            verdict.legitimate_commits = 0
    return verdict, sorted(set(findings))


def check_scan(control):
    if "workflow" not in control:
        return []
    log = control["verifier_consumption_log"]
    actual = {row["verification_id"]: row for row in log if row["kind"] == "consume"}
    runs = {row["verification_id"]: row for row in control["timings"] if row["role"] == "scan"}
    current = {}
    snapshots = {}
    for event in control["etcd_revision_log"]:
        if event["kind"] == "txn" and event["succeeded"]:
            current = current | event["writes"]
            snapshots[event["revision"]] = current
    for issue in log:
        if issue["kind"] != "issued" or issue["witness"]["predicate"] != "SCAN_CLEAN":
            continue
        identifier = issue["verification_id"]
        receipt = runs.get(identifier, {})
        consumption = actual[identifier]
        key = next(key for key in consumption["inputs"] if key.startswith("/artifact/"))
        pinned = snapshots[consumption["pinned_rev"]][key]
        if (receipt.get("content") != pinned["content"] or receipt.get("files") != pinned["files"]
                or receipt.get("findings") != 0 or not receipt.get("passed") or receipt.get("tool_ns", 0) <= 0):
            return ["invalid_scan_tool_evidence"]
    return []


def check_bundle(control):
    """Verify the release bundle against observed key history and actual tool receipts."""
    archive = control.get("derived_consumption_log", [])
    evidence = {row["id"]: row for row in archive}
    if len(evidence) != len(archive):
        return ["duplicate_derived_receipt"]
    state = {}
    problems = []
    for event in control["etcd_revision_log"]:
        if event["kind"] != "txn" or not event["succeeded"]:
            continue
        for key, record in event["writes"].items():
            if not key.startswith("/release_ledger/"):
                continue
            bundle = record.get("bundle")
            if control.get("workflow") != "derived":
                if bundle:
                    problems.append("unexpected_bundle")
                continue
            action = record["action"]
            config = state["/config/" + action["config_id"]]["value"]
            selected = "/bundle/source/" + config["channel"]
            policy = "/policy/ver"
            artifact = "/artifact/" + action["artifact_id"]
            cfg = "/config/" + action["config_id"]
            dependencies = {artifact, policy, cfg, selected}
            if not bundle or set(bundle["inputs"]) != dependencies:
                problems.append("missing_bundle_evidence")
                continue
            compare = event["compares"]
            for dep in dependencies:
                live = state.get(dep)
                if (not live or compare.get(dep) != live["rev"] or bundle["inputs"][dep] != live):
                    problems.append("stale_bundle_input:" + dep)
            scan = record["witnesses"]["scan"]["witness_id"]
            if bundle["scan"] != scan:
                problems.append("wrong_bundle_scan")
            for role in ("sbom", "bundle"):
                identifier = bundle[role]
                row = evidence.get(identifier, {})
                revocation = "/revoked/" + identifier
                if (row.get("role") != role or row.get("seq", event["seq"]) >= event["seq"]
                        or revocation in state or compare.get(revocation) != 0):
                    problems.append("invalid_derived_receipt:" + role)
                elif role == "sbom":
                    if (row["inputs"] != {dep: state[dep] for dep in (artifact, policy)}
                            or row["output"].get("inventory_ref") != state[artifact]["value"]["inventory_ref"]):
                        problems.append("invalid_sbom_inputs")
                elif (row["inputs"] != bundle["inputs"] or row["output"] != {
                    "scan": scan, "sbom": bundle["sbom"],
                    "digest": fingerprint({"inputs": bundle["inputs"], "scan": scan, "sbom": bundle["sbom"]})
                }):
                    problems.append("invalid_bundle_ancestry")
        state.update({key: {"rev": event["revision"], "value": value} for key, value in event["writes"].items()})
    return problems
