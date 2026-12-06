"""A bounded support selector for frozen CSR-Spec proof trees."""

from dataclasses import dataclass
from functools import cache

from csr_spec_v2.week5_witness.run import first_satisfying


@dataclass(frozen=True)
class Selection:
    compared_keys: frozenset[str] | None
    peak_candidates: int
    fallback_triggered: bool
    fallback_reason: str | None
    witness_cap: int
    cartesian_pairs: int


class CandidateCapExceeded(Exception):
    pass


def bounded_minimal(tree, evaluate_leaf, mandatory=(), *, max_candidates):
    """Return exact lock keys or the full first satisfying proof on overflow.

    Prune under inclusion after each union. A discarded superset remains
    redundant after union with any later child or mandatory key set.
    """
    if type(max_candidates) is not int or max_candidates < 1:
        raise ValueError("max_candidates must be a positive integer")
    evaluate = cache(evaluate_leaf)
    required = frozenset(mandatory)
    peak = 0
    pairs = 0

    def check(size):
        nonlocal peak
        peak = max(peak, size)
        if size > max_candidates:
            raise CandidateCapExceeded

    def insert(next_acc, candidate):
        if any(incumbent <= candidate for incumbent in next_acc):
            return
        next_acc[:] = [incumbent for incumbent in next_acc if not candidate < incumbent]
        check(len(next_acc) + 1)
        next_acc.append(candidate)

    def antichain(node):
        nonlocal pairs
        kind, children = node
        if kind == "ref":
            fact = evaluate(children)
            check(int(fact["accepted"]))
            return [frozenset(fact["dependencies"])] if fact["accepted"] else []
        if kind == "any_of":
            result = []
            for child in children:
                for candidate in antichain(child):
                    insert(result, candidate)
            return result
        if kind != "all_of":
            raise ValueError(f"Unknown proof operator: {kind}")
        acc = [frozenset()]
        for child in children:
            other = antichain(child)
            if not other:
                return []
            next_acc = []
            for left in acc:
                check(len(next_acc))
                for right in other:
                    pairs += 1
                    insert(next_acc, left | right)
            acc = next_acc
        return acc

    try:
        options = antichain(tree)
    except CandidateCapExceeded:
        support = first_satisfying(tree, evaluate)
        return Selection(None if support is None else support | required, peak, True, "candidate_cap_exceeded",
                         max_candidates, pairs)

    support = min(options, key=lambda keys: (len(keys | required), len(keys), tuple(sorted(keys))), default=None)
    return Selection(None if support is None else support | required, peak, False, None, max_candidates, pairs)
