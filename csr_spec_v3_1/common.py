"""Frozen-input checks and archive loading for the v3.1 run."""

from collections import Counter
from dataclasses import dataclass
from gzip import open as gzip_open
from hashlib import file_digest
from math import ceil
from pathlib import Path
import json
import os
from statistics import mean, median

from csr_spec_v3 import cases, planning

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("CSR_SPEC_DATA_DIR", ROOT / "archived_data")).expanduser()
V3 = DATA / "csr_spec_v3"
L2 = ("drop_winning_leaf", "drop_export_dep", "drop_revoked", "drop_spent",
      "drop_ledger_guard", "wrong_key_alias", "stale_modrev")
L4 = ("compare_clause_reordering", "equivalent_json_encoding", "alternative_sufficient_witness",
      "redundant_conservative_compare")


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def pack(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def emit(stream, kind, **values):
    stream.write(pack({"record": kind, **values}).decode() + "\n")


def sha(path, opener=open):
    with opener(path, "rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def open_evidence(path):
    return gzip_open if path.suffix == ".gz" else open


def frozen_paths(seal_path, raw_path):
    seal = json.loads(seal_path.read_bytes())
    require(seal["core_engine_diff_loc"] == 0, "The original core seal did not pass")
    require(sha(raw_path, open_evidence(raw_path)) == seal["deliverables_sha256"]["csr_spec_v3_raw.jsonl"],
            "Original v3 trace hash mismatch")
    history = seal["historical_sha256"]
    pins = [(label, ROOT / label, checksum) for label, checksum in history["repository"].items()]
    pins += [("archived_data/" + label, DATA / label, checksum) for label, checksum in history["archived_data"].items()]
    pins += [(label, ROOT / label, checksum) for label, checksum in seal["sources_sha256"].items()]
    pins += [("v3_evidence/csr_spec_v3_report.md", seal_path.with_name("csr_spec_v3_report.md"),
              seal["deliverables_sha256"]["csr_spec_v3_report.md"]),
             ("v3_evidence/v3_freeze.json", seal_path, sha(seal_path)),
             ("v3_evidence/" + raw_path.name, raw_path, sha(raw_path))]
    core_seal = json.loads((DATA / "csr_spec_v2_week1/csr_spec_v2_freeze.json").read_bytes())
    require(len(core_seal["core_sha256"]) == 8, "Expected eight frozen core files")
    for name, checksum in core_seal["core_sha256"].items():
        require(history["repository"].get("csr_spec_v2/" + name) == checksum, "Core seals disagree")
    return pins


def check_pins(pins):
    checked = {}
    for label, path, expected in pins:
        actual = sha(path)
        require(actual == expected, f"Frozen bytes changed: {label}")
        checked[label] = actual
    return checked


def select_archive(path, marker):
    tagged = b'"record":"' + marker.encode() + b'"'
    with open_evidence(path)(path, "rb") as stream:
        for line in stream:
            if tagged in line:
                candidate = json.loads(line)
                if candidate["record"] == marker:
                    yield candidate


def case_from(record):
    key = record.get("public_fixture_key")
    request = record["request"]
    model = {"snapshot": record["initial"], "request": request, "layout": request.get("layout")}
    return cases.Case(record["platform"], record["case"], record["origin"], model, record["contract"],
                      record["exports"], record["cohort"], {}, key.encode() if key else None)


@dataclass
class Archive:
    path: Path
    cases: dict
    episodes: dict
    retries: list
    crosschecks: list


def load_archive(path):
    markers = {key: b'"record":"' + key.encode() + b'"'
               for key in ("e1_case", "e1_trial", "e1d_live", "e2_episode")}
    models, episodes, retries, live = {}, {}, [], []
    with open_evidence(path)(path, "rb") as stream:
        for line in stream:
            if not any(marker in line for marker in markers.values()):
                continue
            row = json.loads(line)
            kind = row["record"]
            if kind == "e1_case":
                models[row["case"]] = case_from(row)
            elif kind == "e1d_live":
                live.append(row)
            elif (kind == "e2_episode" and row["arm"] == "D" and
                  ((row["layer"] == "L2" and row["path"] == "compiler_backend_fault") or row["layer"] == "L4")):
                # Phase C receives the initial observation and plan only.
                episodes[row["root"]] = {key: row[key] for key in ("S", "wire", "layer", "root")}
            elif (kind == "e1_trial" and row["race"] == "R3_export_only" and row["commitment"] == planning.O2
                  and row["arm"] == planning.CSR and row["strategy"] == planning.BOUNDED):
                retries.append({key: row[key] for key in ("case", "cohort", "platform", "origin", "intervention", "mutations")})
    require(set(episodes) == set(L2 + L4) and len(live) == 24 and len(retries) == 73, "Incomplete v3 evidence")
    return Archive(path, models, episodes, retries, live)


def percentile(data, p):
    return sorted(data)[max(0, ceil(len(data) * p) - 1)]


def stat(data):
    return {"mean": mean(data), "median": median(data), "p50": percentile(data, .5), "p95": percentile(data, .95)}


def accumulated(cells):
    total = Counter()
    for cell in cells:
        total.update(cell)
    return dict(total)
