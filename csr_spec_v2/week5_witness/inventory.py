"""Read-only inventory of the platform code used in frozen v2 replays."""

import ast
from collections import defaultdict
import json

from csr_spec_v2.audit_adapter_loc import adapter
from csr_spec_v2.week1_common import ROOT, read, require
from csr_spec_v2.week2_kargo import native_capture as kargo
from csr_spec_v2.week3_sigstore import native as sigstore

V2 = "csr_spec_v2/"
EXPS = "csr_spec_exp/experiments/"
W1 = V2 + "week1_regression.py"
CONFORMA = V2 + "week1_e2e.py"
CATEGORIES = ("adapter", "projection", "native", "platform_harness")
GO_LITERALS = ("CAPTURE", "DIRECT", "LIST", "SUPPLEMENTS")

PLATFORMS = {
    "GitHub": (("github", "github_pr"), "github_*.yaml"),
    "AWS": (("aws",), "aws_*.yaml"),
    "GCP": (("gcp",), "gcp.yaml"),
    "Kyverno": (("kyverno",), "kyverno_*.yaml"),
    "Conforma": (("conforma",), "conforma.yaml"),
    "Kargo": (("kargo",), "kargo_*.json"),
    "Sigstore": (("sigstore",), "sigstore_*.json"),
    "Exp 2（合成）": (("exp2",), "exp2_*.yaml"),
}


def material_lines(source):
    return {i for i, line in enumerate(source.splitlines(), 1)
            if line.strip() and not line.lstrip().startswith(("#", "//"))}


def span(node):
    decorators = getattr(node, "decorator_list", ())
    return set(range(min([node.lineno, *(d.lineno for d in decorators)]), node.end_lineno + 1))


def python_part(path, symbols=(), exclude=()):
    source = (ROOT / path).read_text(encoding="utf-8")
    tree = ast.parse(source)
    declarations = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            declarations[node.name] = node
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    declarations[target.id] = node
    code = material_lines(source)
    if symbols:
        code &= set().union(*(span(declarations[name]) for name in symbols))
    for name in exclude:
        code -= span(declarations[name])
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and ast.get_docstring(node) is not None:
            code -= span(node.body[0])
    return code


def inventory():
    detail = defaultdict(list)
    claimed = defaultdict(set)

    def code(platform, category, path, symbols=(), exclude=()):
        lines = python_part(path, symbols, exclude)
        require(not claimed[path] & lines, f"Double counted code in {path}")
        claimed[path].update(lines)
        detail[platform].append({"category": category, "path": path, "symbols": list(symbols),
                                 "excludes": list(exclude), "loc": len(lines)})

    branches = {}
    for platform, (names, _) in PLATFORMS.items():
        branches[platform] = 0
        for name in names:
            path = V2 + "adapters/" + name + ".py"
            metric = adapter(ROOT / path)
            require(metric["adapter_decision_branches"] == 0, path + " failed the adapter AST audit")
            branches[platform] += metric["adapter_decision_branches"]
            code(platform, "adapter", path)

    external = "外部平台共享（GitHub / AWS / GCP）"
    code(external, "projection", W1, ("PROFILE", "KEYS", "ExternalSchedule", "external"))
    code(external, "projection", EXPS + "exp4_external_policy.py", ("ext_body", "adapt_request"))
    code(external, "platform_harness", EXPS + "exp5b_decoupled.py", ("case_matrix",))
    code(external, "platform_harness", EXPS + "exp4b_digest_rollback.py", ("fixture",))
    code(external, "platform_harness", EXPS + "exp4_external_oracle.py")

    code("Kyverno", "projection", W1, ("KYVERNO", "kyverno_trial", "r6"))
    code("Kyverno", "platform_harness", EXPS + "exp6_mapping.py", ("window", "generate_jobs"))
    for name in ("exp6_fixtures", "exp6_native"):
        code("Kyverno", "native", EXPS + name + ".py")

    code("Conforma", "projection", CONFORMA, ("VerificationReceipt", "ReleaseChain"))
    code("Conforma", "native", CONFORMA, ("Native",))
    code("Conforma", "platform_harness", CONFORMA, exclude=("Native", "VerificationReceipt", "ReleaseChain"))
    code("Conforma", "native", V2 + "week1_registry.py")
    code("Conforma", "native", EXPS + "exp5a_conforma.py",
         ("REGISTRY", "MANIFEST", "IMAGE", "REPOSITORY", "Registry"))

    for name in ("mapping", "pass1"):
        code("Kargo", "projection", V2 + "week2_kargo/" + name + ".py")
    posthoc = V2 + "week2_kargo/posthoc.py"
    code("Kargo", "projection", posthoc, ("corrected",))
    code("Kargo", "platform_harness", posthoc, exclude=("corrected",))
    code("Kargo", "platform_harness", V2 + "week2_kargo/score.py")
    code("Kargo", "native", V2 + "week2_kargo/native_capture.py", exclude=GO_LITERALS)
    for name in GO_LITERALS:
        detail["Kargo"].append({"category": "native", "path": V2 + "week2_kargo/native_capture.py",
                                "symbols": [name], "loc": len(material_lines(getattr(kargo, name)))})

    pass1 = V2 + "week3_sigstore/pass1.py"
    sigstore_projection = ("checked_inputs", "normalized", "nested_declaration", "replay")
    code("Sigstore", "projection", pass1, sigstore_projection)
    code("Sigstore", "platform_harness", pass1, exclude=sigstore_projection)
    code("Sigstore", "native", V2 + "week3_sigstore/native.py")
    go = ROOT / V2 / "week3_sigstore/capture.go.txt"
    detail["Sigstore"].append({"category": "native", "path": str(go.relative_to(ROOT)),
                               "loc": len(material_lines(go.read_text(encoding="utf-8")))})

    code("Exp 2（合成）", "projection", W1, ("orthogonal",))
    code("Exp 2（合成）", "platform_harness", EXPS + "exp2_oracle.py")

    output = []
    for platform, files in detail.items():
        directory = sigstore.STORE / "declarations" if platform == "Sigstore" else ROOT / V2 / "contracts"
        decls = sorted(directory.glob(PLATFORMS[platform][1])) if platform in PLATFORMS else []
        declaration_files = [{"path": str(p.relative_to(ROOT)),
                              "physical_loc": len(material_lines(p.read_text(encoding="utf-8"))),
                              "expanded_loc": len(json.dumps(read(p), indent=2).splitlines()) if p.suffix == ".json" else
                                              len(material_lines(p.read_text(encoding="utf-8")))} for p in decls]
        counts = {cat: sum(item["loc"] for item in files if item["category"] == cat) for cat in CATEGORIES}
        output.append({"platform": platform, "categories": counts, "platform_code_loc": sum(counts.values()),
                       "adapter_decision_branches": branches.get(platform), "declarations": declaration_files, "files": files})
    overlays = {"Kargo": sorted((kargo.STORE / "native_harness").glob("*_test.go")),
                "Sigstore": [sigstore.STORE / "native_overlay_test.go"]}
    return {"platforms": output, "generated_overlays_including_copied_upstream": {
                name: [{"path": str(p.relative_to(ROOT)), "loc": len(material_lines(p.read_text(encoding="utf-8")))}
                       for p in paths] for name, paths in overlays.items()}}


if __name__ == "__main__":
    print(json.dumps(inventory(), ensure_ascii=False, indent=2))
