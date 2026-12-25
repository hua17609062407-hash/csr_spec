"""Validator observation regimes, independent challenge, and live proposition tests."""

from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from time import perf_counter_ns
import json
import subprocess
import sys

from csr_spec_v3 import e4, e2, planning as p

from . import independent_wire_decode as wire
from . import transport as io
from . import validator as v
from .common import L2, L4, emit, pack, require, select_archive


def timed(fun, *args):
    start = perf_counter_ns()
    value = fun(*args)
    return value, (perf_counter_ns() - start) / 1e6


def clean_model(reference, state, revision):
    if reference.ident == "C2":
        return e2.legacy_control_plan(state, revision, reference.request)[1]
    return p.Engine(reference.case, reference.commitment, p.CSR, p.BOUNDED).plan(
        state, revision, reference.request)[1]


def align_c2(store):
    store.change(e4.fresh_values(v.C2))
    _, S, _ = store.snapshot()
    grant = deepcopy(S["/approval/g1"]["value"])
    grant["versions"]["policy"] = S["/policy/ver"]["rev"]
    store.change({"/approval/g1": grant})


def regime_seal(stream, data, run, work):
    kargo = data.cases["K014"]
    cases = data.episodes | {
        "clean_K014": data.episodes["drop_export_dep"] | {"layer": "clean"},
        "clean_C2": data.episodes["drop_spent"] | {"layer": "clean"},
    }
    sealed = []
    work.mkdir(parents=True, exist_ok=True)
    for label, item in cases.items():
        ref = v.episode_reference(label, kargo)
        S = item["S"]
        rev = max(cell["rev"] for cell in S.values())
        body = clean_model(ref, S, rev) if label.startswith("clean_") else item["wire"]
        tx = wire.transaction(pack(body), p.MODELED)
        axes = v.finite_axes(ref, S, rev)
        (flags, visited, example), elapsed = timed(v.future_domain, tx, ref, S, axes, rev)
        sealed.append({"label": label, "layer": item["layer"], "fixture": ref.ident, "mode": ref.commitment,
                       "S": S, "wire": body, "axes": axes, "revision": rev, "flags": flags,
                       "reject": bool(flags), "visited": visited, "example": example, "ms": elapsed})
    path = work / "regime-c-phase-one.json"
    frozen = pack(sealed)
    with path.open("xb") as stream_one:
        stream_one.write(frozen)
        stream_one.flush()
    path.chmod(0o444)
    digest = sha256(frozen).hexdigest()
    emit(stream, "a1_domain_seal", sha256=digest, decisions=sealed)
    result = subprocess.run([sys.executable, "-B", "-m", "csr_spec_v3_1.challenge", "--seal", str(path),
                             "--sha", digest, "--archive", str(data.path), "--run", run],
                            capture_output=True, timeout=90, check=True)
    challenge = json.loads(result.stdout)
    require(sha256(path.read_bytes()).hexdigest() == digest, "Domain verdict changed after challenge")
    emit(stream, "a1_independent_challenge", **challenge)
    return sealed, challenge


def bounded_information(stream, data, sealed):
    observations = {}
    for row in select_archive(data.path, "e2_episode"):
        if row["arm"] == "D" and ((row["layer"] == "L2" and row["path"] == "compiler_backend_fault")
                                 or row["layer"] == "L4"):
            observations[row["root"]] = row["T"]
    results = []
    for row in sealed:
        label = row["label"]
        if label.startswith("clean_"):
            continue
        ref = v.episode_reference(label, data.cases["K014"])
        S, rev = row["S"], row["revision"]
        plan = wire.transaction(pack(row["wire"]), p.MODELED)
        flags_a, elapsed_a = timed(v.s_only, plan, ref, S, rev)
        flags_b, elapsed_b = timed(v.specified_pair, plan, ref, S, observations[label], rev)
        recorded = {"label": label, "layer": row["layer"], "fixture": ref.ident, "mode": ref.commitment,
                    "S_only": flags_a, "S_only_ms": elapsed_a, "specified_S_T": flags_b,
                    "specified_S_T_ms": elapsed_b, "future_domain": row["flags"],
                    "future_domain_ms": row["ms"], "future_domain_successors": row["visited"]}
        emit(stream, "a1_boundary", **recorded)
        results.append(recorded)
    return results


def assess_live(store, receipt, S, t_revision, T, ref, s_revision):
    require(receipt.before_revision >= t_revision, "The transaction predates the observed T")
    _, before, _ = store.snapshot(receipt.before_revision)
    require(before == T, "Unexpected write changed the isolated state")
    _, after, after_raw = store.snapshot(receipt.revision)
    actual = store.observe(receipt, before, after)
    independent = ref.at(S, T, s_revision)
    found = v.flags(receipt.plan, independent, T, ref.commitment)
    return {"s_revision": s_revision, "t_revision": t_revision, "flags": found,
            "writes": actual, "readback_response": after_raw.decode(), "readback": after,
            "bytes_written": sum(len(pack(value)) for value in actual.values()),
            "expected_writes": independent["writes"], **receipt.record()}


def inflight(stream, data, run):
    rows = []
    for label in ("drop_export_dep", "drop_spent"):
        ref = v.episode_reference(label, data.cases["K014"])
        for mutant in (False, True):
            store = io.Store(io.namespace(run, "a1-inflight", f"{ref.ident}-{int(mutant)}"))
            if ref.ident == "C2":
                align_c2(store)
                change = {"/single_use/g1": {"grant": "g1", "request_id": "other"}}
            else:
                store.change(ref.case.values)
                change = {"/release/provenance_ref": {"ref": "ticket-B"}}
            rev, S, _ = store.snapshot()
            planned = clean_model(ref, S, rev)
            if mutant:
                planned = e2.edit_wire(planned, label, S)
            _, T1, _ = store.snapshot()
            warning = v.specified_pair(wire.transaction(pack(planned), p.MODELED), ref, S, T1, rev)
            store.change(change)
            t_revision, T2, _ = store.snapshot()
            receipt = store.submit(planned)
            checked = assess_live(store, receipt, S, t_revision, T2, ref, rev)
            out = {"label": label, "mutant": mutant, "online_warnings": warning,
                   "T1_equals_S": T1 == S, "post_validation_change": change, **checked}
            emit(stream, "a1_post_validation", **out)
            rows.append({k: out[k] for k in ("label", "mutant", "online_warnings", "CAS", "flags", "bytes_written")})
    return rows


def proposition(stream, data, run):
    s006 = data.cases["S006"]
    ref = v.Reference("S006", s006, p.O1, s006.request)
    warning = next(r for r in s006.exports["warn_flags"].values() if r["op"] == "any_verified")
    out = []
    for variant in ("O1_control", "M7a_wrong_rev", "M7b_wrong_obs_val"):
        store = io.Store(io.namespace(run, "a2-o1", variant))
        store.change(s006.values)
        rev, S, _ = store.snapshot()
        model = p.Engine(s006, p.O1, p.CSR).plan(S, rev)[1]
        if variant == "M7a_wrong_rev":
            model = io.mutate_put(model, lambda value: value | {"observed_at_revision": rev - 1})
        elif variant == "M7b_wrong_obs_val":
            name = next(iter(s006.exports["warn_flags"]))
            model = io.mutate_put(model, lambda value: value | {"observed": {
                "warn_flags": value["observed"]["warn_flags"] | {name: not value["observed"]["warn_flags"][name]}}})
        store.change({name: S[name]["value"] | {"verified": False} for name in warning["keys"]})
        t_revision, T, _ = store.snapshot()
        row = {"variant": variant, "fixture": s006.id,
               **assess_live(store, store.submit(model), S, t_revision, T, ref, rev)}
        emit(stream, "a2_proposition", **row)
        out.append(row)
    for name in ("K014", "C2"):
        ref = v.episode_reference("drop_spent" if name == "C2" else "drop_export_dep", data.cases["K014"])
        for variant in ("empty_failure_control", "M8_else_put"):
            store = io.Store(io.namespace(run, "a2-else", f"{name}-{variant}"))
            if name == "C2":
                align_c2(store)
                changed = {"/single_use/g1": {"grant": "g1", "request_id": "other"}}
            else:
                store.change(ref.case.values)
                changed = {"/release/provenance_ref": {"ref": "ticket-B"}}
            rev, S, _ = store.snapshot()
            model = clean_model(ref, S, rev)
            if variant == "M8_else_put":
                model = model | {"failure": [io.put("/rogue/fail_write", {"probe": True}, p.MODELED)]}
            store.change(changed)
            t_revision, T, _ = store.snapshot()
            row = {"variant": variant, "fixture": name,
                   **assess_live(store, store.submit(model), S, t_revision, T, ref, rev)}
            emit(stream, "a2_proposition", **row)
            out.append(row)
    return [{k: row[k] for k in ("variant", "fixture", "flags", "CAS", "bytes_written")} for row in out]


def historical(stream, rows):
    verified = 0
    for index, row in enumerate(rows, 1):
        payload = pack(row["wire"])
        # Only the logical prefix is needed to decode an archived wire plan.
        from base64 import b64decode
        absolute = b64decode(row["wire"]["compare"][0]["key"], validate=True).decode()
        prefix = absolute.split("/e1d/", 1)[0] + "/e1d/" + row["case"] + "/"
        serial = absolute[len(prefix):]
        prefix += serial.split("/", 1)[0] + "/"
        plan = wire.transaction(payload, prefix)
        expected = plan.then if row["CAS"] else plan.otherwise
        ledger_key = next(key for key in plan.then if key.startswith("/release_ledger/"))
        ledger = row["ledger_readback"]
        exact = (wire.holds(plan, row["T"]) == row["CAS"] and expected == row["observed_writes"] and
                 (not row["CAS"] or (ledger["value"] == expected[ledger_key] and ledger["rev"] == row["commit_rev"])))
        verified += exact
        emit(stream, "a3_archived_crosscheck", ordinal=index, fixture=row["case"], arm=row["arm"],
             matches=exact, CAS=row["CAS"], commit_rev=row["commit_rev"], decoded_then=plan.then,
             decoded_failure=plan.otherwise, decoded_compares=plan.compares, observed_writes=row["observed_writes"],
             source_response="sealed normalized v3 readback")
    return {"matches": verified, "total": len(rows), "new_live_raw_request_response": 11}


def run(stream, data, run_id, work):
    sealed, adversarial = regime_seal(stream, data, run_id, work)
    boundaries = bounded_information(stream, data, sealed)
    crossed = inflight(stream, data, run_id)
    props = proposition(stream, data, run_id)
    review = historical(stream, data.crosschecks)
    return {"boundaries": boundaries, "domain_challenge": adversarial, "inflight": crossed,
            "proposition": props, "decoder": review}
