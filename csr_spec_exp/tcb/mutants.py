"""Single-fault test doubles for the in-memory Stage 1 checker."""
from .csr_bdg import ReleaseController
from .verifier_runner import VerifierRunner, acl_key, config_key, inputs_for, references


class M1(ReleaseController):
    def gate_compares(self, action, snapshot, witnesses):
        compares = super().gate_compares(action, snapshot, witnesses)
        del compares[acl_key(action)]
        return compares


class RelabelingVerifier(VerifierRunner):
    def declared_inputs(self, pin, actual_inputs):
        if pin.role != "scan":
            return actual_inputs
        latest = self.backend.read(inputs_for(pin.role, pin.action), purpose="mutant_latest",
                                   request=pin.action["release_id"])
        return references(latest)


class M2(ReleaseController):
    verifier_type = RelabelingVerifier


class M3(ReleaseController):
    def inputs_match(self, role, witness, action, current, scoped):
        if role == "appr" and action["contract"] == "A":
            current = dict(current)
            current[config_key(action)] = witness["consumed_inputs"][config_key(action)]
        return super().inputs_match(role, witness, action, current, scoped)


class M4(ReleaseController):
    def witness_matches(self, role, witness, action, snapshot):
        if role == "appr":
            action = dict(action, **witness["bound_target"])
        return super().witness_matches(role, witness, action, snapshot)


class M5(ReleaseController):
    def sync_limit(self):
        return 0
