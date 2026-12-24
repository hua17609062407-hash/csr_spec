"""Handwritten policy branches, dependency lists, flat cache and lock plans."""

from itertools import product

from csr_spec_v2.compiler import canonical, digest
from csr_spec_v2.expressions import get
from csr_spec_v2.receipts import authenticate


def conjunction(*branches):
    return [set().union(*items) for items in product(*branches)]


def disjunction(*branches):
    return [w for branch in branches for w in branch]


class Checks:
    def __init__(self, cells, keys, keep):
        self.cells, self.keys, self.keep = cells, keys, keep
        self.trace = []

    def test(self, name, dependencies, parameters, evaluate):
        anchor = {self.keys[key]: self.cells[self.keys[key]]["rev"] for key in dependencies}
        token = (name, tuple(sorted(anchor.items())), canonical(parameters))
        hit = token in self.keep
        if not hit:
            self.keep[token] = bool(evaluate())
        passed = self.keep[token]
        self.trace.append({"clause_id":name,"kind":"runtime_predicate","accepted":passed,"cache":"hit" if hit else "recomputed",
                           "dependencies":sorted(anchor)})
        return [set(anchor)] if passed else []


def external(name, spec, req, grant, s, rev, check):
    subject = {k:req[k] for k in ("object_id","environment","actor")}
    matches = lambda observed: all(observed[k]==v for k,v in subject.items())
    base = [
        check("policy_pinned",["policy","grant"],None,lambda: rev("policy")==grant["versions"]["policy"]),
        check("time_window",["clock","grant"],None,lambda: grant["valid_from"]<=s("clock")<grant["expires_at"]),
    ]
    if name in ("github_pr","github_env"):
        base += [
            check("review_current",["review"],None,lambda:s("review")["issuer_event"]=="approved" and not s("review")["dismissed"]),
            check("reviewed_artifact",["artifact","grant"],None,lambda:digest(s("artifact")["content"])==grant["evidence"]["artifact_digest"]),
            check("subject_matches",["review"],subject,lambda:matches(s("review"))),
            check("same_review_subject",["grant"],subject,lambda:matches(grant["basis"])),
        ]
        if name=="github_pr":
            base.append(check("head_matches",["head"],req["binding"]["head"],lambda:s("head")==req["binding"]["head"]))
        else:
            reviewer=s("review")["reviewer"]
            base += [check("workflow_matches",["artifact"],req["binding"],lambda:s("artifact")["content"]==req["binding"]),
                     check("reviewer_eligible",["review","policy"],req["actor"],lambda:reviewer in s("policy")["eligible_reviewers"]
                           and (not s("policy")["prevent_self_review"] or reviewer!=req["actor"]))]
    elif name in ("aws_manual","aws_auto"):
        base += [check("subject_matches",["change"],subject,lambda:matches(s("change"))),
                 check("request_payload_matches",["artifact"],req["binding"],lambda:s("artifact")["content"]==req["binding"]),
                 check("calendar_open",["calendar"],None,lambda:s("calendar")["status"]=="OPEN" or s("calendar")["freeze_approved"])]
        if name=="aws_manual":
            base += [check("approved_payload",["artifact","grant"],None,lambda:digest(s("artifact")["content"])==grant["evidence"]["artifact_digest"]),
                     check("issued_for_subject",["grant"],subject,lambda:grant["basis"]["issuer_event"]=="approved" and matches(grant["basis"]))]
        else:
            base.append(check("auto_authority",["eligibility"],None,lambda:all(s("eligibility")[k] for k in
                              ("auto_approvable","auto_requested","iam_auto_approve"))))
    elif name=="gcp":
        base += [check("signed_digest",["artifact","grant"],None,lambda:digest(s("artifact")["content"])==grant["evidence"]["artifact_digest"]),
                 check("request_matches_digest",["artifact"],req["binding"]["digest"],lambda:s("artifact")["content"]["digest"]==req["binding"]["digest"]),
                 check("trusted_attestor",["attestation","policy","grant"],None,lambda:grant["basis"]["issuer_event"]=="approved"
                       and s("attestation")["signed_attestor"]==s("policy")["required_attestor"])]
    else:
        raise ValueError(name)
    return conjunction(*base)


def kargo(model, request, s, check):
    state, candidate = s("stage"), s("freight")
    context = [
        check("stage_definition",["stage"],request["stage_definition"],lambda:state==request["stage_definition"]),
        check("same_project",["stage","freight"],None,lambda:state["present"] and candidate["present"] and state["namespace"]==candidate["namespace"]),
    ]
    matches=[]
    for index,item in enumerate(model["stage"]["requested"]):
        stem=f"source_{index}_"
        origin=check(stem+"origin",["freight"],None,lambda:candidate["origin"]==item["origin"])
        ways=[
            check(stem+"approval",["approval","stage"],None,lambda:state["name"] in s("approval")["approved_stages"]),
            check(stem+"direct",["stage"],None,lambda:item["direct"]),
        ]
        upstreams=[]
        for ix,name in enumerate(item["stages"]):
            field=f"upstream_{model['upstreams'].index(name)}"
            data=s(field)
            upstreams.append(check(stem+f"verified_{ix}",[field],None,lambda:
                             name in data["verified_stages"] and (not item["required_soak_ns"] or
                             data["current_since"] is None and data["longest_completed_ns"]>=item["required_soak_ns"])))
        if upstreams:
            ways.append(conjunction(*upstreams) if item["strategy"]=="All" else disjunction(*upstreams))
        else:
            ways.append(check(stem+"no_upstreams",["stage"],None,lambda:item["strategy"]=="All"))
        matches.append(conjunction(origin,disjunction(*ways)))
    if not matches:
        matches.append(check("no_requested_freight",["stage"],None,lambda:False))
    return conjunction(*context,disjunction(*matches))


def sigstore(model, request, s, check):
    base=check("same_policy_layout",["layout"],request["layout"],lambda:s("layout")==request["layout"])
    requirements=[base]
    for image in model["layout"]["images"]:
        prefix=image["alias"]
        requirements.append(check(prefix+"_reference",[prefix],None,lambda:s(prefix)["reference_valid"] and not s(prefix)["matching_error"]))
        groups=image["groups"]
        if not groups:
            requirements.append(check(prefix+"_fallback",[prefix],None,lambda:s(prefix)["no_match_mode"] in ("allow","warn")))
        for group in groups:
            authority_results=[]
            for alias in group["authorities"]:
                authority_results.append(check(alias,[alias],None,lambda:s(alias)["verified"] is True))
            if group["mode"]=="warn":
                authority_results.append(check(group["alias"]+"_warn",["layout"],None,lambda:True))
            if not authority_results:
                authority_results.append(check(group["alias"]+"_empty",["layout"],None,lambda:False))
            requirements.append(disjunction(*authority_results))
    return conjunction(*requirements)


def conforma(req,s,check):
    receipt=s("receipt")
    checks = [
        check("receipt_success",["receipt"],req["request_id"],lambda:receipt["ec_success"] and receipt["ec_exit_code"]==0
              and receipt["request_id"]==req["request_id"]),
        check("same_artifact",["artifact","receipt"],None,lambda:s("artifact")["digest"]==receipt["resolved_digest"]),
        check("same_policy",["policy","receipt"],None,lambda:s("policy")["policy_sha256"]==receipt["policy_sha256"]),
        check("same_public_key",["policy","receipt"],None,lambda:s("policy")["public_key_sha256"]==receipt["public_key_sha256"]),
    ]
    if "bandit_ok" in receipt:
        checks.append(check("bandit_clean",["receipt"],None,lambda:receipt["bandit_ok"] is True))
    return conjunction(*checks)


class Handwritten:
    def __init__(self,spec,model=None,key=None):
        self.spec,self.model,self.key=spec,model,key
        self.memo={}

    def execute(self, connect, request, grant_id, guarantees=(), before_txn=lambda:None, lose_response=False,audit_label=None):
        spec=self.spec
        req_id=request["request_id"]
        stub={"request":request,"grant":{"id":grant_id}}
        keys={name:key.render(stub) for name,key in spec.states.items()}
        ledger=spec.ledger.render(stub)
        revoked=spec.revoke.render(stub)
        spent=spec.spent.render(stub) if spec.consumption=="single_use" else None
        grant_key=spec.grant.render(stub) if spec.grant else None
        reserved={key for key in (ledger,revoked,spent,grant_key) if key}
        backend=connect()
        cells=backend.read(reserved|set(keys.values()),purpose="commit_snapshot",request=audit_label or req_id)
        result={"txn_seq":None,"gate_snapshot":{"revision":backend.events[-1]["read_revision"],"cells":cells},
                "proof":None,"compares":{},"witness_keys":[],"predicates":[],"ledger_value":None,"failed_clauses":[]}
        def end(outcome,reason):
            return result|{"outcome":outcome,"reason":reason}
        req_digest=digest({'.'.join(f):get(request,f) for f in spec.body_fields}) if spec.idempotency=="body_digest" else None
        if cells[ledger]["rev"]:
            if not req_digest: return end("rejected","ledger_id_in_use")
            if cells[ledger]["value"]["req_digest"]!=req_digest: return end("conflict","request_body_digest_mismatch")
            return end("already_committed","same_request_body_digest")
        if cells[revoked]["rev"] or spent and cells[spent]["rev"]:
            return end("rejected","unavailable_control")
        if grant_key:
            keys["grant"]=grant_key
        decoded={name:cells[key]["value"] for name,key in keys.items()}
        grant=decoded.get("grant")
        if spec.authentication:
            decoded["receipt"]=authenticate(decoded["receipt"],self.key)
            if decoded["receipt"] is None: return end("rejected","untrusted_evidence")
            reserved.add(keys["receipt"])
        checks=Checks(cells,keys,self.memo)
        name=spec.contract_id
        s=decoded.__getitem__
        if name.startswith("kargo_"):
            options=kargo(self.model,request,s,checks.test)
        elif name.startswith("sigstore_"):
            options=sigstore(self.model,request,s,checks.test)
        elif name in ("conforma","conforma_week4"):
            options=conforma(request,s,checks.test)
        else:
            options=external(name,spec,request,grant,s,lambda k:cells[keys[k]]["rev"],checks.test)
        result["predicates"]=checks.trace
        if not options:
            result["failed_clauses"]=[p["clause_id"] for p in checks.trace if not p["accepted"]]
            return end("rejected","no_satisfied_justification")
        witness=min(options,key=lambda w:(len(w|reserved),len(w),sorted(w)))
        wire={key:cells[key]["rev"] for key in sorted(reserved|witness)}
        value={"action":request["action"],"grant":grant_id}
        if req_digest: value["req_digest"]=req_digest
        if spec.authentication:
            value|={key:s("receipt")[path[-1]] for key,path in spec.ledger_fields.items()}
        writes={ledger:value}
        if spent: writes[spent]={"request_id":req_id,"grant":grant_id}
        result.update(witness_keys=sorted(witness),compares=wire)
        before_txn()
        outcome=backend.txn(wire,writes,purpose="release",request=audit_label or req_id,lose_response=lose_response)
        result["txn_seq"]=backend.events[-1]["seq"]
        if outcome is False: return end("rejected","snapshot_changed_before_txn")
        result["ledger_value"]=value
        return end("committed" if outcome else "response_lost","published")
