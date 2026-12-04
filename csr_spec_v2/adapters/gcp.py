from . import TypedFactBundle


def extract_facts(raw_state, raw_request) -> TypedFactBundle:
    return {
        "state": {
            "artifact": {"content": {"digest": raw_state["binding"]["digest"]}},
            "policy": {"required_attestor": raw_state["required_attestor"]},
            "attestation": {"signed_attestor": raw_state["signed_attestor"]},
        },
        "request": raw_request,
    }
