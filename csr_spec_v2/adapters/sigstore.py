from . import TypedFactBundle


def extract_facts(raw_state, raw_request) -> TypedFactBundle:
    return {"state": {"images": raw_state["images"]}, "request": raw_request}
