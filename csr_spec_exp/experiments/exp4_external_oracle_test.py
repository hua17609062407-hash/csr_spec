"""Independent literal vectors for the external-policy reference."""

from copy import deepcopy
import unittest

from .exp4_external_oracle import decide


class ExternalVectors(unittest.TestCase):
    def setUp(self):
        self.state = {"actor": "alice", "environment": "prod", "object_id": "approved-object",
                      "reviewer": "bob", "eligible_reviewers": ["alice", "bob"],
                      "prevent_self_review": True, "issuer_event": "approved", "dismissed": False,
                      "auto_approvable": True, "auto_requested": True, "iam_auto_approve": True,
                      "required_attestor": "qa", "signed_attestor": "qa",
                      "calendar": "OPEN", "freeze_approved": False}

    def scenario(self, profile, binding):
        live = self.state | {"profile": profile, "binding": binding}
        approved = deepcopy(live)
        request = {key: live[key] for key in ("actor", "environment", "object_id", "binding")}
        return live, approved, request | {"request_id": "request-1"}

    def test_github_review_follows_diff_and_base(self):
        live, approved, request = self.scenario("github_pr", {"head": "h1", "diff": "d1", "merge_base": "b1"})
        new = {"head": "h2", "diff": "d1", "merge_base": "b1"}
        live["binding"] = new
        request["binding"] = new
        self.assertEqual(decide(live, approved, request, ()).outcome, "committed")
        for change in ({"diff": "d2"}, {"merge_base": "b2"}):
            changed = live | {"binding": new | change}
            self.assertEqual(decide(changed, approved, request, ()).reason, "reviewed_diff_or_merge_base_changed")
        self.assertEqual(decide(live | {"dismissed": True}, approved, request, ()).outcome, "rejected")

    def test_github_environment_and_non_self_review(self):
        live, approved, request = self.scenario("github_env", {"run": "r", "job": "j", "sha": "s", "ref": "main"})
        self.assertEqual(decide(live, approved, request, ()).outcome, "committed")
        self.assertEqual(decide(live, approved | {"reviewer": "alice"}, request, ()).reason, "self_review_blocked")
        self.assertEqual(decide(live, approved | {"reviewer": "carol"}, request, ()).reason, "reviewer_not_required_member")
        self.assertEqual(decide(live, approved, request | {"binding": request["binding"] | {"sha": "s2"}}, ()).outcome,
                         "rejected")

    def test_aws_manual_binding_and_once(self):
        live, approved, request = self.scenario("aws_manual", {"template": "t", "runbook": "x", "parameters": {"p": 1}})
        self.assertEqual(decide(live, approved, request, ()).outcome, "committed")
        self.assertEqual(decide(live, approved, request | {"request_id": "r2"}, [request]).reason,
                         "single_request_already_started")
        self.assertEqual(decide(live, approved, request, [request]).outcome, "already_committed")
        changed = deepcopy(request)
        changed["binding"]["parameters"]["p"] = 2
        self.assertEqual(decide(live, approved, changed, [request]).outcome, "conflict")
        self.assertEqual(decide(live | {"binding": changed["binding"]}, approved, changed, ()).outcome, "rejected")

    def test_aws_automatic_and_calendar(self):
        live, approved, request = self.scenario("aws_auto", {"template": "t", "runbook": "x", "parameters": {}})
        self.assertEqual(decide(live, approved, request, ()).outcome, "committed")
        for flag in ("auto_approvable", "auto_requested", "iam_auto_approve"):
            self.assertEqual(decide(live | {flag: False}, approved, request, ()).reason,
                             "auto_approval_not_permitted")
        closed = live | {"calendar": "CLOSED"}
        self.assertEqual(decide(closed, approved, request, ()).reason, "deferred_until_open_or_freeze_approval")
        self.assertEqual(decide(closed | {"freeze_approved": True}, approved, request, ()).outcome, "committed")

    def test_digest_can_be_used_in_two_locations_but_not_changed(self):
        live, approved, request = self.scenario("gcp", {"digest": "digest-a", "registry": "a"})
        also = {"digest": "digest-a", "registry": "b"}
        req2 = request | {"request_id": "other", "binding": also}
        self.assertEqual(decide(live | {"binding": also}, approved, req2, [request]).outcome, "committed")
        bad = {"digest": "digest-b", "registry": "b"}
        self.assertEqual(decide(live | {"binding": bad}, approved, req2 | {"binding": bad}, [request]).reason,
                         "signed_digest_mismatch")
        self.assertEqual(decide(live | {"required_attestor": "other"}, approved, request, ()).outcome, "rejected")


if __name__ == "__main__":
    unittest.main()
