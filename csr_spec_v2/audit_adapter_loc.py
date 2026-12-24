"""Statically enforce pure field extraction and report Week 1/2 diff metrics."""

import argparse
import ast
from difflib import SequenceMatcher
from hashlib import sha256
import json
from pathlib import Path


ROOT = Path(__file__).parent
CORE = ("schema.json", "compiler.py", "expressions.py", "static.py", "witness.py", "cache.py", "gate.py", "receipts.py")
SPECS = {
    "exp2": "exp2_*.yaml", "github": "github_env.yaml", "github_pr": "github_pr.yaml",
    "aws": "aws_*.yaml", "gcp": "gcp*.yaml", "kyverno": "kyverno_*.yaml", "conforma": "conforma.yaml",
}
PERMITTED = (ast.Return, ast.Dict, ast.List, ast.Tuple, ast.Subscript, ast.Name, ast.Constant, ast.Load)
OUTCOMES = {"allow", "reject", "rejected", "conflict", "committed", "already_committed", "txn", "txn_if"}


def line_count(file):
    return sum(bool(line.strip()) and not line.lstrip().startswith("#") for line in file.read_text(encoding="utf-8").splitlines())


def core_lines():
    return {name: [sha256(line).hexdigest() for line in (ROOT / name).read_bytes().splitlines(keepends=True)] for name in CORE}


def diff_loc(current, previous):
    return sum((a1 - a0) + (b1 - b0)
               for name in current.keys() | previous.keys()
               for tag, a0, a1, b0, b1 in SequenceMatcher(None, previous.get(name, []), current.get(name, []),
                                                            autojunk=False).get_opcodes()
               if tag != "equal")


def adapter(path):
    parsed = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    imports, functions = parsed.body
    if (not isinstance(imports, ast.ImportFrom) or imports.module is not None or imports.level != 1
            or [(x.name, x.asname) for x in imports.names] != [("TypedFactBundle", None)]
            or not isinstance(functions, ast.FunctionDef) or functions.name != "extract_facts"
            or [param.arg for param in functions.args.args] != ["raw_state", "raw_request"]
            or functions.args.posonlyargs or functions.args.kwonlyargs or functions.args.defaults
            or functions.args.vararg or functions.args.kwarg or functions.decorator_list
            or any(arg.annotation for arg in functions.args.args)
            or not isinstance(functions.returns, ast.Name) or functions.returns.id != "TypedFactBundle"):
        raise ValueError(f"Adapter declares an unsupported interface: {path.name}")
    if len(functions.body) != 1 or not isinstance(functions.body[0], ast.Return):
        raise ValueError(f"Adapter must contain a single return: {path.name}")
    body = functions.body[0]
    violations = [node for node in ast.walk(body) if not isinstance(node, PERMITTED)
                  or isinstance(node, ast.Name) and node.id not in {"raw_state", "raw_request"}
                  or isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.lower() in OUTCOMES]
    return {"adapter_field_loc": body.end_lineno - body.lineno + 1, "adapter_decision_branches": len(violations)}


def audit(previous=None):
    current = core_lines()
    delta = diff_loc(current, previous if previous is not None else current)
    rows = {}
    for name, pattern in SPECS.items():
        files = sorted((ROOT / "contracts").glob(pattern))
        if not files:
            raise ValueError(f"Missing contracts for {name}")
        rows[name] = {"contract_decl_lines": sum(map(line_count, files)), **adapter(ROOT / "adapters" / f"{name}.py"),
                      "core_engine_diff_loc": delta}
    extra = {p.stem for p in (ROOT / "adapters").glob("*.py")} - set(SPECS) - {"__init__"}
    if extra:
        raise ValueError(f"Unregistered adapters: {sorted(extra)}")
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--freeze", type=Path)
    args = parser.parse_args()
    result = audit(json.loads(args.freeze.read_bytes())["core_line_sha256"] if args.freeze else None)
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    raise SystemExit(any(row["adapter_decision_branches"] for row in result.values()))
