"""Run native Kargo methods against the complete official availability tables."""

from datetime import datetime, timezone
from pathlib import Path

from csr_spec_exp.archive_paths import DATA_DIR
from time import perf_counter
import json
import os
import subprocess

from csr_spec_v2.audit_adapter_loc import core_lines
from csr_spec_v2.week1_common import ROOT, emit, read, require, sha, verify_prior
from csr_spec_v2.week1_freeze import FREEZE


STORE = DATA_DIR / "csr_spec_v2_week2"
KARGO = STORE / "kargo"
GO = STORE / "toolchain/go/bin/go"
INTAKE = STORE / "csr_spec_v2_w2_kargo_intake.json"
TRUTH = STORE / "csr_spec_v2_w2_kargo_native_truth.jsonl"
CASES = STORE / "csr_spec_v2_w2_kargo_inputs.jsonl"
TRUTH_LOCK = STORE / "csr_spec_v2_w2_kargo_native_truth.lock.json"
COMMIT = "0928db6df1cff61f25b50ccf76fac530a67f3d9f"
FREEZE_SHA = "abe443b11ec14ef45d74a4a6f49aef570758511b37a2caddb6c28002f5807447"
TABLES = (
    ("api/v1alpha1/stage_types_test.go", "TestStage_IsFreightAvailable", "direct"),
    ("pkg/api/stage_test.go", "TestListFreightAvailableToStage", "listing"),
)
PREFIX = "CSR_KARGO_CAPTURE "


def now():
    return datetime.now(timezone.utc).isoformat()


def frozen():
    pin = read(FREEZE)
    require(sha(FREEZE) == FREEZE_SHA and pin["status"] == "GO_WEEK1", "Unexpected Week 1 freeze")
    require(pin["core_line_sha256"] == core_lines(), "Week 1 core line change")
    require(all(sha(ROOT / file) == digest for file, digest in pin["all_sha256"].items()), "Week 1 byte change")
    require(verify_prior() == 102, "Historical baseline drift")
    return pin


def git(*args):
    return subprocess.check_output(["git", *args], text=True, cwd=KARGO).strip()


def save(file, row):
    with file.open("x", encoding="utf-8") as stream:
        emit(stream, row)


def environment():
    return os.environ | {"GOTOOLCHAIN": "local", "GOMODCACHE": str(STORE / "gomodcache"),
                         "GOCACHE": str(STORE / "gocache"), "GOMAXPROCS": "8", "CGO_ENABLED": "0"}


def intake():
    frozen()
    require(git("rev-parse", "HEAD") == COMMIT and git("status", "--porcelain") == "", "Unexpected upstream checkout")
    source = {path: sha(KARGO / path) for path in (
        "api/v1alpha1/stage_types.go", "api/v1alpha1/freight_types.go", "pkg/api/stage.go", "pkg/api/warehouse.go",
        *(path for path, _, _ in TABLES))}
    plan = {
        "record": "w2_kargo_intake", "sealed_at_utc": now(), "commit": COMMIT, "official_remote": git("remote", "get-url", "origin"),
        "go_version": subprocess.check_output([GO, "version"], text=True, env=environment()).strip(),
        "go_mod_sha256": sha(KARGO / "go.mod"), "go_sum_sha256": sha(KARGO / "go.sum"), "week1_sha256": FREEZE_SHA,
        "source_sha256": source, "scope": [
            {"method": "(*Stage).IsFreightAvailable", "official_test": TABLES[0][1],
             "include": "Every table row, including nil Stage/Freight and namespace guards."},
            {"method": "ListFreightAvailableToStage", "official_test": TABLES[1][1],
             "include": "Every concrete Freight in every table row, membership from the returned list; no candidate means inventory only."},
        ],
        "screened_surfaces": {
            "server_webhook_and_rollout": "Checked caller fixtures for their use of the same Stage predicate. Target routing, auth, request shape, event handling, pagination, transport replay and cache/API retry permutations are wrapper tests outside the independent predicate-table denominator.",
            "warehouse_and_indexer": "Warehouse-only lookup, index and options tests have no concrete Stage policy; full Stage listing fixtures are included.",
            "controller": "Auto-promotion scheduling, holds and candidate selection are distinct from candidate admission and are outside the two target predicate tables.",
        },
        "supplement_limit": 8, "raw_upstream_tests_unchanged": True,
        "overlay": "Keep original test functions and append observation copies from the exact upstream bodies; execute the original assertions as well.",
    }
    save(INTAKE, plan)


CAPTURE = r'''
func csrCapture(t *testing.T, origin string, stage any, freight any, verdict string, reason string, now time.Time) {
    t.Helper()
    out, e := json.Marshal(map[string]any{
        "source": origin, "upstream_case": t.Name(), "stage": stage, "freight": freight,
        "native": verdict, "native_reason": reason, "clock": now.UTC().Format(time.RFC3339Nano),
    })
    if e != nil { t.Fatal(e) }
    fmt.Println("CSR_KARGO_CAPTURE " + string(out))
}
'''

DIRECT = r'''
            capturedAt := time.Now()
            native := testCase.stage.IsFreightAvailable(testCase.freight)
            verdict := "NATIVE_DENY"
            if native { verdict = "NATIVE_ALLOW" }
            csrCapture(t, "upstream_direct", testCase.stage, testCase.freight, verdict,
                fmt.Sprintf("(*Stage).IsFreightAvailable returned %t; API exposes no reason code", native), capturedAt)
'''

LIST = r'''
            for _, object := range testCase.objects {
                candidate, ok := object.(*kargoapi.Freight)
                if !ok { continue }
                verdict := "NATIVE_DENY"
                reason := "ListFreightAvailableToStage omitted the concrete candidate"
                if err != nil {
                    verdict = "NATIVE_UNDETERMINED"
                    reason = err.Error()
                } else {
                    for _, item := range freight {
                        if item.Name == candidate.Name && item.Namespace == candidate.Namespace {
                            verdict = "NATIVE_ALLOW"
                            reason = "ListFreightAvailableToStage returned the concrete candidate"
                            break
                        }
                    }
                }
                csrCapture(t, "upstream_listing", stage, candidate, verdict, reason, time.Now())
            }
'''

SUPPLEMENTS = r'''
func TestCSRNativeBoundary(t *testing.T) {
    origin := FreightOrigin{Kind: FreightOriginKindWarehouse, Name: "warehouse"}
    other := FreightOrigin{Kind: FreightOriginKindWarehouse, Name: "other-warehouse"}
    t0 := time.Now()
    type fixture struct {
        name string
        strategy FreightAvailabilityStrategy
        verified []string
        approved bool
        origin FreightOrigin
        need time.Duration
        current time.Duration
    }
    cases := []fixture{
        {name:"oneof_only_b_verified", strategy: FreightAvailabilityStrategyOneOf, verified:[]string{"upstream-b"}, origin:origin},
        {name:"oneof_neither_verified", strategy: FreightAvailabilityStrategyOneOf, origin:origin},
        {name:"all_only_b_verified", strategy: FreightAvailabilityStrategyAll, verified:[]string{"upstream-b"}, origin:origin},
        {name:"all_both_verified", strategy: FreightAvailabilityStrategyAll, verified:[]string{"upstream-a","upstream-b"}, origin:origin},
        {name:"oneof_approval_bypass", strategy: FreightAvailabilityStrategyOneOf, approved:true, origin:origin},
        {name:"oneof_approval_wrong_origin", strategy: FreightAvailabilityStrategyOneOf, approved:true, origin:other},
        {name:"oneof_ongoing_soak_not_elapsed", strategy: FreightAvailabilityStrategyOneOf, verified:[]string{"upstream-b"}, origin:origin, need:time.Hour, current:10*time.Minute},
        {name:"oneof_ongoing_soak_elapsed", strategy: FreightAvailabilityStrategyOneOf, verified:[]string{"upstream-b"}, origin:origin, need:time.Hour, current:2*time.Hour},
    }
    for _, q := range cases {
        t.Run(q.name, func(t *testing.T) {
            sources := FreightSources{Stages: []string{"upstream-a","upstream-b"}, AvailabilityStrategy:q.strategy}
            if q.need != 0 { sources.RequiredSoakTime = &metav1.Duration{Duration:q.need} }
            stage := &Stage{ObjectMeta:metav1.ObjectMeta{Name:"prod",Namespace:"exp"}, Spec:StageSpec{
                RequestedFreight:[]FreightRequest{{Origin:origin,Sources:sources}}}}
            freight := &Freight{ObjectMeta:metav1.ObjectMeta{Name:"freight-d0",Namespace:"exp"}, Origin:q.origin}
            freight.Status.VerifiedIn = map[string]VerifiedStage{}
            for _, name := range q.verified { freight.Status.VerifiedIn[name] = VerifiedStage{} }
            if q.approved { freight.Status.ApprovedFor = map[string]ApprovedStage{"prod":{}} }
            if q.current != 0 {
                since := metav1.NewTime(t0.Add(-q.current))
                freight.Status.CurrentlyIn = map[string]CurrentStage{"upstream-b":{Since:&since}}
            }
            n := time.Now()
            allow := stage.IsFreightAvailable(freight)
            verdict := "NATIVE_DENY"
            if allow { verdict = "NATIVE_ALLOW" }
            csrCapture(t, "supplement", stage, freight, verdict,
                fmt.Sprintf("(*Stage).IsFreightAvailable returned %t; API exposes no reason code", allow), n)
        })
    }
}
'''


def overlay():
    directory = STORE / "native_harness"
    directory.mkdir(exist_ok=True)
    paths = {}
    for path, name, kind in TABLES:
        original = (KARGO / path).read_text(encoding="utf-8")
        start = original.index(f"func {name}(")
        stop = original.index("\nfunc ", start + 1)
        test = original[start:stop].replace("func " + name, "func TestCSRNative_" + kind, 1)
        if kind == "direct":
            anchor = "t.Run(testCase.name, func(t *testing.T) {"
            require(test.count(anchor) == 1, "Unexpected direct table structure")
            extra = test.replace(anchor, anchor + DIRECT, 1) + SUPPLEMENTS
        else:
            anchor = "testCase.assertions(t, freight, err)"
            require(test.count(anchor) == 1, "Unexpected listing table structure")
            extra = test.replace(anchor, LIST + "\n" + anchor, 1)
        start_import = original.index("\n")
        augmented = original[:start_import] + '\n\nimport ("encoding/json"; "fmt")' + original[start_import:]
        destination = directory / (kind + "_test.go")
        destination.write_text(augmented + "\n" + CAPTURE + "\n" + extra, encoding="utf-8")
        paths[str((KARGO / path).resolve())] = str(destination.resolve())
    file = directory / "overlay.json"
    file.write_text(json.dumps({"Replace": paths}, indent=2) + "\n", encoding="utf-8")
    return file, directory


def run():
    require(not any(path.exists() for path in (TRUTH, CASES, TRUTH_LOCK)), "Native truth already exists")
    if not INTAKE.exists():
        intake()
    overlay_file, directory = overlay()
    test_selector = "^(TestStage_IsFreightAvailable|TestListFreightAvailableToStage|TestCSRNative_direct|TestCSRNative_listing|TestCSRNativeBoundary)$"
    command = [str(GO), "test", "-mod=readonly", "-p", "6", "-count=1", "-json", "-overlay",
               str(overlay_file), "-run", test_selector, "./api/v1alpha1", "./pkg/api"]
    log = STORE / f"native_go_test_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%f')}.jsonl"
    start = perf_counter()
    with log.open("x", encoding="utf-8") as stream:
        result = subprocess.run(command, env=environment(), cwd=KARGO, stdout=stream, stderr=subprocess.STDOUT)
    require(result.returncode == 0, f"Native Go test failed. See {log}")
    data = [json.loads(line) for line in log.read_bytes().splitlines() if line.startswith(b"{")]
    native_rows = []
    for row in data:
        for line in row.get("Output", "").splitlines():
            if line.startswith(PREFIX):
                native_rows.append(json.loads(line.removeprefix(PREFIX)))
    counts = {source: sum(row["source"] == source for row in native_rows)
              for source in ("upstream_direct", "upstream_listing", "supplement")}
    official = {r["Test"].split("/", 1)[1] for r in data if r.get("Action") == "pass"
                and r.get("Test", "").startswith("TestStage_IsFreightAvailable/")}
    recorded = {r["upstream_case"].split("/", 1)[1] for r in native_rows if r["source"] == "upstream_direct"}
    require(official == recorded and counts == {"upstream_direct": 13, "upstream_listing": 5, "supplement": 8},
            "Official table inclusion is incomplete")
    require(git("status", "--porcelain") == "" and git("rev-parse", "HEAD") == COMMIT, "Upstream sources modified")
    with TRUTH.open("x", encoding="utf-8") as truth, CASES.open("x", encoding="utf-8") as case_stream:
        for index, row in enumerate(native_rows, 1):
            ident = f"K{index:03}"
            emit(truth, {"case_id": ident, "source": row["source"], "upstream_case": row["upstream_case"],
                         "native": row["native"], "native_reason": row["native_reason"]})
            emit(case_stream, {"case_id": ident, "source": row["source"],
                               **{key: row[key] for key in ("stage", "freight", "clock")}})
    save(TRUTH_LOCK, {"sealed_at_utc": now(), "native_truth_sha256": sha(TRUTH), "case_inputs_sha256": sha(CASES),
                      "intake_sha256": sha(INTAKE), "go_test_json": str(log.relative_to(ROOT)), "go_test_sha256": sha(log),
                      "overlay_sha256": {str(p.relative_to(ROOT)): sha(p) for p in sorted(directory.iterdir())},
                      "counts": counts, "elapsed_s": perf_counter() - start, "command": command,
                      "package_passes": [r["Package"] for r in data if r["Action"] == "pass" and "Test" not in r]})
    print("Native truth sealed", counts, sha(TRUTH), flush=True)


if __name__ == "__main__":
    run()
