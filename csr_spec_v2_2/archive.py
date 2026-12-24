"""Pins and read-only verification for the v2.2 experiments."""

from csr_spec_v2.week1_common import ROOT, read, require, sha
from csr_spec_v2_1 import archive as v21

from csr_spec_exp.archive_paths import DATA_DIR, SPEC_DIR, recorded_path

STORE = DATA_DIR / "csr_spec_v2_2_verify"
SPEC = SPEC_DIR / "csr_spec_v2_2_verify_spec.md"
RAW = ROOT / "reports/csr_spec_v2_2_verify_raw.jsonl"
REPORT = ROOT / "reports/csr_spec_v2_2_verify_report.md"
FINAL = STORE / "v2_2_freeze.json"
V21_SHA = "e4a79bd4f9e1a238dd8cbef187dfd3a23aa28c10610c95a50407b590fefe3556"


def baseline():
    require(sha(v21.FINAL) == V21_SHA, "Frozen v2.1 manifest changed")
    p = read(v21.FINAL)
    current = v21.baseline()
    current["report_and_raw_sha256"] = {k: v for k, v in current["report_and_raw_sha256"].items()
                                       if not k.startswith("reports/csr_spec_v2_2_verify")}
    require(p["history"] == current and p["core_engine_diff_loc"] == 0, "A historical baseline changed")
    require(sha(v21.RAW) == p["raw_sha256"] and sha(v21.REPORT) == p["report_sha256"]
            and sha(v21.SPEC) == p["specification_sha256"], "Frozen v2.1 evidence changed")
    require(all(sha(recorded_path(k)) == v for k, v in p["sources_sha256"].items()), "Frozen v2.1 sources changed")
    from csr_spec_v2_1 import latency, polish
    require(sha(polish.PLAN) == p["plan_sha256"] and sha(latency.CAPTURE) == p["p3_capture_sha256"]
            and sha(latency.RAW) == read(latency.CAPTURE)["raw_sha256"]
            and sha(latency.LOCK) == read(latency.CAPTURE)["plan_sha256"], "Frozen P3 capture changed")
    return {"v2": current, "v2_1_sha256": V21_SHA, "v2_1_raw_sha256": p["raw_sha256"],
            "v2_1_report_sha256": p["report_sha256"], "core_engine_diff_loc": 0}
