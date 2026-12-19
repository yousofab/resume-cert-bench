# Research status

## Available now

- The Persian research proposal in PDF and editable DOCX.
- The literature matrix and protocol that informed the proposal.
- A deterministic witness over eight constructed states, with its output and a verification command.
- [Simulator v1](SIMULATOR_V1.md): budgeted reads over fixed snapshots and independent verification. The [recorded fixtures](../../results/simulator_smoke_v1.json) match the standalone witness across 64 verified runs and cover allow, block, defer, and contradictory evidence.
- [Matched development pilot](MATCHED_PILOT_V1.md): 24 pairs across three synthetic families, 12 separate controls, and a grouped-read sensitivity.
- [Confirmatory protocol freeze](CONFIRMATORY_PROTOCOL_V1.md): 48 pairs across two new families, eight separate controls, and source and case commitments.
- [Confirmatory results](CONFIRMATORY_RESULTS_V1.md): the registered contrast was 0/96 at two unit reads. Each main policy certified 11 of 96 snapshots at a total cost of 184 units. The report includes sensitivity and control outcomes and links to the full traces.

- [Exploratory archive transfer](ARCHIVE_TRANSFER_V1.md) measures certificate validity at the commit boundary with a second SQLite connection and 7,680 deterministic trials.

- [Budgeted archive repair](ARCHIVE_REPAIR_V1.md) compares epoch-validated evidence reuse with fresh planning over 20,160 SQLite trials and includes cost sensitivity.

- [Archive notification recovery](ARCHIVE_DELIVERY_V1.md) checks source authorization, destination deduplication and unresolved delivery under eight local fault schedules.

- [Destination revocation](DESTINATION_REVOCATION_V1.md) compares commit-time fencing, sender rechecks and separate receipt recovery in 56 executable cases.

- [Provider failover](PROVIDER_FAILOVER_V1.md) compares reopenable fences and permanent retirement across 64 runs with two independent destinations.

- [Retention and restore](RETENTION_V1.md) evaluates independent prefix closure across 54 runs. It preserves closed-prefix rejection after metadata cleanup and offline provider-image restore, and includes a failing unclosed-tail control.

- [Open-tail recovery](OPEN_TAIL_V1.md) evaluates independently retained write-ahead claims in 63 runs. It prevents new same-provider effects for claimed operations after recovery-image loss, while preserving unresolved outcomes and a failing guard-rollback control.

- [Terminal provider evidence](TERMINAL_EVIDENCE_V1.md) evaluates authenticated observation versus purpose-bound terminal evidence across 60 runs. It adds a declared durable provider contract to resolve selected unknowns and preserves a failing provider-rollback control.

- [Retained provider authority](PROVIDER_AUTHORITY_V1.md) compares independent atomic effect and retirement retention with postcommit evidence copying in 51 runs, including a shared-restore boundary control.

- [Authority rollback verification](AUTHORITY_ROLLBACK_V1.md) compares identity, revision, and content checks in 39 runs. It covers equal-revision divergence, the witness-first crash window, and the shared-restore boundary.

- [Witness redo](WITNESS_REDO_V1.md) compares digest-only admission with one-transition reconstruction in 24 runs and checks the separate external-effect boundary.

- [Bounded witnessed redo](AUTHORITY_REDO_CHAIN_V1.md) compares backup lag against retention in 21 matched runs and verifies atomic replay in four interruption runs.

- [Witnessed checkpoint](AUTHORITY_CHECKPOINT_V1.md) compares offline rebuild from a sealed SQLite image with bounded redo in five paired conditions and four publication or retained-data fault runs.

- [Overlapping checkpoint coverage](OVERLAPPING_CHECKPOINTS_V1.md) derives the sealing interval for two usable generations under a fixed redo limit and compares three policies across 24 matched runs.

- [Independently pinned recovery bundle](PINNED_RECOVERY_BUNDLE_V1.md) rebuilds the provider and witness together, comparing six paired conditions and a stale-anchor control.

- [Recovery catalog](RECOVERY_CATALOG_V1.md) publishes a snapshot and receipt after verified replay from the existing published point. The study compares eight paired conditions and a catalog rollback control.

- [Replicated recovery archive](REPLICATED_RECOVERY_ARCHIVE_V1.md) separates the version receipt from the image stores and compares seven failure conditions under three policies.

- [Redundant recovery watermarks](REDUNDANT_RECOVERY_WATERMARKS_V1.md) tests three independent receipt files with verified read repair across seven paired failure conditions and a common rollback control.

- [Independent recovery journal](EXTERNAL_RECOVERY_JOURNAL_V1.md) checks recovery and receipt repair across nine paired conditions, two process-exit boundaries and a rollback control that includes the journal.

- [Replicated recovery journals](REPLICATED_RECOVERY_JOURNAL_V1.md) restores from compatible journal prefixes in nine paired conditions and 27 file-fault combinations after a shared local receipt rollback.

- [Portable recovery checkpoint](PORTABLE_RECOVERY_FLOOR_V1.md) adds an independently retained recovery floor and compares the same 27 file-fault combinations under two policies, plus three paired boundary controls.

- [Automatic recovery checkpoint publication](AUTOMATIC_RECOVERY_CHECKPOINT_V1.md) tests acknowledgement after an independent pin commit, with eight paired conditions, two dependency controls, two process-exit boundaries, and a concurrent writer test.

- [Incremental recovery checkpoints](INCREMENTAL_RECOVERY_CHECKPOINTS_V1.md) compares retained bytes and active object counts through 128 publications and tests five paired archive fault conditions.

- [Dyadic recovery checkpoints](DYADIC_RECOVERY_CHECKPOINTS_V1.md) compares direct block manifests with geometric suffix chains through 256 publications and repeats five paired fault conditions.

- [Checkpoint retention](CHECKPOINT_RETENTION_V1.md) measures three guarded sweeps, verifies recovery after local rollback, and tests races with in-flight publication.

- [Checkpoint scrub](CHECKPOINT_SCRUB_V1.md) verifies and repairs checkpoint replicas for current pins and compares independent recovery before and after complementary faults.

- [Whole replica rebuild](CHECKPOINT_REPLICA_REBUILD_V1.md) reconstructs a missing archive directory and measures isolated recovery and copy volume with the independent pin behind compatible journals.

- [Research closeout](RESEARCH_CLOSEOUT_V1.md) consolidates the registered result and exploratory studies, recounts the budget-two comparison and records the existing evidence digests.

- [Publication manuscript v1.0](../publication/ResumeCert_Manuscript_v1.pdf) and [reviewer dossier](../publication/REVIEW_GUIDE.md) (stage 33): four result-linked tables, three evidence figures, targeted literature ledger, disclosure and release checklist. Feature development is frozen; independent review and author-controlled distribution/submission remain pending.

## Separately scoped follow-on research

| Stage | Work | Exit criterion |
| --- | --- | --- |
| Model policy | Compare an LLM read policy with the deterministic reference policies | Report separately as exploratory |

The action is fixed in the primary experiment. The verifier certifies a decision only under the declared state space, observation contract, and stable snapshot. The study does not measure end-to-end task completion, human cognition, or production safety.
