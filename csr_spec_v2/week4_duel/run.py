"""Capture all paired trials and then audit independent native verdicts."""
from collections import Counter, defaultdict
from itertools import combinations
from math import ceil
from pathlib import Path
from statistics import median
from uuid import uuid4

from csr_spec_exp.experiments import exp4_external_policy as exp4
from csr_spec_exp.experiments.exp5b_decoupled import case_matrix
from csr_spec_v2.week1_common import ROOT, audit_wire, backend, capture, contract, emit, read, require, sha
from csr_spec_v2.week1_regression import ExternalSchedule, PROFILE
from csr_spec_v2.week2_kargo import mapping as km
from csr_spec_v2.week2_kargo import pass1 as kargo
from csr_spec_v2.week2_kargo.native_capture import now, save
from csr_spec_v2.week2_kargo.posthoc import corrected, verify_pass1
from csr_spec_v2.week2_kargo.score import rows, trial_bucket
from csr_spec_v2.week3_sigstore import pass1 as sigstore

from . import bench, maintenance

ARMS, STORE = bench.ARMS, bench.STORE
LOCK = STORE / "duel_preregistration.lock.json"
FINAL = STORE / "csr_spec_v2_w4_duel_freeze.json"
RAW = ROOT / "reports/csr_spec_v2_w4_duel_raw.jsonl"
REPORT = ROOT / "reports/csr_spec_v2_w4_duel_report.md"


def external(run_id, group, case, arm):
    store = backend(run_id, f"w4/external/{case['id']}/{ARMS.index(arm)}")
    schedule = ExternalSchedule(store, case, "flat")
    schedule.engine.gate = bench.engine(contract(PROFILE[case["profile"]][0]), arm)
    schedule.apply(case["events"])
    raw = capture(store, schedule, record="w4_external", group=group, case_id=case["id"], source=case["source"],
                  trace=case["id"], profile=case["profile"], adapter_mode=case["adapter_mode"],
                  external_requests=schedule.raw_requests, implementation=arm, system=arm, arm=arm)
    return raw


def replay(run_id, project, arm, model, declaration, limited=(), mutate=None, full_read=False, expected=None):
    base = {"record": "w4_replay", "project": project, "arm": arm, "case_id": model["request"]["request_id"],
            "expected_cas": expected, "race": mutate is not None}
    if limited:
        return base | {"result": {"outcome": "UNEXPRESSIBLE", "reason": limited, "etcd_operations": 0}}
    return base | sigstore.replay(run_id, f"{project}/{ARMS.index(arm)}", model, declaration, mutate, full_read,
                                  lambda spec, model: bench.engine(spec, arm, model))


def execute():
    require(not any(path.exists() for path in (LOCK, RAW, REPORT, FINAL)), "Week 4 archive already present")
    prior = verify_pass1()
    previous = read(sigstore.FINAL)
    require(previous["raw_sha256"] == sha(sigstore.RAW) and previous["report_sha256"] == sha(sigstore.REPORT),
            "Week 3 archive changed")
    exp4.verify_baselines()
    _, policy = exp4.load_frozen_policies()
    external_cases = case_matrix(policy)
    kc, sc = kargo.checked_inputs(), sigstore.checked_inputs()
    pins = read(STORE / "maintenance_intake_checked.json")
    require(all(sha(ROOT / path) == value for path, value in pins.items()), "Maintenance fixture drift")
    sources = sorted(Path(__file__).parent.glob("*.py")) + [Path(__file__).with_name("preregister.json")]
    save(LOCK, {"at_utc": now(), "week2_first_pass_sha256": prior, "week3_freeze_sha256": sha(sigstore.FINAL),
                "sources": {str(p.relative_to(ROOT)): sha(p) for p in sources}, "maintenance": pins,
                "baseline_inputs": {str(p.relative_to(ROOT)): sha(p) for p in
                                    (exp4.POLICIES, kargo.CASES, kargo.TRUTH, sigstore.INPUTS, sigstore.TRUTH)},
                "protocol": read(Path(__file__).with_name("preregister.json")),
                "case_ids": {"Exp4": [case["id"] for _, case in external_cases],
                             "Kargo": [c["case_id"] for c in kc], "Sigstore": [c["case_id"] for c in sc]},
                "race_cases": {"Kargo": kargo.RACES, "Sigstore": sigstore.RACES}})
    run_id = uuid4().hex
    with RAW.open("x", encoding="utf-8") as stream:
        emit(stream, {"record": "w4_design", "run_id": run_id, "preregistration_sha256": sha(LOCK)})
        for arm in ARMS:
            for group, case in external_cases:
                emit(stream, external(run_id, group, case, arm))
            for case in kc:
                model = corrected(case)
                emit(stream, replay(run_id, "Kargo", arm, model, km.declaration(model),
                                    km.limits(model, case["source"] == "upstream_listing")))
            for ident, idx, full in kargo.RACES:
                model = km.race_model(ident)
                emit(stream, replay(run_id, "Kargo", arm, model, km.declaration(model),
                                    mutate=(km.upstream_key(idx), {"verified_stages": [], "verified_at": "new observation"}),
                                    full_read=full, expected=idx == 0 and not full))
            for case in sc:
                model = sigstore.normalized(case)
                emit(stream, replay(run_id, "Sigstore", arm, model, sigstore.nested_declaration(model), model["unsupported"]))
            for ident, key, full, expected in sigstore.RACES:
                model = sigstore.nested_fixture(ident)
                emit(stream, replay(run_id, "Sigstore", arm, model, sigstore.nested_declaration(model),
                                    mutate=(key, {"verified": False, "reasons": ["new trust observation"]}),
                                    full_read=full, expected=expected))
        for record in maintenance.run():
            emit(stream, record | {"record": "w4_maintenance"})
        bench.run(stream)


def audit_external(raw):
    proof = exp4.audit(raw)
    wire = audit_wire(raw)
    tx = {e["seq"]: e for e in raw["etcd_revision_log"] if e["kind"] == "txn"}
    return [{"step": row["step"], "actual": row["actual"], "cas": row["cas"],
             "reason": row["reason"],
             "wire": sorted(tx[attempt["txn_seq"]]["compares"]) if attempt["txn_seq"] is not None else [],
             "read": sorted(attempt["gate_snapshot"]["cells"]), "ledger": bool(row["ledger_entry"]),
             "expected": verdict["expected"]["outcome"]}
            for row, attempt, verdict in zip(wire, raw["attempts"], proof["attempts"], strict=True)]


def adjudicate():
    require(read(LOCK)["sources"] == {file: sha(ROOT / file) for file in read(LOCK)["sources"]},
            "Week 4 measurement source drift")
    all_rows = rows(RAW)
    tables = defaultdict(dict)
    truth = {"Kargo": {r["case_id"]: r for r in rows(kargo.TRUTH)},
             "Sigstore": {r["case_id"]: r for r in rows(sigstore.TRUTH)}}
    verdicts = Counter()
    race_checks = Counter()
    maint = []
    times = defaultdict(list)
    for row in all_rows:
        event = row["record"]
        if event == "w4_external":
            group = "Exp4+" if row["group"] != "exp4" else "Exp4"
            values = audit_external(row)
            tables[group, row["case_id"]][row["arm"]] = values
            for value in values:
                verdicts[group, row["arm"], "match" if value["actual"] == value["expected"] else "oracle_difference"] += 1
                if value["actual"] == "committed" and value["expected"] != "committed":
                    verdicts[group, row["arm"], "unauthorized_accepts"] += 1
        elif event == "w4_replay":
            p, ident, arm = (row[key] for key in ("project", "case_id", "arm"))
            checked = sigstore.audit(row)
            if row["race"]:
                race_checks[p, arm, checked["cas"] is row["expected_cas"]] += 1
                bucket = "Race control"
            else:
                bucket = trial_bucket(truth[p][ident], row["result"])
            verdicts[p, arm, bucket] += 1
            tables[p, ident][arm] = [{"step": ident, "actual": row["result"]["outcome"],
                                      "reason": row["result"]["reason"], "cas": checked["cas"] if checked else None,
                                      "wire": checked["wire"] if checked else [], "read": checked["read"] if checked else [],
                                      "ledger": bool(row.get("evidence", {}).get("ledger_entry")), "expected": bucket}]
        elif event == "w4_maintenance":
            maint.append(row)
        elif event == "w4_latency":
            times[row["project"], row["arm"]].append(row)
    discrepancies = []
    for (group, case_id), trials in tables.items():
        require(set(trials) == set(ARMS), f"Unpaired case {case_id}")
        for a, b in combinations(ARMS, 2):
            for x, y in zip(trials[a], trials[b], strict=True):
                require(x["step"] == y["step"], "Misaligned attempt")
                changes = [key for key in ("actual", "cas", "ledger", "read", "wire") if x[key] != y[key]]
                if changes:
                    discrepancies.append((group, case_id, x["step"], a, b, {k: [x[k], y[k]] for k in changes}))
    planned = read(LOCK)["case_ids"]
    require(len(tables) == sum(map(len, planned.values())) + len(kargo.RACES) + len(sigstore.RACES), "Missing paired cases")
    require(len(maint) == 8 and len(times) == 9 and all(len(items) == 24 for items in times.values()), "Missing maintenance or timing units")
    require(all(len(items) == len({(r["replicate"], r["step"]) for r in items}) for items in times.values()), "Repeated timing cell")
    timed_discrepancies = []
    for project in ("Conforma", "Kargo", "Sigstore"):
        by_arm = {arm: {(r["replicate"], r["step"]):
                  (r["outcome"], r["evidence"]["txn_if"], tuple(r["evidence"]["locked_keys"]),
                   tuple(sorted(r["evidence"]["snapshot_revisions"])), bool(r["evidence"]["committed_ledger"]))
                  for r in times[project, arm]} for arm in ARMS}
        if len({tuple(sorted(items.items())) for items in by_arm.values()}) != 1:
            timed_discrepancies.append(project)
    return tables, verdicts, race_checks, maint, times, discrepancies, timed_discrepancies


def render():
    tables, verdicts, races, maint, times, discrepancies, timed_discrepancies = adjudicate()
    sorted_groups = ("Exp4", "Exp4+", "Kargo", "Sigstore")
    correctness = Counter(group for group, _ in tables)
    lines = ["# CSR-Spec v2 Week 4 — paired engineering comparison", "",
             f"Real etcd v3.5.5. Plan SHA-256 `{sha(LOCK)}`. Raw SHA-256 `{sha(RAW)}`.", "",
             "## Paired correctness", "",
             f"**{len(tables)} cases × 3 arms = {len(tables)*3} units.** "
             "The two evaluators implement the same observed-mirror semantics. "
             "Kargo uses the factual post-hoc field projection in all arms. "
             "Exp4+ includes digest rollback and two race controls.",
             "", "| Suite | Cases | Arm | Verdict counts |", "|---|---:|---|---|"]
    for group in sorted_groups:
        for arm in ARMS:
            values = [f"{label}: {n}" for (p, a, label), n in sorted(verdicts.items()) if (p, a) == (group, arm)]
            lines.append(f"| {group} | {correctness[group]} | {arm} | {', '.join(values)} |")
    lines += ["", f"Real-etcd race controls: **{sum(n for (_, _, passed), n in races.items() if passed)}"
              f"/{sum(races.values())}** passed. This includes the supplementary full-read controls.",
              f"Pairwise differences in verdict, CAS result, ledger effect, read set, or lock set: **{len(discrepancies)}**."]
    for p, ident, step, a, b, delta in discrepancies:
        lines.append(f"- {p} / {ident} / {step} · {a} versus {b} · `{delta}`")
    lines += ["", "## Maintenance", "",
              "| Change | DSL files / hunks / LOC | Handwritten files / hunks / LOC | Omitted dependency caught |",
              "|---|---:|---:|---|"]
    for row in maint:
        dsl, hand = ("/".join(str(row[key][m]) for m in ("files", "hunks", "loc")) for key in ("dsl", "handwritten"))
        omission = row["omission_control"]
        lines.append(f"| {row['operation']} | {dsl} | {hand} | {omission['required_key'] if omission else '—'} |")
    lines += ["", "LOC counts inserted and removed lines. Frozen engine LOC changed: **0**. "
              "The strong handwritten baseline co-locates its condition and support in each branch. "
              "These controlled edits therefore establish neither a two-location requirement nor a declaration LOC advantage. "
              "All omitted-lock cases were checked on read and compare plans offline. "
              "The before/after files and full diffs are retained.", "",
              "## Repeated verification and wall-clock latency", "",
              "| Project | Arm | n | ec calls | Bandit calls | Repeated tool calls | Predicate evaluations / repeats | p50 / p95 ms | Txn.If p50 / p95 ms |",
              "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    def pcts(samples):
        values = sorted(samples)
        return f"{median(values):.3f} / {values[ceil(len(values) * .95) - 1]:.3f}" if values else "—"

    for (project, arm), records in times.items():
        ec, bandit, tr, ev, rep = (sum(item[key] for item in records) for key in
                                  ("ec_calls", "bandit_calls", "tool_repeats", "predicate_evaluations", "predicate_repeats"))
        end_to_end = pcts([x["elapsed_ms"] for x in records])
        txn = pcts([x["evidence"]["txn_ms"] for x in records if x["evidence"]["txn_ms"] is not None])
        lines.append(f"| {project} | {arm} | {len(records)} | {ec} | {bandit} | {tr} | {ev} / {rep} | {end_to_end} | {txn} |")
    lines += ["", "Conforma uses actual ec v0.10.69 and Bandit 1.9.2 from the local fixture. "
              "Kargo and Sigstore use sealed native evidence replay and time the policy predicates and etcd transactions. "
              "Both flat-cache arms use the same verifier-result cache in the timing harness, keyed on the Conforma "
              "inputs or the scanned source hash. Per-predicate reuse is counted separately inside each gate. "
              "The full revalidation arm evaluates the same policy and uses the same minimum-witness locking, "
              "with both caches disabled. "
              "Timing columns use the sample median and the nearest-rank 95th percentile per project. "
              f"Timed outcome, read, lock, CAS or ledger parity differences: {', '.join(timed_discrepancies) or 'none'}.", ""]
    with REPORT.open("x", encoding="utf-8") as stream:
        stream.write("\n".join(lines))
    save(FINAL, {"at_utc": now(), "preregistration_sha256": sha(LOCK), "report_sha256": sha(REPORT),
                 "raw_sha256": sha(RAW), "cases": len(tables), "pairwise_discrepancies": len(discrepancies),
                 "timing_units": sum(map(len, times.values()))})
    print("Week 4 sealed", len(tables), len(discrepancies), sha(RAW))


if __name__ == "__main__":
    execute()
    render()
