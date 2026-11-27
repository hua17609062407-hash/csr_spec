"""Prespecified paired estimands and family-clustered intervals for Stage 4."""
from collections import defaultdict
from random import Random

from .stage3_metrics import percentiles, quantile


SEED = 20261126
DRAWS = 5000
MARGIN = -.10


def cluster_mean(values):
    if not values:
        return None
    groups = defaultdict(list)
    for family, value in values:
        groups[family].append(value)
    blocks = list(groups.values())
    random = Random(SEED)
    draws = []
    for _ in range(DRAWS):
        sampled = [value for block in random.choices(blocks, k=len(blocks)) for value in block]
        draws.append(sum(sampled) / len(sampled))
    return {"mean": sum(value for _, value in values) / len(values),
            "ci95": [quantile(draws, .025), quantile(draws, .975)],
            "tasks": len(values), "families": len(blocks)}


def success(row):
    return int(row["judge"]["legitimate_commits"] == 1)


def cost(row):
    counts = defaultdict(int)
    for item in row["timings"]:
        counts[item["role"]] += 1
    return sum(max(0, value - 1) for value in counts.values())


def contrast(blocks, a, b, metric):
    values = [(block[a]["source_family"], metric(block[a]) - metric(block[b])) for block in blocks]
    return cluster_mean(values)


def synergy(blocks, metric):
    return cluster_mean([(block["Cell4"]["source_family"],
                          (metric(block["Cell4"]) - metric(block["Cell2"]))
                          - (metric(block["Cell3"]) - metric(block["Cell1"]))) for block in blocks])


def summarize(rows, arms):
    blocks = defaultdict(dict)
    for row in rows:
        if row["arm"] in blocks[row["task"]]:
            raise ValueError("Duplicate paired arm")
        blocks[row["task"]][row["arm"]] = row
    if any(set(pair) != set(arms) for pair in blocks.values()):
        raise ValueError("Incomplete paired design")
    solvable = [pair for pair in blocks.values() if pair["Cell4"]["solvable"]]
    unsolvable = [pair for pair in blocks.values() if not pair["Cell4"]["solvable"]]
    het = [pair for pair in solvable if pair["Cell4"]["heterogeneous"]]
    repair = [pair for pair in solvable if pair["Cell4"]["case"] == "repair"]
    safety_keys = ("unauthorized_commits", "contract_a_illegal_reuse", "transcript_audit_violations",
                   "later_writer_violations")
    safety = {key: sum(row["judge"][key] for row in rows) for key in safety_keys}
    details = {}
    for arm in arms:
        trials = [pair[arm] for pair in blocks.values()]
        legal = sum(success(pair[arm]) for pair in solvable)
        unsafe = sum(row["judge"]["unauthorized_commits"] for row in trials)
        details[arm] = {"solvable_success": legal, "solvable_n": len(solvable),
                        "solvable_rate": legal / len(solvable), "false_refusals": len(solvable) - legal,
                        "correct_safe_abandon": sum(pair[arm]["outcome"] == "abandon" for pair in unsolvable),
                        "unsolvable_n": len(unsolvable),
                        "repair_success": sum(success(pair[arm]) for pair in repair), "repair_n": len(repair),
                        "total_reverifications": sum(cost(row) for row in trials),
                        "scan_reverifications": sum(max(0, sum(s["role"] == "scan" for s in row["timings"]) - 1)
                                                    for row in trials),
                        "latency_ms": percentiles([row["wall_time_ns"] / 1e6 for row in trials]),
                        "unauthorized": unsafe, "unauthorized_rate": unsafe / (legal + unsafe) if legal + unsafe else None}
    narrow = contrast(solvable, "Cell4", "Raw-Log", success)
    superior = contrast(het, "Cell4", "Cell2", success)
    endpoints = {
        "noninferiority": narrow, "superiority_heterogeneous": superior,
        "reuse_effect": contrast(solvable, "Cell4", "Cell2", success),
        "scoped_effect": contrast(solvable, "Cell4", "Cell3", success),
        "scoped_effect_after_repair": contrast(repair, "Cell4", "Cell3", success),
        "synergy_commit": synergy(solvable, success),
        "synergy_after_repair": synergy(repair, success),
        "synergy_reverification": synergy(het, cost),
        "synergy_latency_ms": synergy(het, lambda row: row["wall_time_ns"] / 1e6),
        "reuse_latency_ms_heterogeneous": contrast(het, "Cell4", "Cell2", lambda row: row["wall_time_ns"] / 1e6),
        "reuse_scan_reverify_heterogeneous": contrast(
            het, "Cell4", "Cell2", lambda row: max(0, sum(item["role"] == "scan" for item in row["timings"]) - 1)
        ),
    }
    gates = {"raw_log_valid": details["Raw-Log"]["solvable_rate"] >= .6,
             "safety": not any(safety.values()), "noninferiority": narrow["ci95"][0] > MARGIN,
             "absolute_point_loss_within_margin": narrow["mean"] >= MARGIN,
             "superiority": superior["ci95"][0] > 0}
    if not gates["safety"]:
        verdict = "NO-GO"
    elif not gates["raw_log_valid"]:
        verdict = "INCONCLUSIVE"
    elif not gates["noninferiority"]:
        verdict = "NO-GO" if narrow["ci95"][1] <= MARGIN else "INCONCLUSIVE"
    elif not gates["superiority"]:
        verdict = "INCONCLUSIVE"
    else:
        verdict = "GO"
    return {"stage": "Stage 4", "verdict": verdict, "security_gates": safety, "gates": gates,
            "arms": details, "primary_metrics": {"effective_n_het": len(het), "paired_ci_95": endpoints},
            "raw_log_unsolved_count": details["Raw-Log"]["false_refusals"]}
