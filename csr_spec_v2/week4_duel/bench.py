"""Paired repeated-verification measurement with an identical CAS transport."""

from contextlib import contextmanager
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path

from csr_spec_exp.archive_paths import DATA_DIR
from secrets import token_bytes
from time import perf_counter_ns
from uuid import uuid4
import json
import os
import subprocess
import sys

from csr_spec_v2.compiler import compile_contract, read_definition
from csr_spec_v2.gate import CommitGate
from csr_spec_v2.receipts import sign
from csr_spec_v2.week1_common import ROOT, backend, emit, read, require, seed, sha, write
from csr_spec_v2.week1_e2e import VerificationReceipt
from csr_spec_v2.week2_kargo.mapping import declaration as kargo_decl, race_model as kargo_fixture

from .handwritten import Handwritten


STORE=DATA_DIR / "csr_spec_v2_week4"
ARMS=("CSR-Spec v2","Handwritten_FlatCache","FullReverify_Correct")
STEPS=("stable_a","repeat_a","partial_change","repeat_b","active_evidence_lost","repeat_negative")


class NoCache:
    def refresh(self,_observed): pass

    def get(self, token, anchors, compute):
        return compute(),False


def engine(contract, arm, model=None, key=None):
    if arm==ARMS[1]:
        return Handwritten(contract,model,key)
    gate=CommitGate(contract,"flat",key)
    if arm==ARMS[2]: gate.cache=NoCache()
    return gate


def timings(store,result):
    tx=next((row for row in reversed(store.events) if row["seq"]==result["txn_seq"]),None)
    return {"txn_if":tx["succeeded"] if tx else None,
            "wire_compares":tx["wire_compares"] if tx else None,
            "snapshot_revisions":{k:v["rev"] for k,v in result["gate_snapshot"]["cells"].items()},
            "locked_keys":sorted(tx["compares"]) if tx else [],
            "committed_ledger":result["ledger_value"],
            "txn_ms":tx["rpc_latency_ns"]/1e6 if tx else None}


def local_bench(stream, project, model, declaration, losing_key, winning_key, replicate, arm):
    run_id=uuid4().hex
    store=backend(run_id,f"w4latency/{project}")
    seed(store,model["snapshot"])
    gate=engine(compile_contract(declaration),arm,model)
    seen=set()
    for index, step in enumerate(STEPS):
        if index in (2,4):
            key=losing_key if index==2 else winning_key
            original=model["snapshot"][key].copy()
            if "verified_stages" in original: original.update(verified_stages=[],verified_at=f"observation-{index}")
            else: original.update(verified=False,reasons=[f"observation-{index}"])
            write(store,{key:original},"external:timed_fixture")
        request=model["request"]|{"request_id":f"r{index}","action":{"request_id":f"r{index}"}}
        start=perf_counter_ns()
        result=gate.execute(lambda:store,request,"admission",guarantees=())
        elapsed=(perf_counter_ns()-start)/1e6
        keys=result["gate_snapshot"]["cells"]
        repeat=0
        measured=0
        for leaf in result["predicates"]:
            mark=(leaf["clause_id"],tuple((d,keys[d]["rev"]) for d in leaf["dependencies"]))
            if leaf["cache"]!="hit":
                repeat+=mark in seen
                measured+=1
                seen.add(mark)
        emit(stream,{"record":"w4_latency","project":project,"arm":arm,"replicate":replicate,"step":step,"elapsed_ms":elapsed,
                     "predicate_evaluations":measured,"predicate_repeats":repeat,"ec_calls":0,"bandit_calls":0,"tool_repeats":0,
                     "outcome":result["outcome"],"evidence":timings(store,result)})


def worker():
    from csr_spec_v2 import week1_registry
    week1_registry.RUNTIME=Path(os.environ["CSR_W4_REGISTRY_RUNTIME"])
    week1_registry.run()


@contextmanager
def native_worker(directory=STORE):
    env={name:os.environ[name] for name in ("PATH","HOME")}
    env["PYTHONDONTWRITEBYTECODE"]="1"
    env["CSR_W4_REGISTRY_RUNTIME"]=str(directory/"conforma_registry")
    with (directory/"conforma_worker.stderr").open("x") as log:
        process=subprocess.Popen(["unshare","-Urn","sh","-c",
            'ip link set lo up && exec "$1" -m csr_spec_v2.week4_duel.bench --worker',"w4worker",sys.executable],
            cwd=ROOT,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=log,text=True)
        def receive():
            line=process.stdout.readline()
            require(line,"Week 4 Conforma worker failed")
            result=json.loads(line)
            require("error" not in result,str(result.get("error")))
            return result
        def call(op,**kwargs):
            emit(process.stdin,{"op":op,**kwargs})
            return receive()
        try:
            yield receive(),call
        finally:
            process.stdin.close()
            try: process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.terminate()
                process.wait(timeout=10)


def bandit(source):
    env=os.environ|{"PYTHONPATH":str(STORE/"tools"),"PYTHONDONTWRITEBYTECODE":"1"}
    cmd=[sys.executable,"-m","bandit","--quiet","--format","json",str(source)]
    start=perf_counter_ns()
    process=subprocess.run(cmd,env=env,text=True,capture_output=True,timeout=30)
    elapsed=(perf_counter_ns()-start)/1e6
    report=json.loads(process.stdout)
    require(process.returncode==0 and not report["errors"] and not report["results"],"Diagnostic scan failed")
    return {"command":cmd,"stdout":process.stdout,"stderr":process.stderr,"exit":process.returncode,"elapsed_ms":elapsed,
            "raw_sha256":sha256(process.stdout.encode()).hexdigest(),"clean":True}


def conforma_bench(stream, ready, call, replicate, arm):
    store=backend(uuid4().hex,"w4latency/conforma")
    key=token_bytes(32)
    policy={"policy_sha256":ready["policy_sha256"],"public_key_sha256":ready["keys"]["trusted"]}
    mirror={"digest":ready["digests"]["D0"]}
    seed(store,{"/artifact/app":mirror,"/policy/ver":policy})
    spec=read_definition(ROOT/"csr_spec_v2/contracts/conforma.yaml")
    spec["contract_id"]="conforma_week4"
    spec["predicates"]["bandit_clean"]={"kind":"runtime_predicate","expr":"evidence.bandit_ok == true"}
    spec["justification"]["all_of"].append({"ref":"bandit_clean"})
    gate=engine(compile_contract(spec),arm,key=key)
    call("tag",image="D0")
    tools={}
    observed=set()
    pred_seen=set()
    for i,step in enumerate(STEPS):
        key_role="trusted" if i<4 else "rotated"
        if i==4: write(store,{"/policy/ver":policy|{"public_key_sha256":ready["keys"]["rotated"]}},"external:rotate_policy")
        source=Path(__file__).with_name("scan_a.py" if i<2 else "scan_b.py")
        inv={"ec_calls":0,"bandit_calls":0,"tool_repeats":0}
        reports={}
        start=perf_counter_ns()

        def materialize(kind,identity,attempt):
            token=(kind,identity)
            if token not in tools or arm==ARMS[2]:
                inv[kind+"_calls"]+=1
                inv["tool_repeats"]+=token in observed
                observed.add(token)
                tools[token]=attempt()
                reports[kind]=tools[token]
            return tools[token]

        ec=materialize("ec",(mirror["digest"],key_role,policy["policy_sha256"]),lambda:call("verify",key=key_role))
        scan=materialize("bandit",sha(source),lambda:bandit(source))
        request_id=f"r{i}"
        receipt=asdict(VerificationReceipt.from_ec(ec,request_id))|{"bandit_ok":scan["clean"],"bandit_json_sha256":scan["raw_sha256"]}
        write(store,{"/verification_receipts/"+request_id:sign(receipt,key)},"external:verifier_receipt")
        action={"request_id":request_id,"release_id":"w4", "principal":"alice","target_env":"prod",
                "artifact_id":"app","config_id":"demo","window":"fixed"}
        result=gate.execute(lambda:store,action|{"action":action},"verification",guarantees=())
        elapsed=(perf_counter_ns()-start)/1e6
        local=0
        repeats=0
        for leaf in result["predicates"]:
            anchor=(leaf["clause_id"],tuple((d,result["gate_snapshot"]["cells"][d]["rev"]) for d in leaf["dependencies"]))
            if leaf["cache"]!="hit":
                local+=1
                repeats+=anchor in pred_seen
                pred_seen.add(anchor)
        emit(stream,{"record":"w4_latency","project":"Conforma","arm":arm,"replicate":replicate,"step":step,
                     "elapsed_ms":elapsed,"predicate_evaluations":local,"predicate_repeats":repeats,"outcome":result["outcome"],
                     "tool_evidence":reports,"receipt":receipt,"evidence":timings(store,result),**inv})


def run(stream):
    from csr_spec_v2.week3_sigstore.pass1 import nested_fixture,nested_declaration
    from csr_spec_v2.week2_kargo.mapping import upstream_key
    km=kargo_fixture("latency")
    sm=nested_fixture("latency")
    with native_worker() as (ready,call):
        emit(stream,{"record":"w4_toolchain","worker":ready,"bandit":"1.9.2"})
        for n in range(4):
            ordered=ARMS[n%len(ARMS):]+ARMS[:n%len(ARMS)]
            for arm in ordered:
                local_bench(stream,"Kargo",km,kargo_decl(km),upstream_key(0),upstream_key(1),n,arm)
                local_bench(stream,"Sigstore",sm,nested_declaration(sm),"/sigstore/a_i0_p0_a0","/sigstore/a_i0_p1_a0",n,arm)
                conforma_bench(stream,ready,call,n,arm)


if __name__=="__main__" and "--worker" in sys.argv:
    worker()
