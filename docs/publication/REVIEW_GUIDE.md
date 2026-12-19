# ResumeCert v1.0 · reviewer artifact guide

**Status:** completed project-side manuscript and reproducibility package, pending author sign-off and independent review. This package is not itself a peer-reviewed publication. The repository's current access policy applies; it contains no newly assigned code/data license.

## Scope and artifact inventory

- [Manuscript source](MANUSCRIPT.md) and [PDF](ResumeCert_Manuscript_v1.pdf) are the versioned paper.
- [Claims](CLAIM_LEDGER.md) and [literature](LITERATURE_LEDGER.md) map statements to data and source status.
- [Persian summary](SUMMARY_FA.md) and [publication checklist](PUBLICATION_CHECKLIST.md) explain the intended handoff.
- [SHA256SUMS](SHA256SUMS) binds the nine publication files; [verification script](../../scripts/verify_publication.py) recomputes four tables and selected headline claims, then checks inventory bytes.
- [Frozen protocol](../../study/confirmatory-v1/plan.json) and [manifest](../../study/confirmatory-v1/manifest.json), [complete confirmatory results](../../results/confirmatory_v1.json) and [trace stream](../../results/confirmatory_v1_runs.jsonl.gz).
- [Stage-32 closeout](../research/RESEARCH_CLOSEOUT_V1.md), [audit JSON](../../results/research_closeout_v1.json), and [status index](../research/STATUS.md) cover supporting studies and original commands.

For paper result provenance use the immutable stage-32 baseline commit `893c223535f131cef55e5159c5bf6aa7432ec55b`. For the paper itself use the commit containing this directory; record its full SHA when checking out. This prevents a self-referential manifest. No access tokens, network APIs, GPU, actual provider services or production records are required for experimental reproduction.

## Environment and quick check

Use CPython 3.12 from the repository root on Linux. For the later recovery experiments use a Linux filesystem supporting no-replace rename, local SQLite, process spawning and temporary directories. The experiments use Python's standard library. Run in a disposable worktree with free disk space. Read the scripts before executing; they use temporary files and subprocesses for controlled local faults.

```bash
git rev-parse HEAD
python --version
python scripts/verify_repository.py
python scripts/verify_freeze.py
python scripts/run_research_closeout.py --check
python scripts/verify_publication.py --check
```

Expected freeze audit: 17 pinned artifacts; 96 held-out cases, 48 pairs and 8 controls. Expected closeout: nine matched policy conditions, three trace streams, 37 archived result/plan digests. Publication audit: four generated tables, headline evidence checks and nine file digests match. The quick check verifies recorded bytes/recounts, not fresh execution of every study.

## Reproduce primary paper evidence

```bash
python -m unittest discover -s tests -v
python -m resumecert demo --check results/simulator_smoke_v1.json
python -m resumecert pilot --check results/matched_pilot_v1.json
python -m resumecert pilot --format fixtures --check results/matched_pilot_fixtures_v1.json
python -m resumecert pilot --format svg --check results/matched_pilot_coverage_v1.svg
python scripts/run_confirmatory.py --check results
```

Expected: witness 4/8 vs 8/8, pilot 19/48 vs 22/48, confirmatory both 11/96 at 184 units, 3,648 reproduced confirmatory trace records. The test suite also exercises negative cases; the full run regenerates and checks the raw trace bytes after decompression. No case is dropped. Use `--record <new-directory>` to retain a fresh confirmatory run without changing archived data.

## Reproduce exploratory paper evidence

```bash
python scripts/run_archive_transfer.py --check results
python scripts/run_archive_repair.py --check results
python scripts/run_provider_failover.py --check results/provider_failover_v1.json
python scripts/run_recovery_floor.py --check results/recovery_floor_v1.json
python scripts/run_checkpoint_replica_rebuild.py --check results/checkpoint_replica_rebuild_v1.json
```

A complete check of all supporting studies follows [the Reproducibility workflow](../../.github/workflows/reproducibility.yml) in order, including tests and the publication check. There are repeated experiments with SQLite and subprocesses; allow several minutes on a local Linux host. The five individual commands above do not substitute for the full check. Artifacts record expected values and actual mechanical checks; an external rerun on independent infrastructure remains open.

## Manuscript PDF

The editable Markdown is the canonical manuscript; the PDF is a fixed rendering for review. The optional generator uses ReportLab 4.x and DejaVu Serif/Sans fonts under their standard Linux paths; figures are vector geometry generated from the same JSON as Tables 1–4. PDF byte equality across ReportLab/font versions is not promised. The manifest checks the delivered PDF, whereas the study check compares underlying outcomes. To regenerate in a disposable copy:

```bash
python scripts/verify_publication.py --write-tables
python scripts/render_publication.py --output /tmp/ResumeCert_Manuscript_v1.pdf
```

Do not overwrite the recorded PDF or manifest during reviewer verification. For edits to the canonical paper, review diff, rerender, inspect all pages, and intentionally run `python scripts/verify_publication.py --record-manifest` before committing a new manuscript revision. The script's generated tables and numerical assertions test consistency, not scientific soundness or all narrative claims.

## Independent review questions

1. Does the precondition and query model capture the intended permission problem? Is truth provenance separated from sufficiency?
2. Can the two budgets, matched IDs, paired construction and frozen estimand be independently reconstructed? Are observations counted as charged units rather than wall time?
3. Is the negative primary result retained under every planned check? Are the two policies certified on the same IDs, not merely equal totals?
4. Is the hindsight floor calculated without calling it a runnable policy? Are grouped observations fairly disclosed?
5. Do the exploratory effect/recovery comparisons preserve their separate denominators and negative controls?
6. Do limitations, references, AI contribution and licensing correctly reflect actual obligations? What external validation would be needed for stronger claims?

On mismatch, preserve actual output, SHA, Python/SQLite versions, host/filesystem details and command, then report a discrepancy. Do not repair prior results in-place.
