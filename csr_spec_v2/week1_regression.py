"""W1-A. Replay the frozen 154 + 12 fixtures against the same compiled core."""

from collections import Counter, defaultdict
from copy import deepcopy
from itertools import product
import json
from uuid import uuid4

from csr_spec_exp.experiments import exp2_orthogonal_contracts as exp2
from csr_spec_exp.experiments import exp4_external_policy as exp4
from csr_spec_exp.experiments.exp5b_decoupled import case_matrix
from csr_spec_exp.experiments import exp6_mapping as kyverno

from . import audit_adapter_loc
from .adapters import aws, exp2 as exp2_fields, gcp, github, github_pr, kyverno as kyverno_fields
from .compiler import digest
from .gate import CommitGate
from .week1_common import REPORTS, ROOT, ScheduleEngine, audit_wire, backend, capture, contract, emit, issue
from .week1_common import read, require, seed, sha, verify_prior, write


RAW = REPORTS / "csr_spec_v2_w1a_raw.jsonl"
STRATEGIES = ("flat", "graph")
ARTIFACT, CONFIG, POLICY, CLOCK = "/artifact/app", "/config/demo", "/policy/ver", "/clock"
CALENDAR = "/calendar/window"
PROFILE = {"github_pr": ("github_pr", github_pr), "github_env": ("github_env", github),
           "aws_manual": ("aws_manual", aws), "aws_auto": ("aws_auto", aws), "gcp": ("gcp", gcp)}
KEYS = {"artifact": ARTIFACT, "policy": POLICY, "calendar": CALENDAR, "review": "/review/basis", "head": "/release/head",
        "change": "/change/subject", "eligibility": "/change/eligibility", "attestation": "/attestor/evidence"}
KYVERNO = {"K01": "kyverno_image", "K02": "kyverno_image", "K03": "kyverno_scope", "K04": "kyverno_scope",
           "K05": "kyverno_window", "K01_race": "kyverno_image", "K05_race": "kyverno_window"}


def new_schedule(store, spec, strategy):
    schedule = exp2.Schedule(store, "csr-v2-" + strategy, "C_EM")
    schedule.engine = ScheduleEngine(store, spec, strategy)
    return schedule


def orthogonal(run_id, strategy, label, scene):
    store = backend(run_id, f"exp2/{label}/{scene}/{strategy}")
    spec = contract("exp2_" + label)
    state = exp2_fields.extract_facts({"artifact": {"clean": True, "content": "D0"},
        "policy": exp2.POLICY_VALUE, "config": exp2.C2 if scene == "S04_before_txn" else exp2.C1}, exp2.action())
    seed(store, {ARTIFACT: state["state"]["artifact"], POLICY: state["state"]["policy"], CONFIG: state["state"]["config"],
                 "/clock": 30, "/acl/prod": exp2.ACL, "/acl/staging": exp2.ACL})
    issue(store, spec, state["request"], label)
    schedule = new_schedule(store, spec, strategy)
    schedule.run(scene)
    return capture(store, schedule, case=f"{label}/{scene}", suite="exp2", contract=label, scenario=scene,
                   system="csr-v2-" + strategy, strategy=strategy)


class ExternalSchedule(exp4.Replay):
    def __init__(self, store, case, strategy):
        self.backend = store
        self.traces = []
        self.requests = {}
        self.raw_requests = {}
        name, self.adapter = PROFILE[case["profile"]]
        self.state = deepcopy(case["initial"]) | {"profile": case["profile"]}
        self.basis = deepcopy(self.state)
        self.projected = self.project(self.state)
        seed(store, {exp4.SOURCE: self.state, exp4.REVIEW: self.basis, CLOCK: 30, **self.projected})
        spec = contract(name)
        example = exp4.ext_body(self.state, {"request_id": "r0", "request_overrides": {}})
        action = exp4.adapt_request(example)
        issue(store, spec, action | example, case["adapter_mode"], start=0, end=1000,
              basis=self.basis, evidence={"artifact_digest": digest(self.projected[ARTIFACT]["content"])})
        self.engine = ScheduleEngine(store, spec, strategy, self.requests)

    def project(self, state):
        return {KEYS[name]: data for name, data in self.adapter.extract_facts(state, {})["state"].items()}

    def apply(self, events):
        for event in events:
            if "change" in event:
                patch = deepcopy(event["change"])
                if "binding" in patch:
                    patch["binding"] = self.state["binding"] | patch["binding"]
                self.state |= patch
                updated = self.project(self.state)
                writes = {key: value for key, value in updated.items() if self.projected.get(key) != value}
                write(self.backend, {exp4.SOURCE: self.state, **writes}, "external:source_transition")
                self.projected = updated
                continue
            name = event["attempt"]
            raw = exp4.ext_body(self.state, event)
            self.raw_requests[name] = raw
            self.requests[name] = self.adapter.extract_facts(self.state, raw)["request"]
            delayed = event["before_txn"] + event["interleave"]
            self.submit(exp4.adapt_request(raw), name, lost=event["lose_response"],
                        interleave=(lambda: self.apply(delayed)) if delayed else None)


def external(run_id, strategy, suite, case):
    name = case["id"]
    store = backend(run_id, f"{suite}/{name}/{strategy}")
    schedule = ExternalSchedule(store, case, strategy)
    schedule.apply(case["events"])
    return capture(store, schedule, case=name, suite=suite, trace=name, source=case["source"], profile=case["profile"],
                   adapter_mode=case["adapter_mode"], external_requests=schedule.raw_requests,
                   system="csr-v2-" + strategy, strategy=strategy, implementation="csr-v2-" + strategy)


def kyverno_trial(run_id, job, initial_artifact, authority):
    case = job["case"]
    store = backend(run_id, "kyverno/" + job["attempts"][0]["step"])
    spec = contract(KYVERNO[case])
    original_image = initial_artifact[ARTIFACT]["content"]["digest"]
    resource = read(kyverno.INPUTS / "staging_3.yaml")
    exception = read(kyverno.INPUTS / "exception.yaml")["spec"]
    limit = exception["conditions"]["all"][0]["value"]
    namespaces = exception["match"]["any"][0]["resources"]["namespaces"]
    scope_rule = read(kyverno.INPUTS / "replicas.yaml")["spec"]["rules"][0]["validate"]["deny"]["conditions"]["any"][0]
    policy = {"trust_key_sha256": authority, "releases_enabled": True}
    if KYVERNO[case] == "kyverno_scope":
        policy |= {"policy_sha256": sha(kyverno.INPUTS / "replicas.yaml"), "exception_sha256": sha(kyverno.INPUTS / "exception.yaml")}
    if job["live"]:
        policy["policy_sha256"] = sha(kyverno.INPUTS / "window.yaml")
    facts = kyverno_fields.extract_facts({"image_digest": original_image, "resource": resource,
                                       "policy": policy, "context": {"status": "OPEN"}}, {})["state"]
    seed(store, {ARTIFACT: {"clean": True, **facts["artifact"]}, CONFIG: facts["config"], POLICY: facts["policy"], CALENDAR: facts["calendar"], CLOCK: 30,
                 "/admission/base_limit": {"max_replicas": scope_rule["value"]}, "/admission/exception": {"enabled": True}})
    first_action = exp2.action(target_env="staging")
    issue(store, spec, first_action, job["contract"], evidence={"artifact_digest": original_image},
          limits={"max_replicas": limit, "allowed_namespaces": namespaces})
    schedule = new_schedule(store, spec, "graph")
    for index, attempt in enumerate(job["attempts"], 1):
        name = attempt["step"]

        def edits(values):
            patches = dict(values)
            if CONFIG in patches:
                patches[CONFIG] = {"replicas": patches[CONFIG]["replicas"], "namespace": attempt["target_env"]}
            return patches

        for patch in attempt["edits"]:
            write(store, edits(patch), "external:" + name)
        after_snapshot = attempt["race"]
        planned = exp2.action(f"r{index}", target_env=attempt["target_env"])
        schedule.submit(planned, name, interleave=(lambda: write(store, edits(after_snapshot), "external:before_txn:" + name))
                        if after_snapshot else None)
    return capture(store, schedule, case=case, suite="kyverno", fixture=job, system="csr-v2-graph", strategy="graph")


def score(row, native):
    wire = audit_wire(row)
    suite = row["suite"]
    if suite == "exp2":
        proof = exp2.audit_trial(row)
    elif suite == "kyverno":
        judgments = []
        for item, case in zip(wire, row["fixture"]["attempts"], strict=True):
            expected = {"allow": "committed", "deny": "rejected"}[native[case["native_pair"]]["admission"]]
            judgments.append({"attempt_id": item["step"], "expected": {"outcome": expected}, "actual": item["actual"], "flags": {}})
        proof = {"attempts": judgments, "counts": {}}
    else:
        proof = exp4.audit(row)

    special = {}
    if row.get("scenario") == "S04_before_txn" or row["case"] in ("C06_race", "B04_race", "K01_race", "K05_race"):
        last, = wire[-1:]
        key = {"C06_race": ARTIFACT, "B04_race": CALENDAR, "K01_race": ARTIFACT, "K05_race": CALENDAR}.get(row["case"], CONFIG)
        special["atomic_abort"] = last["cas"] is False and last["changed_compare_keys"] == [key] and last["ledger_entry"] is None

    if suite == "rollback" or any(item["step"] == "K01_restored" for item in wire):
        judged = wire[-1]
        trace = row["attempts"][-1]
        gate = trace["gate_snapshot"]["cells"]
        pin = gate["/approval/grant-1"]["value"]["versions"]["artifact"]
        writes = [e for e in row["etcd_revision_log"] if e["kind"] == "txn" and ARTIFACT in e["writes"]]
        m1, m2, m3 = (e["revision"] for e in writes)
        special["locks_m3"] = (m1 == pin and m1 < m2 < m3 and judged["actual"] == "committed"
                               and trace["explanation"]["compares"][ARTIFACT] == m3
                               and writes[0]["writes"][ARTIFACT] == writes[2]["writes"][ARTIFACT] != writes[1]["writes"][ARTIFACT])
    if row["case"] == "K03":
        exp = row["attempts"][0]["explanation"]
        special["minimal_exception_witness"] = ("/admission/base_limit" in exp["gate_snapshot"]["cells"]
            and "/admission/base_limit" not in exp["compares"] and "/admission/exception" in exp["compares"]
            and any(p["clause_id"] == "base_rule" and not p["accepted"] for p in exp["predicates"]))
    if suite == "kyverno" and wire[-1]["step"] == "K05_reopened":
        closed, reopened = row["attempts"]
        first, second = (entry["gate_snapshot"]["cells"] for entry in (closed, reopened))
        special["same_grant_reopens"] = (first["/approval/grant-1"] == second["/approval/grant-1"]
            and "/calendar/window" in reopened["explanation"]["compares"] and wire[-1]["actual"] == "committed")
    return {"record": "w1a_score", "suite": suite, "case": row["case"], "strategy": row["strategy"],
            "first_step": row["attempts"][0]["attempt_id"], "source": row.get("source"),
            "wire": wire, "special": special, **proof}


def r6():
    calls = []

    def never_connect():
        calls.append("connect")
        raise ValueError("An unspecified guarantee must abstain before backend construction")

    result = CommitGate(contract("kyverno_unspecified")).execute(never_connect, {}, "unissued")
    require(not calls, "K06 accessed etcd")
    return {"record": "w1a_K06", **result}


def summarize(scored, adapter, abstain, problems, history):
    metrics = defaultdict(Counter)
    discrepancies = []
    pairs = {}
    check_count = Counter()
    for row in scored:
        group = f"{row['suite']}/{row['strategy']}"
        count = metrics[group]
        count["units"] += 1
        count["attempts"] += len(row["attempts"])
        count["matches"] += sum(item["actual"] == item["expected"]["outcome"] for item in row["attempts"])
        count.update(row["counts"])
        for key, verdict in row["special"].items():
            check_count[key] += verdict
            if not verdict:
                discrepancies.append({"case": row["case"], "strategy": row["strategy"], "failed": key})
        if row["suite"] != "kyverno":
            pairs.setdefault((row["suite"], row["case"]), {})[row["strategy"]] = [
                (item["attempt_id"], item["actual"], item["expected"], item["flags"]) for item in row["attempts"]]
    paired = 0
    for ident, pair in pairs.items():
        if set(pair) != set(STRATEGIES) or pair["flat"] != pair["graph"]:
            discrepancies.append({"pair": list(ident), "failed": "strategy_agreement"})
        else:
            paired += len(pair["flat"])
    ordinary = [row for row in scored if row["suite"] == "kyverno" and row["case"] in {"K01", "K02", "K03", "K04", "K05"}]
    kyverno_attempts = sum(len(row["attempts"]) for row in ordinary)
    kyverno_matches = sum(i["actual"] == i["expected"]["outcome"] for row in ordinary for i in row["attempts"])
    gates = {"units": len(scored) == 166, "paired": paired == 115 and not discrepancies,
             "adapter": all(row["adapter_decision_branches"] == 0 for row in adapter.values()),
             "exp2": all(metrics[f"exp2/{s}"]["matches"] == metrics[f"exp2/{s}"]["attempts"] == 80
                         and not any(metrics[f"exp2/{s}"][key] for key in exp2.COUNTERS) for s in STRATEGIES),
             "exp4": all(metrics[f"exp4/{s}"]["matches"] == metrics[f"exp4/{s}"]["attempts"] == 30
                         and not any(metrics[f"exp4/{s}"][key] for key in exp4.CATEGORIES) for s in STRATEGIES),
             "supplemental": all(metrics[f"{group}/{s}"]["matches"] == metrics[f"{group}/{s}"]["attempts"] == total
                                 for s in STRATEGIES for group, total in (("rollback", 2), ("race", 3))),
             "kyverno": kyverno_matches == kyverno_attempts == 11 and metrics["kyverno/graph"]["units"] == 12
                        and metrics["kyverno/graph"]["matches"] == metrics["kyverno/graph"]["attempts"] == 13,
             "minimum_and_atomic": check_count == {"atomic_abort": 14, "locks_m3": 3,
                                                    "minimal_exception_witness": 2, "same_grant_reopens": 1},
             "r6": abstain["outcome"] == "ABSTAIN_UNSPECIFIED" and abstain["etcd_operations"] == 0,
             "historical_integrity": history}
    return {"record": "w1a_summary", "status": "PASS" if all(gates.values()) and not problems else "FAIL",
            "planned_units": 166, "completed_units": len(scored), "gates": gates, "metrics": metrics,
            "paired_attempts": paired, "special_pass_counts": check_count, "K06": abstain,
            "kyverno_ordinary_matches": kyverno_matches, "kyverno_ordinary_attempts": kyverno_attempts,
            "adapter_audit": adapter, "discrepancies": discrepancies, "errors": problems}


def run():
    verify_prior()
    run_id = uuid4().hex
    _, policy = exp4.load_frozen_policies()
    jobs, initial_artifact, authority = kyverno.generate_jobs()
    native = {row["step"]: row for row in map(json.loads, (ROOT / "reports/exp6_kyverno_raw.jsonl").read_bytes().splitlines())
              if row["record"] == "exp6_native_trial"}
    plans = [(orthogonal, (run_id, strategy, label, scene), f"exp2/{label}/{scene}/{strategy}")
             for label, scene, strategy in product(exp2.CONTRACTS, exp2.SCENARIOS, STRATEGIES)]
    plans += [(external, (run_id, strategy, suite, case), f"{suite}/{case['id']}/{strategy}")
              for suite, case in case_matrix(policy) for strategy in STRATEGIES]
    plans += [(kyverno_trial, (run_id, job, initial_artifact, authority), f"kyverno/{job['attempts'][0]['step']}") for job in jobs]
    require(len(plans) == 166, "Wrong preregistered matrix count")
    adapter = audit_adapter_loc.audit()
    require(not any(item["adapter_decision_branches"] for item in adapter.values()), "Adapter decision flow detected")
    rows, scored, problems = [], [], []
    with RAW.open("x", encoding="utf-8") as stream:
        emit(stream, {"record": "w1a_design", "planned_units": len(plans), "run_id": run_id, "adapter_audit": adapter})
        for index, (entry, arguments, plan) in enumerate(plans, 1):
            try:
                row = entry(*arguments)
                rows.append(row)
                emit(stream, {"record": "w1a_trial", **row})
            except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
                problems.append(f"{plan}: {type(error).__name__}: {error}")
                emit(stream, {"record": "w1a_capture_error", "error": problems[-1]})
            if index % 40 == 0:
                print(f"W1-A captured {len(rows)}/{len(plans)}", flush=True)
        emit(stream, {"record": "w1a_capture_lock", "prefix_sha256": sha(RAW), "prefix_bytes": RAW.stat().st_size})
        for row in rows:
            try:
                result = score(row, native)
                emit(stream, result)
                scored.append(result)
            except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
                problems.append(f"{row['suite']}/{row['case']}/{row['strategy']}: {type(error).__name__}: {error}")
                emit(stream, {"record": "w1a_score_error", "error": problems[-1]})
        abstain = r6()
        emit(stream, abstain)
        history = verify_prior() > 0
        summary = summarize(scored, adapter, abstain, problems, history)
        emit(stream, summary)
    print(f"W1-A {summary['status']}, units={summary['completed_units']}, errors={len(problems)}", flush=True)
    return summary["status"] == "PASS"


if __name__ == "__main__":
    raise SystemExit(not run())
