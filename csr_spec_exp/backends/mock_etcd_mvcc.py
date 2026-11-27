"""Deterministically scheduled, single-cluster MVCC model for Stage 1."""
from bisect import bisect_right
from copy import deepcopy


class MockEtcd:
    def __init__(self):
        self.revision = 0
        self.events = []
        self._history = {}
        self._sequence = 0

    def tick(self):
        self._sequence += 1
        return self._sequence

    def record(self, kind, **fields):
        self.events.append(deepcopy(dict(seq=self.tick(), kind=kind, revision=self.revision, **fields)))

    def _at(self, key, revision):
        if not 0 <= revision <= self.revision:
            raise ValueError("revision outside the modeled history")
        revisions, values = self._history.get(key, ([], []))
        index = bisect_right(revisions, revision) - 1
        if index == -1:
            return {"rev": 0, "value": None}
        return {"rev": revisions[index], "value": deepcopy(values[index])}

    def read(self, keys, revision=None, *, purpose, request):
        revision = self.revision if revision is None else revision
        snapshot = {key: self._at(key, revision) for key in sorted(set(keys))}
        self.record("read", purpose=purpose, request=request, keys=list(snapshot), read_revision=revision)
        return snapshot

    def txn(self, compares, writes, *, purpose, request=None, lose_response=False):
        before = self.revision
        ok = all(self._at(key, before)["rev"] == rev for key, rev in compares.items())
        if ok and writes:
            self.revision += 1
            for key, value in writes.items():
                revisions, values = self._history.setdefault(key, ([], []))
                revisions.append(self.revision)
                values.append(deepcopy(value))
        self.record("txn", before_revision=before, compares=compares, writes=writes if ok else {},
                    purpose=purpose, request=request, succeeded=ok,
                    response_lost=bool(ok and lose_response))
        return None if ok and lose_response else ok
