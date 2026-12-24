"""Sources and declarations for the v3 platform tracks."""

from copy import deepcopy
from dataclasses import dataclass, field

from csr_spec_v2.compiler import read_definition
from csr_spec_v2.week2_kargo.mapping import APPROVAL, FREIGHT, STAGE, declaration, limits, upstream_key
from csr_spec_v2.week2_kargo.pass1 import checked_inputs as kargo_inputs
from csr_spec_v2.week2_kargo.posthoc import corrected
from csr_spec_v2.week3_sigstore.pass1 import checked_inputs as sig_inputs, nested_declaration, normalized
from csr_spec_v2.week1_e2e import VerificationReceipt
from csr_spec_v2.receipts import sign
from csr_spec_exp.experiments.exp2_orthogonal_contracts import action

from .common import ROOT, jsonl, require

PROVENANCE = "/release/provenance_ref"
PUBLIC_RECEIPT_TEST_KEY = b"CSR-Spec v3 public experiment receipt fixture"


@dataclass
class Case:
    platform: str
    id: str
    origin: str
    model: dict
    contract: dict
    exports: dict
    cohort: str = "frozen"
    native: dict = field(default_factory=dict)
    evidence_key: bytes | None = None

    @property
    def values(self):
        return self.model["snapshot"]

    @property
    def request(self):
        return self.model["request"]

    @property
    def grant(self):
        return "trusted-verification-receipt" if self.platform == "Conforma" else "admission"

    def description(self):
        return {"case": self.id, "platform": self.platform, "origin": self.origin, "cohort": self.cohort,
                "contract": self.contract, "exports": self.exports, "initial": self.values,
                "request": self.request, "grant": self.grant, "native": self.native,
                "public_fixture_key": self.evidence_key.decode() if self.evidence_key else None}


def origin(source):
    return "native_supplement" if source == "supplement" else "native_upstream"


def sig_case(entry, native, cohort="frozen", shared=False):
    model = normalized(entry)
    if shared:
        aliases = {}
        for image in model["layout"]["images"]:
            for group in image["groups"]:
                for index, alias in enumerate(group["authorities"]):
                    value = model["snapshot"][f"/sigstore/{alias}"]
                    if value["name"] == "shared":
                        first = aliases.setdefault(value["name"], alias)
                        if first != alias:
                            group["authorities"][index] = first
                            del model["snapshot"][f"/sigstore/{alias}"]
    flags = {}
    for image in model["layout"]["images"]:
        if not image["groups"]:
            flags[image["alias"] + "_no_match"] = {"op": "no_match_warning", "key": f"/sigstore/{image['alias']}"}
        for group in image["groups"]:
            if group["mode"] == "warn":
                flags[group["alias"]] = {"op": "any_verified", "keys": [f"/sigstore/{a}" for a in group["authorities"]]}
    return Case("Sigstore", entry["case_id"], origin(entry["source"]), model, nested_declaration(model),
                {"warn_flags": flags}, cohort, native)


def supplemental_entry(probe):
    return {"case_id": probe["id"], "source": "supplement",
            "images": [{"reference_valid": True, "matching_error": False, "no_match_mode": probe["noMatch"],
                        "groups": {group["id"]: {
                            "mode": group["mode"], "custom_policy": False,
                            "authority_names": [a["id"] for a in group["authorities"]],
                            "authorities": {str(i): {"verified": a["verified"], "name": a["id"],
                                                     "kind": "static", "reasons": []}
                                            for i, a in enumerate(group["authorities"])}}
                            for group in probe["groups"]}}]}


def sigstore(cases, evidence):
    labels = {r["case_id"]: r for r in jsonl(ROOT / "jianghua/csr_spec_v2_week3/csr_spec_v2_w3_sigstore_native_truth.jsonl")}
    accepted = []
    for entry in sig_inputs():
        label = labels[entry["case_id"]]
        case = sig_case(entry, label)
        if label["native"] == "NATIVE_ALLOW" and not case.model["unsupported"]:
            accepted.append(case)
    require(len(accepted) == 49, f"Expected 49 supported Sigstore passes, got {len(accepted)}")
    supplements = [sig_case(supplemental_entry(p), evidence[p["id"]], "native_supplement_v3", p["id"] == "V3S04")
                   for p in cases]
    for probe, case in zip(cases, supplements, strict=True):
        for image in case.model["layout"]["images"]:
            for group, declared in zip(image["groups"], sorted(probe["groups"], key=lambda g: g["id"]), strict=True):
                observed = any(case.values[f"/sigstore/{a}"]["verified"] for a in group["authorities"])
                require(observed == case.native["per_policy"][declared["id"]]["verified"], "Native per-policy observation disagrees")
    return accepted + supplements


def kargo_case(entry, label, cohort="frozen"):
    model = corrected(entry)
    contract = declaration(model)
    model["snapshot"][PROVENANCE] = {"ref": "ticket-A"}
    contract["state_keys"]["provenance"] = {"etcd_key": PROVENANCE, "observability": "etcd_native_linearizable"}
    positions = {name: index for index, name in enumerate(model["upstreams"])}
    routes = []
    for index, req in enumerate(model["stage"]["requested"]):
        def predicate(name):
            return f"source_{index}_{name}"

        match = predicate("origin")
        routes.extend([
            {"when": [match, predicate("approval")], "basis": {"kind": "approval", "stages": [model["stage"]["name"]]}},
            {"when": [match, predicate("direct")], "basis": {"kind": "direct", "stages": []}},
        ])
        if req["strategy"] == "All":
            checks = [predicate(f"verified_{i}") for i in range(len(req["stages"]))] or [predicate("no_upstreams")]
            keys = [upstream_key(positions[name]) for name in req["stages"]]
            routes.append({"when": [match, *checks], "basis": {"kind": "verified", "stages": req["stages"]},
                           "observation_keys": keys})
        else:
            for i, name in enumerate(req["stages"]):
                routes.append({"when": [match, predicate(f"verified_{i}")],
                               "basis": {"kind": "verified", "stages": [name]},
                               "observation_keys": [upstream_key(positions[name])]})
    model["raw"] = entry
    return Case("Kargo", entry["case_id"], origin(entry["source"]), model, contract,
                {"promotion_basis": routes,
                 "provenance_ref": {"key": PROVENANCE, "field": "ref", "origin": "constructed_external_export"}},
                cohort, label)


def kargo():
    labels = {r["case_id"]: r for r in jsonl(ROOT / "jianghua/csr_spec_v2_week2/csr_spec_v2_w2_kargo_native_truth.jsonl")}
    result = []
    for entry in kargo_inputs():
        label = labels[entry["case_id"]]
        if label["native"] == "NATIVE_ALLOW" and limits(corrected(entry), "listing" in entry["source"]) is None:
            result.append(kargo_case(entry, label))
    require(len(result) == 10, f"Expected ten supported Kargo passes, got {len(result)}")
    return result


def conforma(ready, ec_result):
    contract = read_definition(ROOT / "csr_spec_v2/contracts/conforma.yaml")
    request = action("r1")
    request = request | {"action": request.copy()}
    receipt = VerificationReceipt.from_ec(ec_result, "r1").__dict__
    require(receipt["ec_success"], "Conforma D0 must pass native verification")
    snapshot = {"/artifact/app": {"digest": receipt["resolved_digest"]},
                "/policy/ver": {"policy_sha256": receipt["policy_sha256"], "public_key_sha256": receipt["public_key_sha256"]},
                "/verification_receipts/r1": sign(receipt, PUBLIC_RECEIPT_TEST_KEY),
                PROVENANCE: {"ref": "ticket-A"}}
    contract["state_keys"]["provenance"] = {"etcd_key": PROVENANCE, "observability": "etcd_native_linearizable"}
    contract["ledger_fields"]["provenance_ref"] = "state.provenance.ref"
    return Case("Conforma", "V3C01", "constructed_external_export", {"request": request, "snapshot": snapshot}, contract,
                {"receipt_fields": deepcopy(contract["ledger_fields"]),
                 "provenance_ref": {"key": PROVENANCE, "field": "ref", "origin": "constructed_external_export"}},
                "real_oci_receipt", {"receipt": receipt, "rotated_key": ready["keys"]["rotated"]}, PUBLIC_RECEIPT_TEST_KEY)
