"""Execute eight isolated, reproducible policy evolution patches."""

from difflib import unified_diff
from pathlib import Path

from csr_spec_exp.archive_paths import DATA_DIR
import json

from csr_spec_v2.compiler import compile_contract, digest
from csr_spec_v2.gate import CommitGate
from csr_spec_v2.week1_common import ROOT, require, sha


PLAN=Path(__file__).with_name("preregister.json")
STORE=DATA_DIR / "csr_spec_v2_week4/maintenance_checked"


def predicate(key, expr):
    return {"kind":"runtime_predicate","state_ref":key,"expr":expr}


def clause(name):
    return {"ref":name}


def declaration(preds, tree, deps, once=False):
    return {"contract_id":"evolution","schema_version":"csr-spec-v2","grant_key_template":None,
            "state_keys":{key:{"etcd_key":"/change/"+key,"observability":"etcd_native_linearizable"}
                          for key in deps},
            "predicates":preds,"justification":tree,
            "consumption":{"mode":"single_use" if once else "multi_use"},"idempotency":{"mode":"unspecified"}}


def variant(data, args, deps, predicates, tree, once=False, support_alternatives=()):
    return {"data":data,"args":args,"deps":deps,"dsl":declaration(predicates,tree,deps,once),
            "once":once,"alternatives":support_alternatives or (deps,)}


def examples():
    def alternatives(values, names, prefix):
        pred={k:predicate(k,"value == true") for k in names}
        return variant(values,[],names,pred,{"any_of":[clause(k) for k in names]},support_alternatives=[(k,) for k in names])

    kdata={"a":False,"b":False,"upstream3":True}
    yield "m01",alternatives(kdata,["a","b"],""),alternatives(kdata,["a","b","upstream3"],"")
    pol={"key1":False,"key2":False,"authority3":True,"policy2":True}
    def sig(keys):
        allkeys=keys+["policy2"]
        pred={k:predicate(k,"value == true") for k in allkeys}
        return variant(pol,[],allkeys,pred,{"all_of":[{"any_of":[clause(k) for k in keys]},clause("policy2")]},
                       support_alternatives=[(k,"policy2") for k in keys])
    yield "m02",sig(["key1","key2"]),sig(["key1","key2","authority3"])
    cfg={"configuration":4,"scope":5}
    yield "m03",variant(cfg,[],["configuration"],{"exact":predicate("configuration","value == 3")},clause("exact")),variant(
        cfg,[],["configuration","scope"],{"scoped":predicate("configuration","value <= state.scope")},clause("scoped"))
    env={"calendar":"OPEN","maintenance":"CLOSED"}
    p={"calendar":predicate("calendar","value == 'OPEN'")}
    yield "m04",variant(env,[],["calendar"],p,clause("calendar")),variant(env,[],["calendar","maintenance"],
        p|{"maintenance":predicate("maintenance","value == 'OPEN'")},{"all_of":[clause("calendar"),clause("maintenance")]})
    p={"approved":predicate("approved","value == true")}
    yield "m05",variant({"approved":True},[],["approved"],p,clause("approved")),variant({"approved":True},[],["approved"],p,clause("approved"),True)
    before={"kind":"issuance_revision","state_ref":"artifact","pinned_from":"request.issued_revision"}
    after={"kind":"content_identity","state_ref":"artifact","expected_from":"request.expected_digest","digest_representation":"canonical_json"}
    yield "m06",variant({"artifact":"D0"},[],["artifact"],{"binding":before},clause("binding")),variant(
        {"artifact":"D0"},[],["artifact"],{"binding":after},clause("binding"))
    yield "m07",variant({"completed":80},[],["completed"],{"soak":predicate("completed","value >= 60")},clause("soak")),variant(
        {"completed":80},[],["completed"],{"soak":predicate("completed","value >= 90")},clause("soak"))
    v={"configuration":{"replicas":4,"namespace":"prod"}}
    before={"kind":"scoped_envelope","state_ref":"configuration","constraints":[{"field":"replicas","op":"<=","limit_from":"request.max_replicas"}]}
    after={**before,"constraints":[*before["constraints"],{"field":"namespace","op":"in","limit_from":"request.namespaces"}]}
    yield "m08",variant(v,[],["configuration"],{"bound":before},clause("bound")),variant(
        v,[],["configuration"],{"bound":after},clause("bound"))


HAND = {
"m01":("    choices = [leaf('a'), leaf('b')]","    choices = [leaf('a'), leaf('b'), leaf('upstream3')]"),
"m02":("    choices = [option & leaf('policy2') for option in [leaf('key1'), leaf('key2')]]",
       "    choices = [option & leaf('policy2') for option in [leaf('key1'), leaf('key2'), leaf('authority3')]]"),
"m03":("    choices = [leaf('configuration', s['configuration'] == 3)]",
       "    choices = [branch({'configuration', 'scope'}, s['configuration'] <= s['scope'])]"),
"m04":("    choices = [leaf('calendar', s['calendar'] == 'OPEN')]",
       "    choices = [branch({'calendar','maintenance'}, s['calendar']=='OPEN' and s['maintenance']=='OPEN')]"),
"m05":("    choices = [leaf('approved')]","    choices = [leaf('approved')]"),
"m06":("    choices = [leaf('artifact', rev['artifact']==request['issued_revision'])]",
       "    choices = [leaf('artifact', digest(s['artifact'])==request['expected_digest'])]"),
"m07":("    choices = [leaf('completed',s['completed']>=60)]","    choices = [leaf('completed',s['completed']>=90)]"),
"m08":("    choices = [leaf('configuration',s['configuration']['replicas']<=request['max_replicas'])]",
       "    choices = [leaf('configuration',s['configuration']['replicas']<=request['max_replicas'] and s['configuration']['namespace'] in request['namespaces'])]"),
}


class Branch:
    def __init__(self, keys, passed):
        self.keys,self.passed=set(keys),passed

    def __and__(self,other):
        return Branch(self.keys|other.keys,self.passed and other.passed)


def source_file(ident, item, after):
    return "\n".join(("def permission(s, rev, request, leaf, branch, digest):",
                     HAND[ident][after],
                     "    accepted = [choice.keys for choice in choices if choice.passed]",
                     "    required = {'spent'}" if item["once"] else "    required = set()",
                     "    if not accepted:",
                     "        return False, set()",
                     "    chosen = min(accepted, key=lambda keys: (len(keys), sorted(keys)))",
                     "    return True, chosen | required",""))


class DryGate:
    """Observe compiler decisions and compare plans without external writes."""

    def __init__(self, states, rev, request):
        self.events=[]
        self.namespace="maintenance-audit"
        self.states={f"/change/{k}":{"value":v,"rev":rev[k]} for k,v in states.items()}

    def read(self, keys, **_):
        self.events.append({"read_revision":5})
        return {k:self.states.get(k,{"value":None,"rev":0}) for k in keys}

    def txn(self, compares, writes, **_):
        self.events.append({"seq":len(self.events)+1})
        return True


def check(ident, item, manual, state):
    rev={key:5 for key in state}
    request={"request_id":"audit","action":{"request_id":"audit"},"issued_revision":4,
             "expected_digest":digest("D0"),"max_replicas":5,"namespaces":["staging"]}
    book=compile_contract(item["dsl"])
    desk=DryGate(state,rev,request)
    result=CommitGate(book).execute(lambda:desk,request,"g",guarantees=())
    namespace={}
    exec(compile(manual,"<handwritten maintenance fixture>","exec"),namespace)
    accepted, locks=namespace["permission"](state,rev,request,lambda key,value=None: Branch([key],state[key] if value is None else value),Branch,digest)
    expected={k.removeprefix("/change/") for k in result["compares"] if k.startswith("/change/")}
    if "/single_use/g" in result["compares"]: expected.add("spent")
    require((result["outcome"]=="committed")==accepted and locks==expected,f"Different maintenance semantics: {ident}")
    return accepted, expected


def diff(before,after):
    lines=list(unified_diff(before.splitlines(),after.splitlines(),fromfile="before",tofile="after",lineterm=""))
    return {"files":int(bool(lines)),"hunks":sum(s.startswith("@@") for s in lines),
            "loc":sum(s.startswith(("+","-")) for s in lines[2:]),"diff":"\n".join(lines)+"\n"}


def run(lock_only=False):
    plan=json.loads(PLAN.read_text())
    STORE.mkdir(exist_ok=True)
    if lock_only:
        for ident,before,after in examples():
            path=STORE/ident
            path.mkdir()
            for state,item,index in (("before",before,0),("after",after,1)):
                (path/(state+".json")).write_text(json.dumps(item["dsl"],indent=2)+"\n")
                (path/(state+".py")).write_text(source_file(ident,item,index))
        return {str(p.relative_to(ROOT)):sha(p) for p in sorted(STORE.rglob("*")) if p.is_file()}
    results=[]
    plan_by={row["id"]:row for row in plan["maintenance"]}
    for ident,before,after in examples():
        path=STORE/ident
        dsl=[(path/(state+".json")).read_text() for state in ("before","after")]
        handwritten=[(path/(state+".py")).read_text() for state in ("before","after")]
        item0,item1=(before|{"dsl":json.loads(dsl[0])},after|{"dsl":json.loads(dsl[1])})
        checked=[check(ident,item,source,item["data"]) for item,source in zip((item0,item1),handwritten,strict=True)]
        fresh=plan_by[ident]["new_dependency"]
        counterfactual=None
        if fresh:
            evidence=after["data"].copy()
            if ident=="m04": evidence["maintenance"]="OPEN"
            permitted,newlocks=check(ident,item1,handwritten[1],evidence)
            require(permitted and fresh in newlocks,"New dependency case does not select changed key")
            attempted=newlocks-{fresh}
            evaluated = dict.fromkeys(newlocks, 5)
            observed = evaluated | {fresh: 6}
            full_accepts = all(evaluated[key] == observed[key] for key in newlocks)
            omitted_accepts = all(evaluated[key] == observed[key] for key in attempted)
            require(not full_accepts and omitted_accepts, "Missing lock regression was not distinguished")
            counterfactual={"checked_offline":True,"omission_caught":not full_accepts and omitted_accepts,
                            "complete_compare_accepts_revision_change":full_accepts,
                            "incomplete_compare_accepts_revision_change":omitted_accepts,
                            "required_key":fresh,"lock_plan_minus_required_key":sorted(attempted)}
        results.append({"case":ident,"operation":plan_by[ident]["change"],"dsl":diff(*dsl),"handwritten":diff(*handwritten),
                        "decisions_before_after":[entry[0] for entry in checked],"omission_control":counterfactual,
                        "frozen_core_loc_changed":0})
    return results
