"""Authenticated persisted evidence envelopes."""

from hashlib import sha256
import hmac

from .compiler import canonical


def sign(payload, key):
    signature = hmac.new(key, canonical(payload), sha256).hexdigest()
    return {"payload": payload, "hmac_sha256": signature}


def authenticate(envelope, key):
    if not isinstance(envelope, dict) or set(envelope) != {"payload", "hmac_sha256"}:
        return None
    if not isinstance(envelope["payload"], dict) or not isinstance(envelope["hmac_sha256"], str):
        return None
    expected = sign(envelope["payload"], key)["hmac_sha256"]
    try:
        if hmac.compare_digest(expected, envelope["hmac_sha256"]):
            return envelope["payload"]
    except TypeError:
        pass
    return None
