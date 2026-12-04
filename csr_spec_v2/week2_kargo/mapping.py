"""Compile public Stage policy structure into frozen v2 declarations."""

from decimal import Decimal
import re

from csr_spec_v2.adapters.kargo import extract_facts
from csr_spec_v2.compiler import digest


PART = re.compile(r"(\d+(?:\.\d*)?|\.\d+)(ns|us|µs|μs|ms|s|m|h)")
NANOS = {"ns": 1, "us": 1000, "µs": 1000, "μs": 1000, "ms": 1000000, "s": 10**9, "m": 60*10**9, "h": 3600*10**9}
STAGE, FREIGHT, APPROVAL = "/kargo/stage", "/kargo/freight", "/kargo/approved"


def duration(value):
    if value in (None, "0"):
        return 0
    text = value.lstrip("+-")
    parts = list(PART.finditer(text))
    if not parts or "".join(part[0] for part in parts) != text:
        raise ValueError(f"Unsupported native duration representation: {value}")
    total = sum(int(Decimal(part[1]) * NANOS[part[2]]) for part in parts)
    return -total if value.startswith("-") else total


def upstream_key(index):
    return f"/kargo/upstream/u{index}"


def observed_orig(record):
    origin = record or {}
    return {"kind": origin.get("kind", ""), "name": origin.get("name", "")}


def normalized(case):
    stage = case["stage"] or {}
    freight = case["freight"] or {}
    stage_meta = stage.get("metadata", {})
    meta = freight.get("metadata", {})
    status = freight.get("status") or {}
    verified = status.get("verifiedIn") or {}
    approved = status.get("approvedFor") or {}
    current = status.get("currentlyIn") or {}
    sources = []
    for req in (stage.get("spec") or {}).get("requestedFreight") or ():
        declared = req.get("sources") or {}
        sources.append({"origin": observed_orig(req.get("origin")),
                        "stages": declared.get("stages") or [],
                        "direct": declared.get("direct", False),
                        "strategy": declared.get("availabilityStrategy") or "OneOf",
                        "required_soak_ns": duration(declared.get("requiredSoakTime")),
                        "auto_promotion_options": declared.get("autoPromotionOptions")})
    bundle = extract_facts({"freight_id": meta.get("name", ""), "origin": observed_orig(freight.get("origin")),
                            "verified_stages": sorted(verified),
                            "verified_at": {name: (info or {}).get("verifiedAt") for name, info in verified.items()},
                            "approved_stages": sorted(approved),
                            "stage_sources": sources, "clock": case["clock"]}, {"request_id": case["case_id"]})
    facts = bundle["state"]
    stage_fact = {"present": case["stage"] is not None, "namespace": stage_meta.get("namespace", ""),
                  "name": stage_meta.get("name", ""), "requested": facts["stage_sources"]}
    freight_fact = {"present": case["freight"] is not None, "namespace": meta.get("namespace", ""),
                    "freight_id": facts["freight_id"], "origin": facts["origin"]}
    upstreams = sorted({name for req in facts["stage_sources"] for name in req["stages"]})
    snapshots = {STAGE: stage_fact, FREIGHT: freight_fact, APPROVAL: {"approved_stages": facts["approved_stages"]}}
    for index, stage_name in enumerate(upstreams):
        record = verified.get(stage_name) or {}
        snapshots[upstream_key(index)] = {
            "name": stage_name, "verified_stages": [x for x in facts["verified_stages"] if x == stage_name],
            "verified_at": facts["verified_at"].get(stage_name),
            "longest_completed_ns": duration(record.get("longestCompletedSoak")),
            "current_since": (current.get(stage_name) or {}).get("since"),
        }
    request = {"request_id": bundle["request"]["request_id"], "stage_definition": stage_fact,
               "action": {"request_id": bundle["request"]["request_id"], "stage": stage_fact["name"],
                          "namespace": stage_fact["namespace"], "freight_id": facts["freight_id"]}}
    return {"stage": stage_fact, "upstreams": upstreams, "facts": facts, "snapshot": snapshots, "request": request}


def limits(model, listing=False):
    sources = model["stage"]["requested"]
    origins = [(item["origin"]["kind"], item["origin"]["name"]) for item in sources]
    if len(set(origins)) != len(origins):
        return "repeated origin clauses need ordered Kargo fallback semantics"
    if any(item["strategy"] not in ("OneOf", "All") for item in sources):
        return "upstream availability strategy outside the public OneOf/All vocabulary"
    if listing and any(item["auto_promotion_options"] for item in sources):
        return "listing-specific automatic promotion current-occupancy filter"
    fact_by_stage = {name: model["snapshot"][upstream_key(i)] for i, name in enumerate(model["upstreams"])}
    if any(item["required_soak_ns"] > 0 and any(fact_by_stage[name]["current_since"] is not None
           for name in item["stages"]) for item in sources):
        return "ongoing soak requires typed current-time minus start-time and max with completed soak"
    return None


def declaration(model):
    stage = model["stage"]
    upstreams = {name: n for n, name in enumerate(model["upstreams"])}
    note = "External Kargo fields are copied into the same etcd namespace. The transaction locks only the observed mirrors."
    states = {alias: {"etcd_key": key, "observability": "external_mirrored", "max_sync_lag_note": note}
              for alias, key in (("stage", STAGE), ("freight", FREIGHT), ("approval", APPROVAL))}
    for index in upstreams.values():
        states[f"upstream_{index}"] = {"etcd_key": upstream_key(index), "observability": "external_mirrored",
                                       "max_sync_lag_note": note}
    predicates = {}

    def clause(name, expression, alias=None):
        predicates[name] = {"kind": "runtime_predicate", "expr": expression}
        if alias is not None:
            predicates[name]["state_ref"] = alias
        return {"ref": name}

    context = [
        clause("stage_definition", "value == request.stage_definition", "stage"),
        clause("same_project", "value.present == true and state.freight.present == true and value.namespace == state.freight.namespace", "stage"),
    ]
    candidates = []
    for index, req in enumerate(stage["requested"]):
        stem = f"source_{index}_"
        origin = req["origin"]
        same_origin = clause(stem + "origin", f"value.origin.kind == {origin['kind']!r} and value.origin.name == {origin['name']!r}", "freight")
        paths = [
            clause(stem + "approval", "state.stage.name in value.approved_stages", "approval"),
            clause(stem + "direct", "true" if req["direct"] else "false", "stage"),
        ]
        upstream_checks = []
        for branch, name in enumerate(req["stages"]):
            expression = f"{name!r} in value.verified_stages"
            if req["required_soak_ns"] > 0:
                expression += f" and value.current_since == null and value.longest_completed_ns >= {req['required_soak_ns']}"
            upstream_checks.append(clause(stem + f"verified_{branch}", expression, f"upstream_{upstreams[name]}"))
        all_required = req["strategy"] == "All"
        if upstream_checks:
            paths.append({"all_of" if all_required else "any_of": upstream_checks})
        else:
            paths.append(clause(stem + "no_upstreams", "true" if all_required else "false", "stage"))
        candidates.append({"all_of": [same_origin, {"any_of": paths}]})
    matching = {"any_of": candidates} if candidates else clause("no_requested_freight", "false", "stage")
    return {"contract_id": "kargo_" + digest(stage)[:16], "schema_version": "csr-spec-v2",
            "grant_key_template": None, "state_keys": states, "predicates": predicates,
            "justification": {"all_of": [*context, matching]},
            "consumption": {"mode": "unspecified"}, "idempotency": {"mode": "unspecified"}}


def race_model(case_id):
    origin = {"kind": "Warehouse", "name": "warehouse"}
    return normalized({"case_id": case_id, "clock": None,
        "stage": {"metadata": {"namespace": "exp", "name": "prod"},
                  "spec": {"requestedFreight": [{"origin": origin, "sources": {
                      "stages": ["upstream-a", "upstream-b"], "availabilityStrategy": "OneOf",
                  }}]}},
        "freight": {"metadata": {"namespace": "exp", "name": "raced-freight"}, "origin": origin,
                    "status": {"verifiedIn": {"upstream-b": {}}}}})
