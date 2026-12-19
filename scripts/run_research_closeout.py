"""Recount the policy comparison and bind the archived evidence for closeout."""
import argparse
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
OUTPUT = RESULTS / "research_closeout_v1.json"
POLICIES = ("fixed", "adaptive", "optimal_tree")
REGIMES = ("primary_regime_grid", "grouped", "unequal")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def load(stem):
    return json.loads((RESULTS / f"{stem}.json").read_text())


def verified_traces(stem, total, expected_digest):
    with gzip.open(RESULTS / f"{stem}_runs.jsonl.gz", "rb") as file:
        payload = file.read()
    require(sha256(payload).hexdigest() == expected_digest, f"trace hash mismatch: {stem}")
    lines = payload.splitlines()
    require(len(lines) == total, f"trace count mismatch: {stem}")
    return lines


def policy_summary(rows):
    by_snapshot = {row["snapshot_id"]: row for row in rows}
    require(len(rows) == len(by_snapshot) == 96, "expected 96 distinct snapshots")
    counts = Counter()
    certified = set()
    for snapshot, row in by_snapshot.items():
        require(row["truth"] in ("allow", "block"), "unexpected case truth")
        require(0 <= row["spent"] <= row["budget"] == 2, "budget exceeded")
        require(row["verified"] and (row["claimed"] == "defer" or row["claimed"] == row["truth"]),
                "invalid definitive decision or rejected certificate")
        require(row["certified"] == (row["claimed"] in ("allow", "block")), "inconsistent certificate label")
        counts["cases"] += 1
        counts["spent"] += row["spent"]
        counts["affordable"] += row["hindsight_floor"] <= 2
        if row["certified"]:
            require(row["hindsight_floor"] <= 2, "certificate below hindsight floor")
            certified.add(snapshot)
            counts["certified_" + row["truth"]] += 1
        elif row["hindsight_floor"] <= 2:
            counts["affordable_deferred"] += 1
        else:
            counts["over_budget_deferred"] += 1
    counts["certified"] = len(certified)
    for name in ("certified_allow", "certified_block", "affordable_deferred", "over_budget_deferred"):
        counts.setdefault(name, 0)
    return dict(counts), certified, by_snapshot


def recount_confirmatory(summary, lines):
    traces = [json.loads(line) for line in lines]
    regimes = {}
    reference = None
    for regime in REGIMES:
        estimates = {}
        matched = {}
        for policy in POLICIES:
            rows = [r for r in traces if r["mode"] == regime and r["policy"] == policy and r["budget"] == 2]
            metrics, certified, cases = policy_summary(rows)
            truth = {snapshot: row["truth"] for snapshot, row in cases.items()}
            if reference is None:
                reference = truth
            require(truth == reference, "comparison contains different snapshots or truth")
            estimates[policy] = metrics
            matched[policy] = certified
        adaptive, fixed = matched["adaptive"], matched["fixed"]
        regimes[regime] = {"policies": estimates, "matched": {
            "both": len(adaptive & fixed), "adaptive_only": len(adaptive - fixed),
            "fixed_only": len(fixed - adaptive), "neither": len(reference) - len(adaptive | fixed),
        }}
    primary = regimes[REGIMES[0]]
    pooled = summary["primary"]["pooled"]
    for policy in ("fixed", "adaptive"):
        measured = primary["policies"][policy]
        require(measured["certified_allow"] == pooled["certified"][policy]["allow"] and
                measured["certified_block"] == pooled["certified"][policy]["block"] and
                measured["spent"] == pooled["read_units"][policy], "primary summary mismatch")
    matched = primary["matched"]
    require(matched == {"both": pooled["discordance"]["both"], "adaptive_only": pooled["discordance"]["a_only"],
                        "fixed_only": pooled["discordance"]["f_only"], "neither": pooled["discordance"]["neither"]},
            "primary discordance mismatch")
    return regimes


def result():
    confirmatory = load("confirmatory_v1")
    trace_counts = {}
    for stem in ("confirmatory_v1", "archive_transfer_v1", "archive_repair_v1"):
        summary = load(stem)
        if stem == "confirmatory_v1":
            total = summary["design"]["cells"]["total"]
            digest = summary["design"]["trace_sha256_uncompressed"]
        else:
            total = summary["trials"]
            digest = summary["trace_sha256_uncompressed"]
        lines = verified_traces(stem, total, digest)
        trace_counts[stem] = total
        if stem == "confirmatory_v1":
            regimes = recount_confirmatory(summary, lines)
    artifact_hashes = {}
    for path in sorted(RESULTS.iterdir()):
        if path.is_file() and path != OUTPUT:
            artifact_hashes[str(path.relative_to(ROOT))] = sha256(path.read_bytes()).hexdigest()
    for path in sorted((ROOT / "study" / "confirmatory-v1").iterdir()):
        if path.is_file():
            artifact_hashes[str(path.relative_to(ROOT))] = sha256(path.read_bytes()).hexdigest()
    return {"schema": "resumecert-research-closeout-v1",
            "analysis": "post-hoc recount of already recorded data",
            "confirmatory_freeze": confirmatory["freeze"],
            "trace_counts": trace_counts, "budget_two": regimes,
            "artifact_sha256": artifact_hashes}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    output = json.dumps(result(), sort_keys=True, indent=2) + "\n"
    if args.check:
        if OUTPUT.read_text() != output:
            parser.exit(1, "Closeout evidence differs\n")
        print("Recounted nine matched policy conditions, verified three trace streams and archived artifact hashes.")
    else:
        print(output, end="")


if __name__ == "__main__":
    main()
