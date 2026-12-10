# Acknowledge publication after the independent checkpoint is durable

The [portable recovery checkpoint](PORTABLE_RECOVERY_FLOOR_V1.md) protects the version recorded by the operator's separately retained digest. A newer publication can return while the operator still holds the old digest. When journals and local receipts subsequently roll back, recovery can return that older version. This stage makes the independent digest update part of the publication acknowledgement.

## Commit protocol

1. Read the current independent pin and retrieve the matching canonical checkpoint from either data archive. Use the existing checkpoint verifier to check lineage, publish and synchronize the two image copies, and update the journals and local receipts.
2. Verify that all three journals agree on the published point. Export the checkpoint and install it by content hash in both archive directories. Synchronize the files and their directory entries.
3. Use a short SQLite transaction to compare the independent row with the pin read at the start. Only a matching row can advance. Return publication success after this transaction commits. A stalled writer whose expected row changed receives a retryable failure.

The register stores one current revision and digest per authority. A successful retry for an already pinned state leaves that row unchanged. Recovery validates the pinned checkpoint, then uses the existing recovery path. It may return a newer, visible verified extension, including a publication interrupted before the independent commit. The independently protected floor only advances when the pin commits. Independent pin initialization requires explicit enrollment from a trusted current stage 25 checkpoint. Missing pins do not bootstrap themselves.

```python
from contextlib import closing

from resumecert.archive_transfer import connect
from resumecert.automatic_recovery import AutomaticCheckpointArchive, create_publication_pin_store

with closing(connect(independent_pin_path)) as db:
    create_publication_pin_store(db)
archive = AutomaticCheckpointArchive(receipts, image_roots, journals, independent_pin_path)
archive.enroll(provider_id, store_id, existing_checkpoint_bytes, independently_recorded_digest)
published = archive.publish(service)
restored = archive.restore_latest(provider_id, store_id, fresh_destination)
```

In a migration, retain the exact trusted digest while moving to the new wrapper. Use the automatic wrapper for every subsequent publication acknowledgement and the existing offline provider fencing procedure before serving from a restored provider.

## Measured results

Both policies use the same SQLite workload and publish revisions 3 and 6. The manual policy retains the revision 3 pin at the time of fault injection except in the explicit refresh control. Both policies lose the original provider and witness. Exact revision 6 recovery verifies both original provider receipts and source confirmations and rejects both retired dispatches.

| Condition | Manual update | Automatic update |
| --- | --- | --- |
| Healthy | 6 | 6 |
| All journals and local receipts rolled back | 3 | 6 |
| Two empty journals reprovisioned, third journal and all local receipts absent | 3 | 6 |
| Local metadata rolled back and primary checkpoint copy corrupted | 3 | 6 |
| Local metadata rolled back and both current images lost | 3 | Refused |
| Local metadata rolled back and two journals lost | Refused | Refused |
| Independent pin also rolled back | 3 | 3 |
| Manual pin refreshed before local metadata rolled back | 6 | 6 |

Two subprocess tests exit immediately before and immediately after the independent pin commit. Both new images and both checkpoint objects have already been installed. With the local metadata rolled back in both cases, the first test recovers revision 1 and the second recovers revision 2. Without that rollback, the visible history in the first test also supports recovery of revision 2. A concurrent test holds one writer before the final compare and swap. A second writer pins revision 3, and the stalled revision 2 writer receives a conflict.

The fixture's pin register uses one row in an 8,192-byte SQLite file. The two-entry checkpoint is 757 bytes per copy. Full checkpoint snapshots are retained in the archives, so cumulative metadata can grow quadratically with publication count. The prototype stops if the independent register is unavailable or neither replica contains the exact pinned checkpoint. If the register and every other source of recent history roll back together, the older state can still be recovered. The experiments use controlled SQLite file faults and process exits on one host. Storage independence and physical power-loss guarantees depend on the deployment.

## Sources

- Apache Iceberg publishes immutable metadata before updating its current pointer with a check-and-put. This study applies the pattern to recovering acknowledged publication state after local rollback. [Apache Iceberg table specification](https://iceberg.apache.org/spec/)
- LogDrive separates durable data from sequencing. This study keeps only the revision and digest in the independently committed register, with the checkpoint and image kept in the archive directories. [Vickers et al., OSDI 2026](https://www.usenix.org/conference/osdi26/presentation/vickers)

```bash
python scripts/run_automatic_recovery.py --check results/automatic_recovery_v1.json
python -m unittest discover -s tests -p test_automatic_recovery.py -v
```

[Implementation](../../resumecert/automatic_recovery.py) · [Results](../../results/automatic_recovery_v1.json) · [Persian report](AUTOMATIC_RECOVERY_CHECKPOINT_V1_FA.md) · [Contributions](../../CONTRIBUTORS.md)
