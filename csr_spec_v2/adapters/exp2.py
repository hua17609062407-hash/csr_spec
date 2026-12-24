from . import TypedFactBundle


def extract_facts(raw_state, raw_request) -> TypedFactBundle:
    return {
        "state": {"artifact": raw_state["artifact"], "config": raw_state["config"], "policy": raw_state["policy"]},
        "request": raw_request,
    }
