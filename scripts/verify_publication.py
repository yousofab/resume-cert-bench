"""Generate manuscript evidence tables; verify publication inventory, without PDF dependencies."""
import argparse
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
PUB = ROOT / "docs/publication"
MANUSCRIPT = PUB / "MANUSCRIPT.md"
MANIFEST = PUB / "SHA256SUMS"
FILES = (
    "docs/publication/MANUSCRIPT.md",
    "docs/publication/ResumeCert_Manuscript_v1.pdf",
    "docs/publication/REVIEW_GUIDE.md",
    "docs/publication/CLAIM_LEDGER.md",
    "docs/publication/LITERATURE_LEDGER.md",
    "docs/publication/SUMMARY_FA.md",
    "docs/publication/PUBLICATION_CHECKLIST.md",
    "scripts/verify_publication.py",
    "scripts/render_publication.py",
)
POLICIES = ("fixed", "adaptive", "optimal_tree", "random")


def load(name):
    return json.loads((ROOT / "results" / (name + ".json")).read_text())


def table(headers, rows, caption):
    return "\n".join([
        "**" + caption + "**", "",
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(["---"] * len(headers)) + " |",
        *("| " + " | ".join(map(str, row)) + " |" for row in rows),
    ])


def cov_cost(cell):
    return f"{cell['certified_allow'] + cell['certified_block']} / {cell['spent_units']}"


def tables():
    c = load("confirmatory_v1")
    a = load("research_closeout_v1")
    p = c["primary"]
    rows = []
    for label, x in [
        ("Quorum", p["families"]["quorum_release"]),
        ("Capacity", p["families"]["capacity_reservation"]),
        ("Pooled", p["pooled"]),
    ]:
        d = x["discordance"]
        assert sum(d.values()) == x["cases"]
        rows.append((label, x["cases"], d["both"], d["a_only"], d["f_only"], d["neither"],
                     x["read_units"]["adaptive"], x["read_units"]["fixed"]))
    primary = table(["Family", "N", "Both", "A only", "F only", "Neither", "A cost", "F cost"],
                    rows, "Table 1. Primary matched comparison at budget two.")
    rows = [(b, *(cov_cost(c["budget_grid"][str(b)][policy]) for policy in POLICIES)) for b in range(5)]
    grid = table(["Budget", "Fixed", "Greedy", "Exact tree", "Random"], rows,
                 "Table 2. Certified snapshots / total units, each row N=96.")
    rows = []
    for label, regime in [("Singleton", "primary_regime_grid"), ("Grouped", "grouped"), ("Repriced", "unequal")]:
        d = a["budget_two"][regime]["policies"]
        rows.append((label, *(f"{d[k]['certified']} / {d[k]['spent']}" for k in POLICIES[:3]),
                     f"{d['adaptive']['affordable']}/96"))
    sensitivity = table(["Catalog", "Fixed", "Greedy", "Exact tree", "Affordable"], rows,
                        "Table 3. Budget-two certificates / units; last column is hindsight ceiling.")
    t = load("archive_transfer_v1")["by_budget"]["4"]
    r = load("archive_repair_v1")["groups"]["single_commit"]
    f = load("provider_failover_v1")["summary"]
    floor = load("recovery_floor_v1")["counts"]
    rebuild = load("checkpoint_replica_rebuild_v1")["cases"][-1]
    eng = [
        ("Commit guard", "All evidence vs sufficient vs full predicate",
         " / ".join(str(t[k]["overall"]["safe_commits"]) for k in ("all_evidence", "sufficient_evidence", "full_predicate")) + " of 76 valid"),
        ("Repair, cap 3", "Restart exact vs reuse exact",
         f"{r['3']['restart_exact']['valid_receipts']} vs {r['3']['reuse_exact']['valid_receipts']} of 76 valid"),
        ("Failover", "Timeout vs permanent retirement",
         f"{f['timeout_switch']['duplicate']} vs {f['permanent_retirement_switch']['duplicate']} duplicates of 16"),
        ("Recovery floor", "Without vs with pin",
         f"{floor['stage_24']['exact']} vs {floor['stage_25']['exact']} exact of 27"),
        ("Replica rebuild", "Full vs selective logical bytes",
         f"{rebuild['complete_copy']['payload_bytes']:,} vs {rebuild['verified_rebuild']['payload_bytes']:,}"),
    ]
    engineering = table(["Study", "Comparator", "Observed outcome"], eng,
                        "Table 4. Selected exploratory systems results (different units, no pooling).")
    # Explicit checks for narrative's headline assertions, in addition to generated tables.
    d = p["pooled"]
    assert p["interpretation"] == "no_pooled_gain"
    assert d["discordance"] == {"a_only": 0, "both": 11, "f_only": 0, "neither": 85}
    assert d["delta_numerator"] == 0 and d["delta_denominator"] == 96
    assert all(v == {"allow": 1, "block": 10} for v in d["certified"].values())
    assert all(v == 184 for v in d["read_units"].values())
    assert all(v == 0 for v in d["pairs_fully_certified"].values())
    for method in ("fixed", "adaptive"):
        x = c["budget_grid"]["2"][method]
        assert (x["actually_allowed"], x["actually_blocked"], x["verified_deferral_of_allowed"],
                x["raw_false_allow"], x["raw_false_block"], x["rejected_claims"]) == (48, 48, 47, 0, 0, 0)
        x = a["budget_two"]["primary_regime_grid"]["policies"][method]
        assert (x["over_budget_deferred"], x["affordable_deferred"], x["affordable"]) == (71, 14, 25)
        x = a["budget_two"]["grouped"]["policies"][method]
        assert (x["certified"], x["spent"]) == (30, 184)
    pilot = load("matched_pilot_v1")["primary"]["2"]
    assert [(pilot[k]["certified_allow"]+pilot[k]["certified_block"], pilot[k]["total_read_cost"])
            for k in ("fixed","adaptive")] == [(19,92),(22,92)]
    assert sum(a["trace_counts"].values()) == 31488
    assert len(a["artifact_sha256"]) == 37 and a["confirmatory_freeze"]["pinned_artifacts"] == 17
    assert c["full_read"]["pooled"]["spent_units"] == 528
    assert (c["budget_grid"]["2"]["checkpoint"]["raw_false_allow"],
            c["budget_grid"]["2"]["checkpoint"]["raw_false_block"],
            c["budget_grid"]["2"]["checkpoint"]["rejected_claims"]) == (24,24,96)
    assert (r["3"]["reuse_exact"]["fresh_values"], r["3"]["reuse_exact"]["epoch_checks"],
            r["4"]["restart_exact"]["fresh_values"]) == (144,384,340)
    assert all(t[k]["overall"]["invalid_commits"] == 0 for k in ("all_evidence","sufficient_evidence","full_predicate"))
    assert (f["timeout_switch"]["unresolved"], f["permanent_retirement_switch"]["unresolved"]) == (0,5)
    assert (floor["stage_24"]["stale"],floor["stage_25"]["stale"],
            floor["stage_24"]["refused"],floor["stage_25"]["refused"]) == (4,0,7,7)
    assert round((1 - rebuild["verified_rebuild"]["payload_bytes"] /
                  rebuild["complete_copy"]["payload_bytes"]) * 100, 2) == 98.03
    return {"primary": primary, "grid": grid, "sensitivity": sensitivity, "engineering": engineering}


def refreshed_text():
    source = MANUSCRIPT.read_text(encoding="utf-8")
    for key, block in tables().items():
        pattern = rf"(<!-- BEGIN:{key} -->)\n.*?(<!-- END:{key} -->)"
        replacement = lambda m: f"{m[1]}\n\n{block}\n\n{m[2]}"
        source, n = re.subn(pattern, replacement, source, flags=re.S)
        if n != 1:
            raise ValueError(f"Expected one manuscript table marker: {key}")
    return source


def inventory():
    return "".join(f"{hashlib.sha256((ROOT / name).read_bytes()).hexdigest()}  {name}\n"
                   for name in sorted(FILES))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--write-tables", action="store_true")
    modes.add_argument("--record-manifest", action="store_true")
    modes.add_argument("--check", action="store_true")
    args = parser.parse_args()
    generated = refreshed_text()
    if args.write_tables:
        MANUSCRIPT.write_text(generated, encoding="utf-8")
        return
    if generated != MANUSCRIPT.read_text(encoding="utf-8"):
        raise ValueError("Manuscript tables differ from archived results")
    if args.record_manifest:
        MANIFEST.write_text(inventory(), encoding="utf-8")
    elif MANIFEST.read_text(encoding="utf-8") != inventory():
        raise ValueError("Publication inventory mismatch")
    if not (PUB / "ResumeCert_Manuscript_v1.pdf").read_bytes().startswith(b"%PDF-"):
        raise ValueError("Missing or invalid PDF signature")
    print("Publication audit: four generated tables, headline evidence checks and nine file digests match.")


if __name__ == "__main__":
    main()
