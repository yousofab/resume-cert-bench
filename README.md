# ResumeCert

**Budgeted evidence for resuming agent workflows after external state changes.**

[فارسی](README.fa.md) · [Research proposal PDF](docs/proposal/ResumeCert_Research_Proposal_FA.pdf) · [Editable proposal](docs/proposal/ResumeCert_Research_Proposal_FA.docx) · [Academic acknowledgments](docs/ACKNOWLEDGMENTS.md) · [Contributions and AI disclosure](CONTRIBUTORS.md)

An agent can remember the correct next step after an interruption even when that step is no longer allowed. ResumeCert asks which current facts an agent should reread, within a fixed budget, to certify that step as permitted or blocked. If both outcomes remain possible, it defers.

For example, a document may have a recorded approval but a newer version than the one approved. The proposed benchmark holds the action, checkpoint, and resumption message constant across matched scenarios and changes the precondition that governs the action. An independent verifier checks the decision, supporting observations, and read cost.

**Research closeout (stage 32).** The registered comparison is complete, with no pooled adaptive gain at two reads. The [research synthesis and evidence audit](docs/research/RESEARCH_CLOSEOUT_V1.md) explains the primary finding, observation-cost sensitivity, supporting engineering studies and study boundaries.

**Research manuscript (stage 33, version 1.0).** [Paper PDF](docs/publication/ResumeCert_Manuscript_v1.pdf) · [Editable manuscript](docs/publication/MANUSCRIPT.md) · [Reviewer artifact guide](docs/publication/REVIEW_GUIDE.md) · [Publication checklist](docs/publication/PUBLICATION_CHECKLIST.md). Development is frozen for this research cycle; author sign-off and independent review remain pending. No journal submission or acceptance is claimed.

## Research status

| Item | Status |
|---|---|
| [Formal proposal](docs/proposal/ResumeCert_Research_Proposal_FA.pdf) | Available |
| [Research protocol](docs/research/RESEARCH_PROTOCOL_FA.md) and [primary source matrix](docs/research/EVIDENCE_MATRIX_FA.md) | Available; the formal proposal governs the planned design if details differ |
| [Exhaustive eight-state witness](proof/witness.py) | Reproducible |
| [Simulator and independent verifier](docs/research/SIMULATOR_V1.md) | Available; [64 witness runs and decision fixtures](results/simulator_smoke_v1.json) reproduced |
| [Matched development pilot](docs/research/MATCHED_PILOT_V1.md) | Available; 24 pairs, three synthetic families, and 12 controls |
| [Confirmatory protocol and freeze](docs/research/CONFIRMATORY_PROTOCOL_V1.md) | Recorded before evaluation; 48 pairs in two new families |
| [Held-out confirmatory comparison](docs/research/CONFIRMATORY_RESULTS_V1.md) | Complete; 11/96 for each method at two reads |

The witness uses three Boolean fields and eight constructed states. With two unit-cost reads, the best fixed field set certifies **4 of 8** states; an adaptive tree that reads the active route and then the corresponding approval certifies **8 of 8**. This is an exact result for the constructed example. No LLM or real workflow was evaluated.

## Development pilot

At two unit reads per case, greedy adaptive reads certify **22/48** cases versus **19/48** for an optimized fixed order at the same total cost. With a cheap grouped read, both reach **32/48**. The [pilot report](docs/research/MATCHED_PILOT_V1.md) separates the gains, the cost of observations, and the cases where evidence is insufficient.

![ResumeCert pilot coverage across read budgets](results/matched_pilot_coverage_v1.svg)

## Confirmatory result

At two unit-cost reads, greedy adaptive and optimized fixed certified the same **11/96** snapshots in the two held-out families. Each spent 184 units. The registered interpretation is **no pooled gain**. Adding a unit-cost grouped query raised both to **30/96** at the same total cost. See the [report](docs/research/CONFIRMATORY_RESULTS_V1.md) and [full run traces](results/confirmatory_v1_runs.jsonl.gz).

## Exploratory SQLite transfer

An archive receipt experiment checks whether a verified snapshot certificate still authorizes the action after another writer changes the database. At budget four, atomic sufficient-evidence revalidation wrote **64 valid and zero invalid receipts**, compared with **60 valid and zero invalid** for matching all evidence. Full predicate evaluation wrote **76 valid and zero invalid**. [Study and complete traces](docs/research/ARCHIVE_TRANSFER_V1.md)

## Durable checkpoint repair

After a SQLite writer changes the authorization route, ResumeCert validates field epochs and reads just enough new evidence to rebuild the decision. In the exploratory archive fixture, a three-read cap recovered **76/76** eligible requests versus **64/76** for a fresh start at the same cap. The [study](docs/research/ARCHIVE_REPAIR_V1.md) also accounts for the cost of epoch checks.

## Delivery after an uncertain acknowledgement

A two-store SQLite experiment connects verified archive commits to a durable outbox and a keyed destination receipt. With two recovery cycles, stable deduplication completed 7 of 8 schedules with one effect each. The persistent outage left one pending. [Design and reproduction](docs/research/ARCHIVE_DELIVERY_V1.md)

## Destination revocation and receipt recovery

A queued synthetic handoff can lose its dispatch authority before arriving. The [study](docs/research/DESTINATION_REVOCATION_V1.md) compares a destination-side generation fence with sender checks and shows how an independent receipt lookup can recover an existing effect after revocation.

## Failover between independent providers

Two destinations may each honor the same idempotency key and still produce two effects. The [64-run study](docs/research/PROVIDER_FAILOVER_V1.md) evaluates the tradeoff of waiting for proof of no effect and permanent primary retirement before enabling a secondary.

## Retention after cleanup and restore

Deleting old recovery records can admit a delayed request again. The [54-run study](docs/research/RETENTION_V1.md) retains a compact independent closure boundary before cleanup. It also demonstrates the remaining duplicate risk for unclosed operations whose recovery image is restored backwards.

## Recovery of the unclosed tail

A receipt cache still has a gap between target commit and receipt persistence. The [63-run study](docs/research/OPEN_TAIL_V1.md) adds an independent pre-effect claim, prevents replay after provider-image loss, and reports the unresolved work it leaves behind. Rolling back the independent guard remains a failing boundary control.

## Resolving unknown outcomes with provider evidence

An authenticated empty lookup can precede a late effect. The [60-run study](docs/research/TERMINAL_EVIDENCE_V1.md) verifies evidence scope and purpose before confirming an effect or enabling the approved secondary. The contract requires independently retained terminal provider state; a provider-rollback control demonstrates the limit.

## Provider authority after projection restore

The [51-run study](docs/research/PROVIDER_AUTHORITY_V1.md) retains effect receipts and permanent retirement outside the working projection. Its shared-restore control shows the remaining dependency on the retained authority.

## Authority verification after rollback

The [39-run study](docs/research/AUTHORITY_ROLLBACK_V1.md) puts a revision and state commitment outside the provider restore domain. Equal-revision divergent images expose the limit of checking the revision alone. The crash-gap and shared-restore controls describe when the witness cannot recover service.

## Recovering a witnessed transition

The [24-run study](docs/research/WITNESS_REDO_V1.md) reconstructs one already witnessed SQLite transition from its exact predecessor. The external-effect control shows why blind resend requires a separate contract.

## Recovering several witnessed changes

The [bounded redo study](docs/research/AUTHORITY_REDO_CHAIN_V1.md) compares the same backups across one-, two-, and four-change windows. The four-change window recovers four of six stale backups. Fault runs check rollback of a partial replay and recovery after process exit.

## Rebuilding a lost provider file

The [witnessed checkpoint study](docs/research/AUTHORITY_CHECKPOINT_V1.md) holds the four-record redo window constant and adds one sealed SQLite image. It reconstructs a new provider file in five paired fault conditions and tests process exit before and after publication.

## Recovering when the newest checkpoint is damaged

The [overlapping checkpoint study](docs/research/OVERLAPPING_CHECKPOINTS_V1.md) compares one image, two images at the original cadence, and two images with redo coverage at every head after warm-up. With the same four-record window, overlapping retention recovered in five of eight conditions compared with two for either control.

## Recovering after joint witness and provider loss

The [pinned recovery bundle study](docs/research/PINNED_RECOVERY_BUNDLE_V1.md) exports a complete provider image and a separately retained receipt. It reconstructs a new provider and witness pair at the pinned revision and tests common loss, joint rollback and stale archive substitution.

## Publishing the latest point with verified history

The [recovery catalog study](docs/research/RECOVERY_CATALOG_V1.md) advances the independent receipt and bundle together after replaying from the previous published image. Its version-only control exposes a higher-revision fork and its fault tests cover missing redo, delayed publication and interrupted commits.

## Recovering from replicated archives

The [replicated archive study](docs/research/REPLICATED_RECOVERY_ARCHIVE_V1.md) stores the current receipt independently from content-addressed image copies. It verifies recovery after loss, rollback or corruption of the first store and tests interrupted publication.

## Recovering after a receipt store rolls back

The [redundant recovery watermark study](docs/research/REDUNDANT_RECOVERY_WATERMARKS_V1.md) uses three receipt stores with the same two image copies. It verifies and writes back the highest observed receipt when at least two stores are readable. The tests cover individual receipt rollback and process exit between receipt commits.

## Recovering after a shared receipt rollback

The [independent recovery journal study](docs/research/EXTERNAL_RECOVERY_JOURNAL_V1.md) records each published receipt outside the local rollback domain. It recovers the latest verified image when all three local receipts roll back or disappear, and measures the effect of losing the journal itself.

## Recovering when the independent journal is lost

The [replicated recovery journal study](docs/research/REPLICATED_RECOVERY_JOURNAL_V1.md) verifies matching history prefixes across three journals. Recovery can continue with two readable journals and repairs shorter histories before returning. The study also enumerates every assignment of current, older and absent states to the three journals after a shared local receipt rollback.

## Recovering after correlated journal rollback

The [portable recovery checkpoint study](docs/research/PORTABLE_RECOVERY_FLOOR_V1.md) uses a separately retained SHA-256 pin to set the minimum acceptable publication history. With the verified image still available, the checkpoint can restore the certified version and repair older journals even after every current journal copy is lost.

## Acknowledging a publication only after its recovery checkpoint

The [automatic recovery checkpoint study](docs/research/AUTOMATIC_RECOVERY_CHECKPOINT_V1.md) synchronizes both image and checkpoint copies, then advances the independent checkpoint pin before acknowledging publication. It compares automatic pinning with a pending manual refresh and checks both process-exit boundaries and a concurrent publication.

## Retaining checkpoint history without copying it at every publication

The [incremental checkpoint study](docs/research/INCREMENTAL_RECOVERY_CHECKPOINTS_V1.md) uses content-addressed suffixes between geometrically spaced full checkpoints. It measures the retained bytes and active checkpoint objects through 128 publications and tests recovery with complementary and shared archive faults.

## Reading the pinned checkpoint without traversing a long suffix chain

The [dyadic checkpoint study](docs/research/DYADIC_RECOVERY_CHECKPOINTS_V1.md) publishes a digest-indexed manifest of immutable power-of-two receipt blocks. It compares retained bytes and active objects through 256 publications and tests recovery after losing a prior publication's pinned object.

## Reclaiming obsolete checkpoint objects

The [checkpoint retention study](docs/research/CHECKPOINT_RETENTION_V1.md) uses shared archive locks for normal operations and exclusive locks to preview or reclaim checkpoint objects unreachable from every current pin. It measures the reclaimed metadata and verifies cold recovery after a local rollback.

## Restoring independent checkpoint replicas

The [checkpoint scrub study](docs/research/CHECKPOINT_SCRUB_V1.md) verifies every live copy against the pinned digest and rebuilds missing or corrupt replicas from verified bytes. It measures cold recovery with one archive at a time before and after repair.

The [whole replica rebuild study](docs/research/CHECKPOINT_REPLICA_REBUILD_V1.md) replaces a lost archive directory with verified checkpoint dependencies and the recovery images between the independent pin and the compatible journal head. It compares isolated recovery and logical copy volume with a full archive copy.

## Reproduce

Python 3.12 is used for repository verification. No API key, GPU, or package installation is needed.

```bash
python proof/witness.py
python scripts/verify_repository.py
python -m unittest discover -s tests -v
python -m resumecert demo --check results/simulator_smoke_v1.json
python -m resumecert pilot --check results/matched_pilot_v1.json
python scripts/verify_freeze.py
python scripts/run_confirmatory.py --check results
python scripts/run_archive_transfer.py --check results
python scripts/run_archive_repair.py --check results
python scripts/run_archive_delivery.py --check results/archive_delivery_v1.json
python scripts/run_destination_revocation.py --check results/destination_revocation_v1.json
python scripts/run_provider_failover.py --check results/provider_failover_v1.json
python scripts/run_retention.py --check results/retention_v1.json
python scripts/run_open_tail.py --check results/open_tail_v1.json
python scripts/run_terminal_evidence.py --check results/terminal_evidence_v1.json
python scripts/run_provider_authority.py --check results/provider_authority_v1.json
python scripts/run_authority_rollback.py --check results/authority_rollback_v1.json
python scripts/run_witness_redo.py --check results/witness_redo_v1.json
python scripts/run_authority_redo_chain.py --check results/authority_redo_chain_v1.json
python scripts/run_authority_checkpoint.py --check results/authority_checkpoint_v1.json
python scripts/run_overlapping_checkpoints.py --check results/overlapping_checkpoints_v1.json
python scripts/run_recovery_bundle.py --check results/recovery_bundle_v1.json
python scripts/run_recovery_catalog.py --check results/recovery_catalog_v1.json
python scripts/run_recovery_archive.py --check results/recovery_archive_v1.json
python scripts/run_recovery_watermarks.py --check results/recovery_watermarks_v1.json
python scripts/run_recovery_journal.py --check results/recovery_journal_v1.json
python scripts/run_journal_quorum.py --check results/journal_quorum_v1.json
python scripts/run_recovery_floor.py --check results/recovery_floor_v1.json
python scripts/run_automatic_recovery.py --check results/automatic_recovery_v1.json
python scripts/run_incremental_checkpoint.py --check results/incremental_checkpoint_v1.json
python scripts/run_dyadic_checkpoint.py --check results/dyadic_checkpoint_v1.json
python scripts/run_checkpoint_retention.py --check results/checkpoint_retention_v1.json
python scripts/run_checkpoint_scrub.py --check results/checkpoint_scrub_v1.json
python scripts/run_checkpoint_replica_rebuild.py --check results/checkpoint_replica_rebuild_v1.json
python scripts/run_research_closeout.py --check
```

GitHub Actions runs the reproduction and unit checks. The artifact check preserves the recorded witness and the proposal and institutional mark digests; the simulator checks cover the read budget and evidence verification.

## Research version and review

The controlled analysis and complementary engineering studies are consolidated in the [research closeout](docs/research/RESEARCH_CLOSEOUT_V1.md). Feature expansion for this version is frozen. A model-based read policy remains a separately scoped exploratory study. See the [research status](docs/research/STATUS.md).

To cite this repository, use [CITATION.cff](CITATION.cff). The institutional marks are displayed in the [acknowledgments](docs/ACKNOWLEDGMENTS.md) for educational context.
