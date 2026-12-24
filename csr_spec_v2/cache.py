"""Flat memoization and a key-to-predicate dependency graph."""

from collections import defaultdict


class FlatCache:
    def __init__(self):
        self.items = {}

    def refresh(self, _observed):
        pass

    def get(self, token, _anchors, compute):
        if token in self.items:
            return self.items[token], True
        self.items[token] = compute()
        return self.items[token], False


class GraphCache(FlatCache):
    def __init__(self):
        super().__init__()
        self.dependencies = {}
        self.parents = defaultdict(set)

    def refresh(self, observed):
        stale = {token for key, revision in observed.items() for token in self.parents.get(key, ())
                 if self.dependencies[token][key] != revision}
        for token in stale:
            for key in self.dependencies.pop(token):
                self.parents[key].discard(token)
            del self.items[token]

    def get(self, token, anchors, compute):
        outcome, hit = super().get(token, anchors, compute)
        if not hit:
            self.dependencies[token] = anchors
            for key in anchors:
                self.parents[key].add(token)
        return outcome, hit
