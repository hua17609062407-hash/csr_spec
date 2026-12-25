"""Generate the paper listing with the production serializer and count source lines."""

import io
from pathlib import Path
import tokenize

from csr_spec_v3 import planning as p

from . import independent_wire_decode as wire
from .common import ROOT, emit, pack


def loc(file):
    lines = file.read_text(encoding="utf-8").splitlines()
    annotations = set()
    for token in tokenize.generate_tokens(io.StringIO("\n".join(lines)).readline):
        if token.type == tokenize.COMMENT and not lines[token.start[0] - 1][:token.start[1]].strip():
            annotations.add(token.start[0])
    return sum(bool(line.strip()) and index not in annotations for index, line in enumerate(lines, 1))


def run(stream, data):
    case = data.cases["V3S06"]
    S = {key: {"rev": 1, "value": value} for key, value in case.values.items()}
    listing = {"fixture": case.id, "contract": case.contract, "exports": case.exports, "initial": case.values,
               "request": case.request, "grant": case.grant, "commitment": p.O3_WITNESS, "plans": {}}
    for label, mode, strategy in (("O3_Static", p.O3_STATIC, p.MIN), ("O3_Witness", p.O3_WITNESS, p.BOUNDED)):
        _, body, _ = p.Engine(case, mode, p.CSR, strategy).plan(S, 1)
        decoded = wire.transaction(pack(body), p.MODELED)
        listing["plans"][label] = {"keys": [key for key, *_ in decoded.compares], "wire": body}
    emit(stream, "c_listing", **listing)
    core = sorted((ROOT / "csr_spec_v2" / name) for name in
                  ("cache.py", "compiler.py", "expressions.py", "gate.py", "receipts.py", "static.py", "witness.py"))
    # Include physical JSON schema lines in the frozen eight-file core.
    paths = {"v2_core": core + [ROOT / "csr_spec_v2/schema.json"],
             "v2_1_bounded": [ROOT / "csr_spec_v2_1/witness_bounded.py"],
             "v3_extension": sorted((ROOT / "csr_spec_v3").glob("*.py")),
             "v3_1_experiments": sorted((ROOT / "csr_spec_v3_1").glob("*.py"))}
    counts = {group: {file.relative_to(ROOT).as_posix():
                      loc(file) if file.suffix == ".py" else sum(bool(line.strip()) for line in file.read_text().splitlines())
                      for file in files} for group, files in paths.items()}
    emit(stream, "c_loc", counts=counts)
    return {"listing": listing, "counts": counts}
