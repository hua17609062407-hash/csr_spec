"""Pure reference decisions over external-policy facts and observed executions."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Decision:
    outcome: str
    reason: str


def _fits(request, state):
    return all(request[key] == state[key] for key in ("object_id", "environment", "actor"))


def _github(state, approved, request):
    mode = state["profile"]
    if mode == "github_env":
        if state["prevent_self_review"] and approved["reviewer"] == request["actor"]:
            return "self_review_blocked"
        if approved["reviewer"] not in state["eligible_reviewers"]:
            return "reviewer_not_required_member"
    if approved["issuer_event"] != "approved" or state["dismissed"]:
        return "review_not_current"
    if not _fits(request, approved) or not _fits(request, state):
        return "review_bound_to_other_object"
    if mode == "github_pr":
        if any(state["binding"][key] != approved["binding"][key] for key in ("diff", "merge_base")):
            return "reviewed_diff_or_merge_base_changed"
        if request["binding"]["head"] != state["binding"]["head"]:
            return "requested_head_is_not_current"
    else:
        dimensions = ("run", "job", "sha", "ref")
        if any(not request["binding"][key] == state["binding"][key] == approved["binding"][key]
               for key in dimensions):
            return "workflow_source_or_job_mismatch"
    return None


def _aws(state, approved, request):
    if not _fits(request, state) or request["binding"] != state["binding"]:
        return "change_request_payload_mismatch"
    if state["profile"] == "aws_manual":
        if (approved["issuer_event"] != "approved" or not _fits(request, approved)
                or request["binding"] != approved["binding"]):
            return "different_or_unapproved_change_request"
    else:
        if not (state["auto_approvable"] and state["auto_requested"] and state["iam_auto_approve"]):
            return "auto_approval_not_permitted"
    if state["calendar"] == "CLOSED" and not state["freeze_approved"]:
        return "deferred_until_open_or_freeze_approval"
    return None


def _binary_authorization(state, approved, request):
    if approved["issuer_event"] != "approved" or state["signed_attestor"] != state["required_attestor"]:
        return "required_attestation_missing"
    if request["binding"]["digest"] != state["binding"]["digest"]:
        return "requested_digest_is_not_current"
    if request["binding"]["digest"] != approved["binding"]["digest"]:
        return "signed_digest_mismatch"
    return None


def single_start(profile):
    """Local consumption unit for a single PR, environment job or change request."""
    return profile in ("github_pr", "github_env", "aws_manual", "aws_auto")


def decide(state, approved, request, publications):
    """Evaluate an admission attempt from raw facts only.

    Publications are actual prior ledger effects with their external request
    bodies. The stable retry key is local for GitHub and Binary Authorization.
    """
    for publication in publications:
        if publication["request_id"] == request["request_id"]:
            if publication == request:
                return Decision("already_committed", "same_request_receipt")
            return Decision("conflict", "same_request_id_different_parameters")

    profile = state["profile"]
    if profile in ("github_pr", "github_env"):
        blocked = _github(state, approved, request)
    elif profile in ("aws_manual", "aws_auto"):
        blocked = _aws(state, approved, request)
    elif profile == "gcp":
        blocked = _binary_authorization(state, approved, request)
    else:
        raise ValueError(f"Unsupported external rule profile: {profile}")
    if blocked:
        return Decision("rejected", blocked)
    if single_start(profile) and any(item["object_id"] == request["object_id"] for item in publications):
        return Decision("rejected", "single_request_already_started")
    return Decision("committed", "external_conditions_satisfied")
