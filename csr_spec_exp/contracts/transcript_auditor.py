"""The planning callback receives one canonical bytes argument."""
from dataclasses import asdict

from .schemas import canonical


def planner_input(context, transcript):
    return canonical({"K_0": context, "T": [asdict(symbol) for symbol in transcript.symbols]})


class TranscriptAuditor:
    def __init__(self, context, budget, record):
        self.context = canonical(context)
        self.budget = budget
        self.previous = ()
        self.record = record

    def invoke(self, planner, payload, transcript):
        symbols = transcript.symbols
        quote = canonical([asdict(symbol) for symbol in symbols])
        expected = b'{"K_0":' + self.context + b',"T":' + quote + b"}"
        valid = (
            transcript.budget == self.budget
            and len(symbols) <= self.budget
            and symbols[:len(self.previous)] == self.previous
            and payload == expected
        )
        self.record("planner_audit", valid=valid, symbols=len(symbols), budget=self.budget,
                    payload=payload.decode("utf-8", errors="replace"))
        if not valid:
            raise ValueError("planner input violates transcript contract")
        self.previous = symbols
        return planner(payload)
