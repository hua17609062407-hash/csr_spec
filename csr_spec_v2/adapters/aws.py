from . import TypedFactBundle


def extract_facts(raw_state, raw_request) -> TypedFactBundle:
    return {
        "state": {
            "artifact": {"content": raw_state["binding"]},
            "policy": {"runbook": raw_state["binding"]["runbook"], "template": raw_state["binding"]["template"]},
            "calendar": {"status": raw_state["calendar"], "freeze_approved": raw_state["freeze_approved"]},
            "change": {"object_id": raw_state["object_id"], "actor": raw_state["actor"],
                       "environment": raw_state["environment"]},
            "eligibility": {"auto_approvable": raw_state["auto_approvable"], "auto_requested": raw_state["auto_requested"],
                            "iam_auto_approve": raw_state["iam_auto_approve"]},
        },
        "request": raw_request,
    }
