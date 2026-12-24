from . import TypedFactBundle


def extract_facts(raw_state, raw_request) -> TypedFactBundle:
    return {
        "state": {
            "artifact": {"content": {"diff": raw_state["binding"]["diff"], "merge_base": raw_state["binding"]["merge_base"]}},
            "head": raw_state["binding"]["head"],
            "policy": {"eligible_reviewers": raw_state["eligible_reviewers"], "prevent_self_review": raw_state["prevent_self_review"]},
            "review": {"dismissed": raw_state["dismissed"], "issuer_event": raw_state["issuer_event"],
                       "object_id": raw_state["object_id"], "actor": raw_state["actor"], "environment": raw_state["environment"]},
        },
        "request": raw_request,
    }
