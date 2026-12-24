"""Capture official Sigstore test inputs and native matching/verifier observations."""
from pathlib import Path

from csr_spec_exp.archive_paths import DATA_DIR
import os
import re
import subprocess
import json
from time import perf_counter

from csr_spec_v2.week1_common import ROOT, emit, require, read, sha
from csr_spec_v2.week2_kargo.native_capture import now, save
from csr_spec_v2.week2_kargo.posthoc import verify_pass1

STORE = DATA_DIR / "csr_spec_v2_week3"
UPSTREAM = STORE / "policy-controller"
GO = STORE / "toolchain/go/bin/go"
TRUTH = STORE / "csr_spec_v2_w3_sigstore_native_truth.jsonl"
INPUTS = STORE / "csr_spec_v2_w3_sigstore_inputs.jsonl"
LOCK = STORE / "csr_spec_v2_w3_sigstore_native_truth.lock.json"
INTAKE = STORE / "csr_spec_v2_w3_sigstore_intake.json"
UPSTREAM_COMMIT = "36603894f3b34cb6efe7d481a16931e4d346f745"
FILE = "pkg/webhook/validator_test.go"
TABLES = ("TestValidatePodSpec", "TestValidatePodSpecNonDefaultNamespace", "TestValidatePolicy",
          "TestPolicyControllerConfigNoMatchPolicy")
INTEGRATION = "TestValidatePolicyAttestation"
PREFIX = "CSR_SIGSTORE_CAPTURE "


def env():
    return os.environ | {"GOTOOLCHAIN":"local","GOMODCACHE":str(STORE/"gomodcache"),
                         "GOCACHE":str(STORE/"gocache"),"GOMAXPROCS":"8","CGO_ENABLED":"0"}


def capture_source(source, name):
    offset = source.index("func " + name + "(")
    ending = source.index("\nfunc ", offset+1)
    part = source[offset:ending]
    if name.startswith("TestValidatePodSpec"):
        anchor, = re.findall(r"(?m)^\s*got := v.validatePodSpec\(testContext[^\n]+", part)
        labels = 'map[string]string{"test":"test"}' if "NonDefault" in name else "map[string]string{}"
        ns = '"my-secure-ns"' if "NonDefault" in name else "system.Namespace()"
        hook = f'csrPod(t,testContext,{ns},"Pod",{labels},test.ps,got,mode,"")'
    elif name == "TestPolicyControllerConfigNoMatchPolicy":
        anchor, = re.findall(r"(?m)^\s*got := v.validatePodSpec\(testCtx[^\n]+", part)
        hook = 'csrPod(t,testCtx,system.Namespace(),"pod",map[string]string{},testPodSpec,got,tc.noMatchPolicy,"")'
    else:
        anchor, = re.findall(r"(?m)^\s*got, gotErrs := ValidatePolicy\([^\n]+",part)
        is_integration = name == INTEGRATION
        ref = "digestAtt" if is_integration else "digest"
        tag = "integration" if is_integration else "upstream"
        hook = f'csrPolicy(t,testContext,{ref},test.policy,got,gotErrs,"{tag}","enforce")'
    return part.replace(anchor,anchor+"\n"+hook,1).replace("func "+name,"func TestCSR_"+name[4:],1)


def setup():
    previous = verify_pass1()
    commit = subprocess.check_output(["git","rev-parse","HEAD"],cwd=UPSTREAM,text=True).strip()
    require(commit == UPSTREAM_COMMIT, "Unpinned Sigstore source")
    files = (FILE, "pkg/webhook/validator.go", "pkg/policy/policy_test.go", "pkg/policy/validate_test.go", "go.mod", "go.sum")
    if not INTAKE.exists():
        save(INTAKE,{"at_utc":now(),"commit":commit,"go":subprocess.check_output([GO,"version"],text=True,env=env()).strip(),
                    "sha256":{file:sha(UPSTREAM/file) for file in files},"scope_tables":TABLES,"integration":INTEGRATION,
                    "upstream_policy_package":"Run all policy package unit tests as audit. Parse/compile and verifier lifecycle tests lack an image admission decision.",
                    "partition":"Every independent admission table input. Empty and enforce duplicates collapse; transport wrappers and delete/scale permutations excluded.",
                    "authority_boundary":"Real native matcher and authority evaluation. Upstream signature/attestation stubs remain exactly where the original test installs them.",
                    "supplements":"Four directly evaluated nested policies: all pass, outer reject, nonmatching glob, warn.",
                    "week2_pass1_sha256":previous})
    src = (UPSTREAM/FILE).read_text()
    extra = (Path(__file__).parent/"capture.go.txt").read_text()
    overlay = STORE/"native_overlay_test.go"
    overlay.write_text(src+"\n"+extra+"\n"+"\n".join(capture_source(src,x) for x in (*TABLES,INTEGRATION)))
    config = STORE/"overlay.json"
    config.write_text(json.dumps({"Replace":{str((UPSTREAM/FILE).resolve()):str(overlay.resolve())}}))
    return config, overlay


def invoke(name, scope, packages, overlay):
    out = STORE/(name+".jsonl")
    start = perf_counter()
    cmd = [GO,"test","-mod=readonly","-p","6","-count=1","-timeout","180s","-json","-overlay",overlay,"-run",scope,*packages]
    with out.open("x",encoding="utf-8") as stream:
        status = subprocess.run(cmd,cwd=UPSTREAM,env=env(),stdout=stream,stderr=subprocess.STDOUT,timeout=950).returncode
    return out,status,perf_counter()-start


def finish(logs, overlay, manifest):
    output = []
    errors = []
    for file,status,elapsed in logs:
        if status:
            errors.append({"file":file.name,"exit":status})
        pending = {}
        for line in file.read_text().splitlines():
            if line.startswith("{"):
                event=json.loads(line)
                if "Output" not in event:
                    continue
                key = event.get("Package"), event.get("Test")
                pieces = (pending.pop(key, "") + event["Output"]).split("\n")
                if pieces[-1]:
                    pending[key] = pieces[-1]
                for matched in pieces[:-1]:
                    if matched.startswith(PREFIX):
                        output.append(json.loads(matched.removeprefix(PREFIX)))
        require(not any(line.startswith(PREFIX) for line in pending.values()), "Truncated Go capture")
    require(output,"Go tests yielded no native rows")
    seen=set()
    with TRUTH.open("x",encoding="utf-8") as truth, INPUTS.open("x",encoding="utf-8") as data:
        for row in output:
            mode = row["variant"] or ("deny" if "ControllerConfigNoMatch" in row["test"] else "enforce")
            ident = row["test"],mode
            if ident in seen: continue
            seen.add(ident)
            case_id=f"S{len(seen):03}"
            emit(truth,{"case_id":case_id,**{k:row[k] for k in ("test","source","native","native_reason")},"variant":mode})
            emit(data,{"case_id":case_id,"source":row["source"],"images":row["images"]})
    save(LOCK,{"at_utc":now(),"intake_sha256":sha(INTAKE),"truth_sha256":sha(TRUTH),"inputs_sha256":sha(INPUTS),
               "capture_sha256":sha(overlay),"overlay_sha256":sha(manifest),"total":len(seen),"execution_errors":errors,
               "logs":[{"path":str(f.relative_to(ROOT)),"sha256":sha(f),"returncode":s,"elapsed_s":e} for f,s,e in logs]})
    print("Native Sigstore seal",len(seen),sha(TRUTH),errors,flush=True)


def run():
    manifest,overlay=setup()
    filters="^("+"|".join((*TABLES,*("TestCSR_"+name[4:] for name in TABLES),"TestCSRNestedAuthorities"))+")$"
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=2) as pool:
        commands=[("official_admission",filters,["./pkg/webhook"]),
                  ("policy_unit_audit",".",["./pkg/policy","./pkg/apis/config"])]
        outcomes=[pool.submit(invoke,*item,manifest) for item in commands]
        logs=[f.result() for f in outcomes]
    logs.append(invoke("registry_integration","^TestCSR_ValidatePolicyAttestation$",["./pkg/webhook"],manifest))
    finish(logs,overlay,manifest)


def seal_preserved_logs():
    specs = (("official_admission", 0), ("policy_unit_audit", 1), ("registry_integration", 0))
    logs = []
    for name, expected in specs:
        path = STORE / (name + ".jsonl")
        events = [json.loads(line) for line in path.read_text().splitlines() if line.startswith("{")]
        package_results = [event for event in events
                           if "Test" not in event and event["Action"] in ("pass", "fail")]
        require(package_results and int(any(e["Action"] == "fail" for e in package_results)) == expected,
                f"Unexpected preserved Go result for {name}")
        logs.append((path, expected, sum(event.get("Elapsed", 0) for event in package_results)))
    finish(logs, STORE / "native_overlay_test.go", STORE / "overlay.json")


if __name__=="__main__":
    import sys
    (seal_preserved_logs if sys.argv[1:] == ["--seal-preserved-logs"] else run)()
