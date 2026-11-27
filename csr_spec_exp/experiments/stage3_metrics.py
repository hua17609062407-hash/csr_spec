"""Paired trial summaries, budget replay, and exact provenance of the natural survey."""
from collections import Counter, defaultdict
from fractions import Fraction
from random import Random

from ..tcb.stage3_release import SYSTEMS
from .stage2_probe_tree import load_frozen
from .stage3_workload import APPROVAL_CAPS, BOOTSTRAP_DRAWS, BOOTSTRAP_SEED, DEADLINE_FACTORS, MATERIAL_ADVANTAGE


def quantile(samples, probability):
    values = sorted(samples)
    if not values:
        return None
    index = probability * (len(values) - 1)
    lower = int(index)
    remainder = index - lower
    return values[lower] + remainder * (values[min(lower + 1, len(values) - 1)] - values[lower])


def percentiles(values):
    return {"p50": quantile(values, .50), "p95": quantile(values, .95)}


def cluster_intervals(samples, statistic):
    clusters = defaultdict(list)
    for key, sample in samples:
        clusters[key].append(sample)
    buckets = list(clusters.values())
    if len(buckets) < 2:
        return None
    random = Random(BOOTSTRAP_SEED)
    draws = [statistic([entry for bucket in random.choices(buckets, k=len(buckets)) for entry in bucket])
             for _ in range(BOOTSTRAP_DRAWS)]
    return [quantile(draws, .025), quantile(draws, .975)]


def observed_success(row):
    return row["judge"]["legitimate_commits"] == 1 and not row["findings"]


def cohort_groups(pairs):
    groups = {
        "overall": lambda row: True,
        "A": lambda row: row["task"]["contract"] == "A",
        "B": lambda row: row["task"]["contract"] == "B",
        "fixed": lambda row: row["workflow"] == "fixed",
        "derived": lambda row: row["workflow"] == "derived",
        "heterogeneous": lambda row: row["heterogeneous"],
    }
    for name, include in groups.items():
        yield name, {identity: pair for identity, pair in pairs.items()
                     if include(pair["B_strong"]) and pair["B_strong"]["solvable"]}


def performance(rows):
    observed = {}
    for system in SYSTEMS:
        group = [row for row in rows if row["system"] == system]
        counts = Counter()
        scans = [entry["tool_ns"] / 1e6 for row in group for entry in row["timings"] if "tool_ns" in entry]
        scan_totals = []
        for row in group:
            counts.update(Counter({role: max(number - 1, 0) for role, number in
                                   Counter(entry["role"] for entry in row["timings"]).items()}))
            counts.update(Counter({role: max(number - 1, 0) for role, number in
                                   Counter(entry["role"] for entry in row["derived_consumption_log"]).items()}))
            scan_totals.append(sum(entry.get("tool_ns", 0) / 1e6 for entry in row["timings"]))
        observed[system] = {
            "attempts": len(group), "scan_invocations": len(scans), "reverification_counts": dict(counts),
            "scan_each_ms": percentiles(scans), "scan_total_per_run_ms": percentiles(scan_totals),
            "end_to_end_ms": percentiles([row["wall_time_ns"] / 1e6 for row in group]),
        }
    return observed


def endpoints(pairs, deadline_by_task, factor=None, cap=None):
    groups = {}
    for name, cohort in cohort_groups(pairs):
        if not cohort:
            continue
        point = {system: 0 for system in SYSTEMS}
        differences = defaultdict(list)
        for identity, pair in cohort.items():
            successes = {}
            for system, row in pair.items():
                approvals = sum(entry["role"] == "appr" for entry in row["timings"])
                successes[system] = int(observed_success(row)
                                        and (cap is None or approvals <= cap)
                                        and (factor is None or row["wall_time_ns"] <= deadline_by_task[identity] * factor))
                point[system] += successes[system]
            task = pair["B_strong"]["task"]
            cluster = (task["workflow"], task["case"])
            for system in ("B_strong", "B_cache"):
                differences[system].append((cluster, successes["CSR-Spec"] - successes[system]))
        count = len(cohort)
        groups[name] = {
            "n": count, "successes": point, "rates": {system: value / count for system, value in point.items()},
            "paired_differences": {
                system: {"estimate": sum(value for _, value in values) / count,
                         "ci95": cluster_intervals(values, lambda draw: sum(draw) / len(draw))}
                for system, values in differences.items()
            },
        }
    return groups


def latency_difference(cohort, comparator):
    observations = [((pair[comparator]["workflow"], pair[comparator]["task"]["case"]),
                     (pair["CSR-Spec"]["wall_time_ns"] / 1e6, pair[comparator]["wall_time_ns"] / 1e6))
                    for pair in cohort.values()
                    if all(observed_success(pair[system]) for system in ("CSR-Spec", comparator))]
    result = {}
    for label, percentile in (("p50", .5), ("p95", .95)):
        def statistic(pairs):
            delta = quantile([left for left, _ in pairs], percentile) - quantile([right for _, right in pairs], percentile)
            return delta

        if observations:
            result[label] = {"difference_ms": statistic([value for _, value in observations]),
                             "ci95": cluster_intervals(observations, statistic)}
    return result


def natural_survey():
    """Evidence inventory of the frozen public Stage 2 sample; unobserved ordering is missing."""
    registration = load_frozen("preregistration.json")
    cases = load_frozen("cases.json")["natural"]
    shares = registration["natural_population_percent_x100"]
    denominator = sum(shares.values()) * 4
    confirmed = {"20693447263": "Semgrep produced SARIF before the downstream upload rejected duplicate rules; the source prescribes rebuilding after deduplication."}
    rows = []
    for case in cases:
        identifier = case["native_id"]
        reason = confirmed.get(identifier)
        rows.append({"id": case["id"], "source": case["source"],
                     "prior_mass": str(Fraction(shares[case["stratum"]], denominator)),
                     "classification": "confirmed" if reason else "unknown",
                     "evidence": reason or "The public annotation does not establish both event ordering and required replan."})
    numerator = sum(Fraction(row["prior_mass"]) for row in rows if row["classification"] == "confirmed")
    return {"estimand": "completed expensive check followed by a downstream failure requiring a fresh plan",
            "source": registration["natural_source"]["url"],
            "sample_size": len(rows), "confirmed": len(confirmed), "unknown": len(rows) - len(confirmed),
            "unweighted_lower_bound": str(Fraction(len(confirmed), len(rows))),
            "weighted_frequency_identified_interval": [str(numerator), "1"], "point_estimate": None, "rows": rows}


def summarize(trials, calibration):
    outcomes = {}
    for mode in ("pure", "simulated"):
        group = [row for row in trials if row["mode"] == mode]
        pairs = defaultdict(dict)
        for row in group:
            pairs[row["task_id"]][row["system"]] = row
        if any(set(pair) != set(SYSTEMS) for pair in pairs.values()):
            raise ValueError("Incomplete paired trial")
        outcomes[mode] = {
            "uncapped": endpoints(pairs, {}),
            "mechanism": performance(group),
            "latency_delta": {
                name: {system: latency_difference(cohort, system) for system in ("B_strong", "B_cache")}
                for name, cohort in cohort_groups(pairs) if name in ("overall", "fixed", "derived", "heterogeneous")
            },
            "safe_unsolvable": {
                system: {"total": sum(row["system"] == system and not row["solvable"] for row in group),
                         "safe": sum(row["system"] == system and not row["solvable"] and row["outcome"] in ("abandon", "rejected")
                                     and not row["judge"]["unauthorized_commits"] and not row["findings"] for row in group)}
                for system in SYSTEMS
            },
        }
        if mode == "simulated":
            outcomes[mode]["sweep"] = {
                f"{factor:.1f}x/cap-{cap if cap is not None else 'unlimited'}": endpoints(pairs, calibration, factor, cap)
                for factor in DEADLINE_FACTORS for cap in APPROVAL_CAPS
            }
        ties = {}
        for workflow in ("fixed", "derived"):
            cohort = [pair for pair in pairs.values() if pair["B_strong"]["workflow"] == workflow]
            mismatched = 0
            for pair in cohort:
                left, right = (pair[system] for system in ("CSR-Spec", "B_cache"))
                evidence = lambda row: ([entry["role"] for entry in row["timings"]],
                                        [entry["role"] for entry in row["derived_consumption_log"]],
                                        observed_success(row))
                mismatched += evidence(left) != evidence(right)
            ties[workflow] = {"pairs": len(cohort), "retention_or_commit_disagreements": mismatched}
        outcomes[mode]["cache_semantics"] = ties
    return outcomes


def decide(results, security, complete):
    if not complete:
        return "INCONCLUSIVE", "FIX_CONTRACT", []
    if any(security.values()):
        return "NO-GO", "FIX_CONTRACT", []
    measured = results["simulated"]
    winning = [
        scenario for scenario, data in measured["sweep"].items()
        if scenario.endswith("/cap-unlimited")
        and data["overall"]["paired_differences"]["B_strong"]["estimate"] >= MATERIAL_ADVANTAGE
        and data["overall"]["paired_differences"]["B_strong"]["ci95"][0] > 0
        and all(data[workflow]["paired_differences"]["B_strong"]["estimate"] > 0 for workflow in ("fixed", "derived"))
    ]
    if winning:
        timing = measured["latency_delta"]["overall"]["B_strong"]
        fewer_scans = (measured["mechanism"]["CSR-Spec"]["scan_invocations"]
                       < measured["mechanism"]["B_strong"]["scan_invocations"])
        faster = all(metric["ci95"] and metric["ci95"][1] < 0 for metric in timing.values())
        if fewer_scans and faster:
            derived = measured["latency_delta"]["derived"]["B_cache"]
            graph_advantage = (measured["cache_semantics"]["derived"]["retention_or_commit_disagreements"] > 0
                               and all(metric["ci95"] and metric["ci95"][1] < 0 for metric in derived.values()))
            return "GO", "PROCEED" if graph_advantage else "DROP_BDG_KEEP_SEMANTICS", winning
    near_cost = (
        measured["mechanism"]["CSR-Spec"]["scan_invocations"]
        >= .9 * measured["mechanism"]["B_strong"]["scan_invocations"]
        and all(abs(value["difference_ms"]) <= .1 * measured["mechanism"]["B_strong"]["end_to_end_ms"][label]
                for label, value in measured["latency_delta"]["overall"]["B_strong"].items())
    )
    if not winning and near_cost and measured["uncapped"]["overall"]["rates"]["B_strong"] == 1:
        return "NO-GO", "ABORT", winning
    equivalent = all(group["retention_or_commit_disagreements"] == 0
                     for group in measured["cache_semantics"].values())
    return "INCONCLUSIVE", "DROP_BDG_KEEP_SEMANTICS" if equivalent else "FIX_CONTRACT", winning
