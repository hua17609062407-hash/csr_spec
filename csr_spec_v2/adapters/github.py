from . import TypedFactBundle


def extract_facts(raw_state, raw_request) -> TypedFactBundle:
    return {
        "state": {
            "artifact": {"content": raw_state["binding"]},
            "policy": {"eligible_reviewers": raw_state["eligible_reviewers"], "prevent_self_review": raw_state["prevent_self_review"]},
            "review": {"dismissed": raw_state["dismissed"], "issuer_event": raw_state["issuer_event"],
                       "object_id": raw_state["object_id"], "actor": raw_state["actor"],
                       "environment": raw_state["environment"], "reviewer": raw_state["reviewer"]},
        },
        "request": raw_request,
    }
