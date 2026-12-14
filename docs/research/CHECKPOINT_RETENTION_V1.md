# Reclaim checkpoint files without losing pinned recovery

[Stage 28](DYADIC_RECOVERY_CHECKPOINTS_V1.md) reduces the active checkpoint at publication 255 to nine files. Retaining every checkpoint still leaves 502 files per archive at that point. Stage 29 adds explicit collection of objects unreachable from the independent publication pins.

## Collection protocol

1. Bind the replica directories to one pin database and a fixed replica roster. Enrollment, publication, and recovery use shared advisory locks in deterministic path order. A collection, including a preview, holds exclusive locks. A publisher holds its locks from before staging checkpoint objects through the independent pin update.
2. Read every enrolled identity and pin from the bound database in one transaction. Follow the actual verified reader through each full checkpoint, historic suffix chain, or block manifest. Mark every authenticated object reached and verify every reconstructed history and head. An unavailable or inconsistent pin stops collection before any deletion.
3. Inventory the replica directories and select only regular files in the exact content-addressed checkpoint namespace whose digest was unmarked. Preview is the default. Applying a sweep recalculates the candidates under the locks, unlinks them, and synchronizes the directory entries. A retry of an interrupted sweep starts from a new pin snapshot.

The collector protects the union of the current pinned checkpoint histories. Former publication pins lose their role as retention roots once they advance. A copied external pin does not extend this set unless it is enrolled in the bound database. Checkpoint collection has its own file namespace, separate from provider image files and journals.

## Operating scope

Enable the collector after migrating all publishers and readers for this replica set to `RetainedCheckpointArchive`. Use the same pin database and replica roster for each participating identity. The lock files persist with the configured archive directories. The implementation uses Linux `flock` on a single host with a trusted, current pin database and cooperating processes. Deployments using network filesystems, uncoordinated legacy processes, multiple independent pin databases for the same replica directories, or out-of-band pin rollback require a different coordination design. Collection requires the full replica roster. Recovery can continue with one surviving archive if its checkpoint and image suffice.

```python
from resumecert.checkpoint_retention import RetainedCheckpointArchive

archive = RetainedCheckpointArchive(receipts, image_roots, journals, pin_store)
archive.bind_checkpoint_retention()
preview = archive.collect_checkpoints()
print(preview.reclaimable_bytes)
```

Calling `collect_checkpoints(dry_run=False)` applies a fresh sweep. Collection grants current pins priority over historical checkpoint files. To preserve an independent historical copy, retain its verified checkpoint and images outside the managed archive before enabling collection.

## Reclamation and recovery

| Published checkpoints | Files per archive before | After | Bytes per archive before | After | Recovered revision |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 31 | 57 | 6 | 36,793 | 11,469 | 35 |
| 255 | 502 | 9 | 460,989 | 89,542 | 259 |
| 256 | 503 | 1 | 549,788 | 88,799 | 260 |

At 255 publications, the sweep reclaims 80.6% of the checkpoint bytes. At 256 it reclaims 83.8%. These are logical file lengths and counts in temporary SQLite fixtures. Each run removes the live provider and witness, restores the local journals and receipts to revision 8, and then recovers the pinned revision from the swept archives. Both source confirmations and the denial of both retired dispatches remain verifiable.

In the concurrency test, the writer pauses after installing a manifest and before advancing its pin. The sweep waits for the writer, sees the new pin, and keeps its objects. Other tests cover the union across different enrolled identities, a legacy suffix pin, a missing rooted object, and an interrupted sweep with a successful retry.

## Related work

- Iceberg allows orphan-file removal and warns that staging by a concurrent writer can make a short retention interval unsafe. This prototype serializes sweep against staging with a shared archive lock. [Apache Iceberg maintenance](https://iceberg.apache.org/docs/latest/maintenance/)
- Git documents a similar race between a pruning traversal and an object written before a reference exists. It uses object age and related protections to mitigate the race. [Git garbage collection documentation](https://git-scm.com/docs/git-gc)
- LogDrive separates the durable storage of a shared log from its sequencing. In this experiment, the sequenced pin is an independent root for retaining checkpoint data. [Vickers et al., OSDI 2026](https://www.usenix.org/conference/osdi26/presentation/vickers)

```bash
python scripts/run_checkpoint_retention.py --check results/checkpoint_retention_v1.json
python -m unittest discover -s tests -p test_checkpoint_retention.py -v
```

[Implementation](../../resumecert/checkpoint_retention.py) · [Results](../../results/checkpoint_retention_v1.json) · [Persian report](CHECKPOINT_RETENTION_V1_FA.md) · [Contributions](../../CONTRIBUTORS.md)
