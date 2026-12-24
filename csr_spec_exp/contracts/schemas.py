"""Stage 1 wire objects for witnesses and the bounded planning transcript."""
from dataclasses import dataclass
from enum import Enum
import hashlib
import json


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(value):
    return "sha256:" + hashlib.sha256(canonical(value)).hexdigest()


class ApprovalContract(str, Enum):
    STRICT = "A"
    SCOPED = "B"


class Reuse(str, Enum):
    CONTENT_PURE = "CONTENT_PURE"
    SCOPE_BOUND = "SCOPE_BOUND"
    SINGLE_USE = "SINGLE_USE"


@dataclass(frozen=True)
class Witness:
    witness_id: str
    verifier_id: str
    verifier_ver: str
    predicate: str
    reuse_class: str
    bound_target: dict
    consumed_inputs: dict
    scope_predicate: dict | None
    branch: int | None
    request_id: str | None
    consumed_flag: bool
    prng_seed: str
    signature: str


CODES = ("OK", "DENY", "STALE", "UNAVAILABLE", "UNKNOWN")
SLOTS = ("NONE", "CONFIG", "POLICY", "ACL")
DIFF_FIELDS = ("cpu_limit", "egress", "replicas")
DIFFS = ((),) + tuple((field,) for field in DIFF_FIELDS)
O_VIS_SIZE = len(CODES) * len(SLOTS) * len(DIFFS) + 3


@dataclass(frozen=True)
class Symbol:
    kind: str
    code: str = "OK"
    slot: str = "NONE"
    diff: tuple[str, ...] = ()

    def __post_init__(self):
        if self.kind in ("RETRY", "STOP", "PAD"):
            if (self.code, self.slot, self.diff) == ("OK", "NONE", ()):
                return
        elif self.kind == "OBS" and self.code in CODES and self.slot in SLOTS and self.diff in DIFFS:
            return
        raise ValueError("symbol is outside O_vis")

    @classmethod
    def observation(cls, code, slot="NONE", diff_fields=()):
        diff = tuple(sorted(set(diff_fields).intersection(DIFF_FIELDS))[:1])
        return cls("OBS", code if code in CODES else "UNKNOWN", slot if slot in SLOTS else "NONE", diff)


@dataclass(frozen=True)
class Transcript:
    budget: int
    symbols: tuple[Symbol, ...] = ()

    def __post_init__(self):
        if type(self.budget) is not int or self.budget < 0 or len(self.symbols) > self.budget:
            raise ValueError("invalid transcript budget")
        stopped = False
        for symbol in self.symbols:
            if not isinstance(symbol, Symbol):
                raise ValueError("invalid transcript symbol")
            if stopped != (symbol.kind == "PAD"):
                raise ValueError("only PAD can follow STOP")
            stopped |= symbol.kind == "STOP"

    def append(self, symbol):
        return Transcript(self.budget, self.symbols + (symbol,))

    def close(self):
        if len(self.symbols) == self.budget or any(symbol.kind == "STOP" for symbol in self.symbols):
            return self
        stopped = self.append(Symbol("STOP"))
        return Transcript(self.budget, stopped.symbols + (Symbol("PAD"),) * (self.budget - len(stopped.symbols)))
