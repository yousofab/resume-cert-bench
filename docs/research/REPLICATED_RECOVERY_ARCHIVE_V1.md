# Restore an exact published point from replicated archives

The [recovery catalog](RECOVERY_CATALOG_V1.md) verifies forward progress and stores the latest image with its receipt in one SQLite database. Rolling that database back can also roll back its freshness decision. This study keeps the current receipt in a separately retained watermark database. It evaluates exact recovery when one or both archive copies are lost, rolled back or corrupt.

## Publication and recovery

The watermark has one row per provider and store. It binds the revision, logical state digest, SHA-256 of the full SQLite image and redo capacity for future recovery. Archive images are named by that SHA-256. Installations create an object without replacing an existing name. They verify an existing object before reuse.

The first publication uses the existing verified export. Later publications copy a matching image from an archive and verify the live witness's bounded redo suffix from that published point. The same replay and state verification used by the catalog applies. The publisher synchronizes each image and its directory. Once every configured copy is ready, it advances the watermark in one SQLite transaction conditional on the observed receipt. A late publisher loses the compare-and-swap. A failed or interrupted installation leaves the previously committed receipt unchanged. Unreferenced images can remain in the stores. Their collection and the retention of older objects are outside this prototype.

Recovery reads a single trusted watermark and opens only a matching image. The lookup covers the configured replica paths and verifies bytes before SQLite reads the candidate. A matching image is then validated and restored through the existing offline provider and witness reconstruction. The watermark writer lock is held through that handoff. After both copies of the anchored image disappear, older complete images remain outside the permitted recovery point. One good copy is sufficient for recovery. Forward publication requires every configured copy to be installed and verified. A same-head retry can reinstall a missing image.

```python
from contextlib import closing

from resumecert.archive_transfer import connect
from resumecert.recovery_archive import ReplicatedRecoveryArchive, create_recovery_watermark

with closing(connect(independent_path)) as db:
    create_recovery_watermark(db)

archive = ReplicatedRecoveryArchive(independent_path, (first_store, second_store))
receipt = archive.publish(service)
recovered = archive.restore_latest(receipt.provider_id, receipt.store_id, fresh_directory)
```

Provision the archive directories and watermark in their intended failure domains before publication. Cutover is offline and requires that old writers are fenced.

## Matched evaluation

A six-revision workload publishes versions 3 and 6. The original provider and witness are then removed. Three policies face seven matched storage conditions. Correct recovery returns exact state 6, both original signed receipts and confirmed source outcomes while rejecting both retired dispatches. For the inline policy, loss or rollback of the single data store means loss or rollback of the catalog file that contains the receipt. An independent watermark remains intact during the archive-only injections.

| Condition | Inline catalog | Independent watermark and one copy | Independent watermark and two copies |
| --- | --- | --- | --- |
| Healthy | 6 | 6 | 6 |
| First store missing | Refused | Refused | 6 |
| First store rolled back to version 3 | **3** | Refused | 6 |
| First image has changed bytes | Refused | Refused | 6 |
| All stores rolled back to version 3 | **3** | Refused | Refused |
| All archive data missing | Refused | Refused | Refused |
| Freshness metadata unavailable | Refused | Refused | Refused |
| Exact recovery of 6 | 1 of 7 | 1 of 7 | 4 of 7 |

On this fixture, the second copy adds 49,152 bytes for each full image. The two copies of the latest image occupy 98,304 bytes in total, apart from older retained or orphaned images and SQLite metadata. A separate control rolled back the independent watermark itself and restored version 3 when the matching old images still existed. The watermark remains the freshness root.

The focused tests exercise a missing mirror on publication, retry and repair of a missing copy at the same head, refusal to overwrite a corrupt existing object, a competing publisher's lost compare-and-swap, and a real process exit after both image copies are synced but before the watermark advances. Recovery after that exit returns the prior committed point. Retrying publication then advances successfully.

## Sources and scope

- LogDrive separates the durability of stored log data from sequencing. This prototype applies that separation to recovery images and the point selected for restoration. [Vickers et al., OSDI 2026](https://www.usenix.org/conference/osdi26/presentation/vickers)
- restic documents content-addressed, atomic, write-once objects. Here the independently stored receipt authorizes one exact image across replicas. [restic repository references](https://restic.readthedocs.io/en/stable/100_references.html)
- Nimble uses an independent append-only ledger for rollback protection. The single watermark here retains the trust assumption at one small independently stored database. [Angel et al., OSDI 2023](https://www.usenix.org/conference/osdi23/presentation/angel)
- Linux distinguishes synchronization of the file from synchronization of the directory entry. Both are requested before recording a new watermark. [Linux fsync(2)](https://man7.org/linux/man-pages/man2/fsync.2.html)

The experiment uses Linux paths on one host as proxies for failure domains. Process exit and controlled storage faults are exercised. Hardware power loss, remote object-store semantics, multi-host failover and replication of the watermark remain outside the evaluation. The archive persists the provider's recovery state. External effects retain the earlier recovery boundary.

```bash
python scripts/run_recovery_archive.py --check results/recovery_archive_v1.json
python -m unittest discover -s tests -p test_recovery_archive.py -v
```

[Implementation](../../resumecert/recovery_archive.py) · [Runner](../../scripts/run_recovery_archive.py) · [Traces](../../results/recovery_archive_v1.json) · [Persian report](REPLICATED_RECOVERY_ARCHIVE_V1_FA.md)
