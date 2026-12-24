"""Read-only verification of the v2 engine and prior evidence."""

from pathlib import Path

from csr_spec_exp.archive_paths import DATA_DIR, SPEC_DIR, recorded_path
from csr_spec_v2.week1_common import ROOT, STORE as W1, read, require, sha
from csr_spec_v2.week2_kargo.native_capture import FREEZE_SHA
from csr_spec_v2.week5_witness import run as week5

STORE = DATA_DIR / "csr_spec_v2_1_polish"
SPEC = SPEC_DIR / "csr_spec_v2_1_polish_spec.md"
REPORT = ROOT / "reports/csr_spec_v2_1_polish_report.md"
RAW = ROOT / "reports/csr_spec_v2_1_polish_raw.jsonl"
FINAL = STORE / "v2_1_freeze.json"
PRIOR_WEEK5 = "79ede55f3872e5c12402f1ae85c8f103e7fb3b0f018ea9b803cfb2d35401cd88"


def checksums(paths):
    return {str(p.relative_to(ROOT)): sha(p) for p in sorted(set(paths))}


def baseline():
    week1_pin = W1 / "csr_spec_v2_freeze.json"
    w5 = read(week5.FINAL)
    require(sha(week1_pin) == FREEZE_SHA and sha(week5.FINAL) == PRIOR_WEEK5, "Unexpected v2 or Week 5 seal")
    require(all(w5[key] == sha(path) for key, path in (
        ("plan_sha256", week5.PLAN), ("raw_sha256", week5.RAW), ("report_sha256", week5.REPORT))),
        "Week 5 archive changed")
    prior = week5.verify_archives()
    require(prior["core_engine_diff_loc"] == 0, "Frozen core diff is nonzero")
    week4_sources = read(week5.week4.LOCK)["sources"]
    week5_sources = read(week5.PLAN)["source_sha256"]
    require(all(sha(recorded_path(p)) == value for p, value in (week4_sources | week5_sources).items()),
            "Frozen Week 4/5 sources changed")
    evidence = [p for p in (ROOT / "reports").iterdir()
                if p.suffix in (".md", ".jsonl") and not p.name.startswith("csr_spec_v2_1_polish")]
    return {"v2_freeze_sha256": FREEZE_SHA, "w5_freeze_sha256": PRIOR_WEEK5, "frozen_validation": prior,
            "report_and_raw_sha256": checksums(evidence), "frozen_timing_sources": week4_sources | week5_sources}


def source_pins(*modules):
    return checksums(Path(module.__file__) for module in modules)
