"""Static guarantee diagnostics and literal key templates."""

from dataclasses import dataclass
import re
from string import Formatter

from .expressions import get, path


SEGMENT = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*\Z")
KEY = re.compile(r"/(?:[A-Za-z0-9_-][A-Za-z0-9_.-]*/)*[A-Za-z0-9_-][A-Za-z0-9_.-]*\Z")


class UnsupportedGuarantee(ValueError):
    def __init__(self, code, detail):
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class KeyTemplate:
    text: str
    tokens: tuple

    def render(self, frame):
        out = []
        for literal, parts in self.tokens:
            out.append(literal)
            if parts:
                value = get(frame, parts)
                if not isinstance(value, str) or not SEGMENT.fullmatch(value):
                    raise ValueError(f"Invalid key segment for {'.'.join(parts)}")
                out.append(value)
        key = "".join(out)
        if not KEY.fullmatch(key):
            raise ValueError(f"Invalid etcd key: {key!r}")
        return key


def key_template(text, requires=None):
    tokens = []
    fields = set()
    probe = []
    for literal, field, spec, conversion in Formatter().parse(text):
        probe.append(literal)
        parts = ()
        if field is not None:
            parts = path(field)
            if parts not in (("grant", "id"), ("request", "request_id")) and not (parts[0] == "request" and len(parts) > 1):
                raise ValueError(f"Invalid key template field: {field}")
            if spec or conversion:
                raise ValueError("Key templates allow no conversions or formats")
            fields.add(parts)
            probe.append("x")
        tokens.append((literal, parts))
    if not KEY.fullmatch("".join(probe)) or (requires and requires not in fields):
        raise ValueError(f"Invalid or unbound key template: {text}")
    return KeyTemplate(text, tuple(tokens))


def observable(states, used):
    warnings = []
    for alias in sorted(used):
        if alias not in states:
            raise ValueError(f"Unknown state_ref: {alias}")
        meta = states[alias]
        if meta["observability"] == "unobservable":
            raise UnsupportedGuarantee("UNSUPPORTED_UNOBSERVABLE", alias)
        if meta["observability"] == "external_mirrored":
            if not meta.get("max_sync_lag_note"):
                raise ValueError(f"Mirror lag note required for {alias}")
            warnings.append({"code": "EXTERNAL_MIRROR_BOUNDARY", "state_ref": alias, "note": meta["max_sync_lag_note"]})
    return tuple(warnings)
