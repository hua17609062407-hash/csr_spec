from . import TypedFactBundle


def extract_facts(raw_state, raw_request) -> TypedFactBundle:
    return {
        "state": {
            "freight_id": raw_state["freight_id"],
            "origin": raw_state["origin"],
            "verified_stages": raw_state["verified_stages"],
            "verified_at": raw_state["verified_at"],
            "approved_stages": raw_state["approved_stages"],
            "stage_sources": raw_state["stage_sources"],
            "clock": raw_state["clock"],
        },
        "request": raw_request,
    }
