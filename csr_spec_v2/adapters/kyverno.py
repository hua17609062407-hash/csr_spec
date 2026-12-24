from . import TypedFactBundle


def extract_facts(raw_state, raw_request) -> TypedFactBundle:
    return {
        "state": {
            "artifact": {"content": {"digest": raw_state["image_digest"]}},
            "config": {"replicas": raw_state["resource"]["spec"]["replicas"], "namespace": raw_state["resource"]["metadata"]["namespace"]},
            "policy": raw_state["policy"],
            "calendar": {"status": raw_state["context"]["status"]},
        },
        "request": raw_request,
    }
