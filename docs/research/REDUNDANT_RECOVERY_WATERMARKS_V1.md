# Restore an exact point after one recovery receipt store rolls back

The [replicated archive](REPLICATED_RECOVERY_ARCHIVE_V1.md) keeps two verified image copies and selects one according to an independent receipt. Its rollback control still restores an older valid image if the single receipt store is itself rolled back. This stage uses three independently provisioned SQLite receipt files and the same two image replicas.

## Publication and recovery

Publication acquires all three SQLite write locks in a fixed path order. It reads the highest observed receipt and checks the retained redo chain from that point. On bootstrap, it uses the existing verified export. Only after every configured image copy has been installed and synchronized does publication record the new receipt in all three databases. The acknowledgement follows all three commits. The locks serialize local publication and receipt repair. A missing receipt file pauses publication.

Recovery attempts to lock and read every configured receipt file. It requires two readable files and selects the highest revision observed among all readable files. Different receipts for the same observed revision stop recovery. The selected receipt's image must match its SHA-256 in at least one archive. The operation then stores that receipt in every reachable outdated or empty receipt file and commits before returning a restored provider and witness. A missing file stays missing. The file paths are fixed membership. An inode seen through two configured paths cannot count twice.

The freshness bound follows from the write-back rule. A returned recovery point has been durably recorded in at least two of the three stores. If at most one store is unavailable or rolled back, at least one of the recorded copies is still readable. Selecting the maximum over every readable store preserves that point. This assumes trusted writes and old on-disk states, and a readable matching image. The test case where the sole newer receipt survives an interrupted publication shows the value of reading the maximum over the reachable set.

The independent SQLite commits can be interrupted. A newly recorded receipt may be present in only one store after a process exit, with both archive images already durable. Recovery may complete that publication by verifying the image and repairing the receipt set. An interrupted caller therefore has an uncertain publication outcome. If all records of that unacknowledged publication disappear, the previous acknowledged point remains the recovery target.

```python
from contextlib import closing

from resumecert.archive_transfer import connect
from resumecert.recovery_archive import create_recovery_watermark
from resumecert.recovery_watermarks import RedundantRecoveryArchive

for path in (receipt_a, receipt_b, receipt_c):
    with closing(connect(path)) as db:
        create_recovery_watermark(db)

archive = RedundantRecoveryArchive((receipt_a, receipt_b, receipt_c), (first_store, second_store))
receipt = archive.publish(service)
recovered = archive.restore_latest(receipt.provider_id, receipt.store_id, fresh_directory)
```

Provision receipt paths in separate failure domains and fence the old provider before offline cutover. The committed receipt is observed while the local locks are held. Reconstruction uses a private verified copy after the receipt repair commits.

## Matched evaluation

A six-revision workload publishes versions 3 and 6. The original provider and witness are then removed. The two policies use identical image copies and face seven matched conditions. Successful exact recovery means state 6, both original signed receipts, both source confirmations and rejection of both retired dispatches. Recovery of 3 is recorded as stale.

| Condition | Single receipt store | Three receipt stores |
| --- | --- | --- |
| Healthy | 6 | 6 |
| First receipt rolled back to version 3 | **3** | **6, repairs first receipt** |
| First receipt file absent | Refused | 6 from remaining two |
| First receipt database empty | Refused | 6, fills empty receipt |
| Two receipt files absent | Refused | Refused |
| First receipt rolled back and first image corrupt | **3** | **6 via second image** |
| Latest image absent in both archives | Refused | Refused |
| Exact recovery of 6 | 1 of 7 | 5 of 7 |

The fixture's three SQLite receipt databases use 8,192 bytes each, with two matching image copies retained in both policies. Targeted tests separately roll back each of the three receipt files, interrupt a real process after one of three commits, verify repair from [1, 1, 2] to [2, 2, 2], deny progress on insufficient inputs and refuse equal-revision disagreement. The matched control rolls back all three receipt files and restores version 3. Shared rollback remains a trust boundary.

## Sources and scope

- Attiya, Bar-Noy and Dolev use tagged state and majority availability for replicated registers. This prototype adopts maximum-observation and write-back with fixed local stores and coordinated file locks. [Sharing memory robustly in message-passing systems, JACM 1995](https://groups.csail.mit.edu/tds/papers/Attiya/JACM95.pdf)
- Nimble replicates trusted state for rollback protection. Here the fault model consists of old or unavailable files with trusted receipt writers. [Angel et al., OSDI 2023](https://www.usenix.org/conference/osdi23/presentation/angel)
- LogDrive separates durable data from sequencing. The previous stage's image replicas remain the data layer in this experiment. [Vickers et al., OSDI 2026](https://www.usenix.org/conference/osdi26/presentation/vickers)

The experiment uses SQLite on one host and controlled offline storage faults. It assumes fixed membership, honest receipt publication and at most one isolated receipt-store fault between successful operations. Coordinated rollback of every receipt file, arbitrary receipt fabrication, network partitions, membership changes and physical power-loss durability are outside that bound. The previous external-effect and offline cutover limits apply.

```bash
python scripts/run_recovery_watermarks.py --check results/recovery_watermarks_v1.json
python -m unittest discover -s tests -p test_recovery_watermarks.py -v
```

[Implementation](../../resumecert/recovery_watermarks.py) · [Runner](../../scripts/run_recovery_watermarks.py) · [Traces](../../results/recovery_watermarks_v1.json) · [Persian report](REDUNDANT_RECOVERY_WATERMARKS_V1_FA.md)
