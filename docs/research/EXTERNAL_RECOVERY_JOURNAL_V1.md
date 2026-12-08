# Recover the published version after all local receipts roll back

The [three-receipt archive](REDUNDANT_RECOVERY_WATERMARKS_V1.md) recovered version 3 when one snapshot rolled back every receipt from version 6. Both current image copies still existed. The [independent journal](../../resumecert/recovery_journal.py) moves the authority for choosing a recovery point to a separately provisioned store. Each entry binds the provider and store identity, revision, state and image digests, replay capacity, and the previous entry digest. The application rejects changes to existing rows and verifies the entire chain when reading it.

## Publication and recovery

1. Publication locks the three local receipt files in fixed order, then locks the journal. It verifies lineage from the journal tip using the retained redo, then installs and synchronizes both image copies.
2. The journal commits the new receipt before local receipts are updated. An interruption before that commit leaves the old recovery point current. An interruption afterward leaves the new point current, including when every local receipt still points to the old version.
3. Recovery checks the journal and rejects any local receipt ahead of it or disagreeing at the same revision. It verifies the exact image from either archive, repairs reachable local receipts and reconstructs the provider and witness. Missing local files remain absent and can be reprovisioned before the next publication. Recovery can run with zero local receipts.

Provision the journal outside the local snapshot and restore scope. For migration from an existing archive, supply a separately trusted `bootstrap_anchor` to the first `publish` call so the image can be verified against that starting point. With empty receipts and a new archive, use normal publication. The existing offline cutover procedure still requires fencing the old provider.

```python
from contextlib import closing

from resumecert.archive_transfer import connect
from resumecert.recovery_journal import JournaledRecoveryArchive, create_recovery_journal

with closing(connect(independent_journal_path)) as db:
    create_recovery_journal(db)

archive = JournaledRecoveryArchive(
    (receipt_a, receipt_b, receipt_c),
    (first_store, second_store),
    independent_journal_path,
)
receipt = archive.publish(service)
recovered = archive.restore_latest(receipt.provider_id, receipt.store_id, fresh_directory)
```

## Matched evaluation

Both policies publish versions 3 and 6 into two archives. The original provider and witness are then removed. Exact recovery verifies version 6, both original signed receipts, both source confirmations and rejection of both retired dispatches. A separate control rolls the journal and all three receipts back to 3 together.

| Condition | Three local receipts | Independent journal |
| --- | --- | --- |
| Healthy | 6 | 6 |
| All local receipts rolled back | 3 | 6, repairs all three |
| All local receipt files absent | Refused | 6 |
| All local receipt databases empty | Refused | 6, fills all three |
| All local receipts rolled back and primary image corrupted | 3 | 6, via the second image |
| All local receipts rolled back and both current images absent | 3 | Refused |
| Journal unavailable | 6 | Refused |
| Journal chain link missing | 6 | Refused |
| Journal alone rolled back | 6 | Refused |

The journal observation in the shared rollback control was 3, and recovery returned 3. In two process-exit tests, both new images had already been synchronized. Exiting before the journal committed recovered version 1. Exiting after that commit recovered version 2 and repaired the three local receipts from `[1, 1, 1]` to `[2, 2, 2]`. The six-revision fixture retains the same two image copies and uses an 8,192-byte journal with two entries. Journal verification reads a number of entries linear in the publication count for that identity.

## Evidence and scope

- Timelock Drive uses isolated storage metadata to retain recoverable states. This experiment takes the separation of failure domains as its design premise. [Rosenblum et al., OSDI 2026](https://www.usenix.org/conference/osdi26/presentation/rosenblum)
- Nimble places freshness evidence in an append-only service backed by trusted execution and replicated storage. The prototype uses an independently provisioned SQLite file as its trusted store. [Angel et al., OSDI 2023](https://www.usenix.org/conference/osdi23/presentation/angel)

The experiment runs on one host with controlled offline faults. The guarantees depend on trusted journal writes, a surviving current journal and a verified current image. The digest chain detects a broken historical link. A consistent rollback of the journal and all newer local receipts can erase the evidence of a publication. The measurements cover process exit and file faults on one host. Physical power loss, replicated consensus and production storage isolation need separate validation.

```bash
python scripts/run_recovery_journal.py --check results/recovery_journal_v1.json
python -m unittest discover -s tests -p test_recovery_journal.py -v
```

[Implementation](../../resumecert/recovery_journal.py) · [Test runner](../../scripts/run_recovery_journal.py) · [Results](../../results/recovery_journal_v1.json) · [Persian report](EXTERNAL_RECOVERY_JOURNAL_V1_FA.md)
