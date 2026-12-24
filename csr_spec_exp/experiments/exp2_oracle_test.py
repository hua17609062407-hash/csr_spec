"""Literal reference vectors for Exp 2; no release-controller imports."""

from copy import deepcopy
import unittest

from .exp2_oracle import decide


class ReferenceVectors(unittest.TestCase):
    def setUp(self):
        self.action = {
            "principal": "alice", "target_env": "prod", "window": "W",
            "release_id": "release", "artifact_id": "app", "config_id": "demo", "request_id": "r1",
        }
        self.state = {
            "/artifact/app": {"rev": 11, "value": {"clean": True, "content": "D0"}},
            "/config/demo": {"rev": 11, "value": {"replicas": 2, "cpu_limit": 2, "egress": ["registry"]}},
            "/policy/ver": {"rev": 11, "value": {"releases_enabled": True}},
            "/acl/prod": {"rev": 11, "value": {"principals": ["alice", "bob"]}},
            "/clock": {"rev": 11, "value": 30},
        }

    def evaluate(self, contract, *, state=None, action=None, publications=()):
        snapshot = deepcopy(self.state if state is None else state)
        snapshot["/approval/grant-1"] = {"rev": 12, "value": {
            "id": "grant-1", "contract": contract, "target": dict(self.action),
            "valid_from": 20, "expires_at": 60,
            "versions": {name: 11 for name in self.state if name != "/clock"},
            "limits": {"replicas": 5, "cpu_limit": 4, "egress": ["registry"]},
        }}
        return decide(contract, self.action if action is None else action, snapshot, publications).outcome

    def test_four_quadrants(self):
        prior = ({"grant": "grant-1", "action": self.action},)
        second = dict(self.action, request_id="r2")
        changed = deepcopy(self.state)
        changed["/config/demo"]["rev"] = 13
        changed["/config/demo"]["value"]["replicas"] = 5
        for contract, expected_change, expected_reuse, expected_changed_reuse in (
            ("C_ES", "rejected", "rejected", "rejected"),
            ("C_SS", "committed", "rejected", "rejected"),
            ("C_EM", "rejected", "committed", "rejected"),
            ("C_SM", "committed", "committed", "committed"),
        ):
            with self.subTest(contract=contract):
                self.assertEqual(self.evaluate(contract), "committed")
                self.assertEqual(self.evaluate(contract, state=changed), expected_change)
                self.assertEqual(self.evaluate(contract, action=second, publications=prior), expected_reuse)
                self.assertEqual(self.evaluate(contract, state=changed, action=second, publications=prior),
                                 expected_changed_reuse)

    def test_revisions_and_race(self):
        for key in ("/artifact/app", "/policy/ver", "/acl/prod"):
            changed = deepcopy(self.state)
            changed[key]["rev"] += 2
            self.assertEqual(self.evaluate("C_SM", state=changed), "rejected")
        race = deepcopy(self.state)
        self.assertEqual(self.evaluate("C_SM", state=race), "committed")
        race["/config/demo"]["rev"] = 13
        race["/config/demo"]["value"]["replicas"] = 6
        self.assertEqual(self.evaluate("C_SM", state=race), "rejected")

    def test_binding_expiry_and_revocation(self):
        for field, other in (("principal", "bob"), ("target_env", "staging"), ("window", "later")):
            self.assertEqual(self.evaluate("C_SM", action=dict(self.action, **{field: other})), "rejected")
        for key, value in (("/clock", 60), ("/revoked/grant-1", True)):
            changed = dict(self.state, **{key: {"rev": 13, "value": value}})
            self.assertEqual(self.evaluate("C_SS", state=changed), "rejected")
        removed = deepcopy(self.state)
        removed["/acl/prod"]["value"]["principals"] = []
        self.assertEqual(self.evaluate("C_ES", state=removed), "rejected")

    def test_idempotency_and_conflict(self):
        prior = ({"grant": "grant-1", "action": self.action},)
        self.assertEqual(self.evaluate("C_ES", publications=prior), "already_committed")
        self.assertEqual(self.evaluate("C_ES", action=dict(self.action, principal="bob"), publications=prior),
                         "conflict")


if __name__ == "__main__":
    unittest.main()
