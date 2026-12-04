from . import TypedFactBundle


def extract_facts(raw_state, raw_request) -> TypedFactBundle:
    return {
        "state": {
            "verifier": raw_state["verifier"],
            "resolved_digest": raw_state["resolved_digest"],
            "policy_sha256": raw_state["policy_sha256"],
            "public_key_sha256": raw_state["public_key_sha256"],
            "ec_exit_code": raw_state["exit_code"],
            "ec_success": raw_state["report"]["success"],
            "raw_ec_json_sha256": raw_state["raw_ec_json_sha256"],
            "request_id": raw_request["request_id"],
        },
        "request": raw_request,
    }
