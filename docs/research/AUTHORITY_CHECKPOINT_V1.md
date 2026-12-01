# Rebuilding a provider from a witnessed checkpoint

The [bounded redo stage](AUTHORITY_REDO_CHAIN_V1.md) repairs a matching older provider when every missing transition survives in the witness. Loss of the provider file, an unreadable image and restore beyond that window still block service. This stage tests a separate recovery path that opens only the witness, starts from a sealed SQLite image and publishes a new file for offline cutover.

## Seal, rotate and recover

Provision `create_checkpoint_store(witness)` beside the existing witness and redo tables. `CheckpointedAuthority` retains one image per pinned provider and store. It seals at the first state-changing write and renews after each further `k` effective changes, where `k` is the configured redo capacity. At a seal, SQLite serializes the pending database into a private copy. That copy must match the pending content digest. It receives the revision that the witness is about to register. The witness advances its head, records the command, prunes the bounded suffix and stores the sealed image in one transaction. If sealing fails, the witness and provider transactions roll back.

With a fixed capacity and intact witness, the head remains at most `k - 1` changes beyond the checkpoint after the first seal. Since the journal keeps the latest `k` links, every subsequent revision is covered. For capacity four, the two seals in this experiment occur at revisions 1 and 5. The provider may still be at the predecessor after a failure between the witness commit and provider commit. A test exercises that gap when a rotation is due.

`rebuild_into(new_path)` reads the head, checkpoint, and ordered links from one witness snapshot. It validates the checkpoint byte hash, pinned identity, revision and logical digest. It verifies all redo links and recomputes each successor. SQLite checks the rebuilt database before publication. The staged file is closed, synchronized and linked atomically at the destination with no overwrite. A target with existing SQLite sidecars is rejected. The result identifies the observed revision and number of replayed changes. To cut over, configure `ProviderAuthority` with the candidate path and the same identity, then run `verify_current()` before enabling traffic. A witness advance between snapshot and publication can make a complete candidate stale, which the admission check rejects.

## Results

The two policies share a workload of six effective SQLite revisions and a four-entry redo window. The five paired recovery conditions are a two-revision backup lag, a five-revision lag, a same-revision fork, an unreadable file and complete loss of the provider path. A case passes if it reaches the original logical state, returns both original signed receipts, confirms both source requests and denies both retired dispatches. Each policy executes a fresh synthetic SQLite fixture for each condition.

| Input candidate | Bounded redo | Checkpoint plus the same redo window |
| --- | --- | --- |
| Two revisions behind | Repaired in place, two replays | New file, one replay |
| Five revisions behind | Quarantined | New file, one replay |
| Same revision with divergent content | Quarantined | New file, one replay |
| Unreadable SQLite file | Quarantined | New file, one replay |
| Provider path absent | Unavailable | New file, one replay |
| Exact state and both requests confirmed | 1 of 5 | 5 of 5 |

At revision 6 each policy retains redo revisions 3 to 6. The checkpoint policy also holds a **49,152-byte SQLite image** at revision 5, plus metadata and database storage overhead. The prior candidate is untouched in all five checkpoint cases. This measures the coverage and image cost of these fixtures. Image size depends on the provider database.

| Fault injected with provider absent | First outcome | Verified recovery |
| --- | --- | --- |
| One checkpoint byte changed | No published file | After restoring the correct image |
| Last redo record missing | No published file | After restoring the record |
| Process exits immediately before linking the verified candidate | No published file | Rebuild and retry |
| Process exits immediately after linking | Complete file remains | Reopen and verify |

The unit tests also cover failed rotation after the pending journal prune, a WAL-mode provider, a changed image with a recomputed byte hash that still fails the logical digest check, existing target and sidecars, witness outage, and an admission race.

## Evidence and limits

- PostgreSQL documents backup plus continuous log replay. The recoverability condition here is an unbroken suffix from a checkpoint with an exact application-state commitment. [PostgreSQL 18 PITR](https://www.postgresql.org/docs/18/continuous-archiving.html)
- PoWER models interruption and storage corruption as distinct verification problems. This motivates fault cases at publication and independent byte and logical integrity checks in the prototype. [LeBlanc et al., OSDI 2025](https://www.usenix.org/conference/osdi25/presentation/leblanc)
- XLL evaluates crash recovery and duplicate persistent writes in TiKV. Its evaluation motivates measuring the extra base-image bytes alongside the gain in recovery coverage. [Shawger et al., NSDI 2026](https://www.usenix.org/conference/nsdi26/presentation/shawger)

The witness is trusted and independently retained. Loss or rollback of the witness remains a recovery boundary. This prototype stores a full SQLite image including its data. Capture requires SQLite serialization support, temporary disk space and a witness BLOB large enough for the image. Publication requires a fresh offline path on a filesystem that supports hard links. The tests inject process exits. Power-loss durability of the directory entry, performance at deployment scale, and external side effects are outside the evaluation. A process killed during publication can leave its private staging directory behind. The [external-effect control](WITNESS_REDO_V1.md#external-effect-control) covers operations whose destination commits beyond the local SQLite transaction.

```bash
python scripts/run_authority_checkpoint.py --check results/authority_checkpoint_v1.json
python -m unittest discover -s tests -p test_authority_checkpoint.py -v
```

[Implementation](../../resumecert/authority_checkpoint.py) · [Runner](../../scripts/run_authority_checkpoint.py) · [Traces](../../results/authority_checkpoint_v1.json) · [Persian report](AUTHORITY_CHECKPOINT_V1_FA.md)
