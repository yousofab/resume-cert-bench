# Recover from a lost or rolled-back independent journal

The [single-journal archive](EXTERNAL_RECOVERY_JOURNAL_V1.md) recovered from a shared local receipt rollback. Loss of that independent journal stopped recovery. An old journal could also recover an old version when the local receipts rolled back with it. This stage keeps three separately provisioned copies of the complete hash-linked publication history and uses the same two image archives.

## Recovery and publication

Recovery locks the reachable local receipt databases, then the three journal paths in fixed order. It reads all reachable journals and requires at least two valid chains. A missing file, database error or broken link makes that journal unavailable. Two configured paths that point to the same file cannot count as two copies.

Every valid chain must be an exact prefix of the longest valid chain. Histories that disagree stop both recovery and publication, even if they end at the same revision and receipt. Recovery checks the selection against the reachable local receipts and validates the image named by it. It then appends missing entries to the reachable prefixes and repairs the local receipts before returning a restored provider and witness. Missing or broken journal files need to be reprovisioned separately.

Publication requires all three local receipt files and all three valid journals. It checks retained redo from the selected point, stores and synchronizes both copies of the new image, and commits the journals before updating the local receipts. Requiring all journal paths for a new publication lets the writer see the history left by any earlier partial commit that is still present. A process exit can occur between independent SQLite commits. The interrupted caller gets no acknowledgement. A later recovery can promote a newer visible prefix if it verifies the image and durably repairs a second journal before returning.

After an acknowledged publication the point is in all three journals. After a successful recovery the selected point is in at least two. With at most one journal missing, corrupt or rolled back between successful operations, a valid remaining copy still contains that point. If only one readable copy remains, recovery refuses regardless of that copy's version.

## Reproducible evaluation

Both policies publish revisions 3 and 6. The original provider and witness are then removed. Exact recovery reproduces version 6, both original signed receipts and source confirmations, and rejects both retired dispatches. Unless a row says otherwise, fault trials also roll all three local receipts back to 3.

| Condition | One journal | Three journals |
| --- | --- | --- |
| Healthy, local receipts current | 6 | 6 |
| First journal missing | Refused | 6 |
| First journal rolled back | 3 | 6, repairs one journal |
| First journal chain broken | Refused | 6 |
| First journal, primary image and all local receipts missing | Refused | 6 |
| Two journals missing | Refused | Refused |
| Two journals rolled back, third current | 3 | 6, repairs both journals |
| Both current images missing | Refused | Refused |
| All journals rolled back, local receipts current | Refused | Refused |

The 27-case matrix assigns each journal one of three states after rolling all local receipts back. Every case with at most one journal fault recovers 6 (7 of 7). The full matrix yields 16 exact recoveries, 7 refusals and 4 stale recoveries. Every stale case has at least two readable old journals and zero surviving current journals. The counts measure this finite fault grid and do not estimate operational failure probabilities.

Two subprocess tests exit before or after the first actual journal commit. Both image copies were already durable. Before the commit, recovery returns 1. After it, the journals are `[1, 1, 2]` and the local receipts still read `[1, 1, 1]`. With another old journal removed, recovery returns 2, repairs the other older journal, and updates all three local receipts. The six-revision fixture uses 8,192 bytes per journal and two data archives.

## Deployment assumptions and sources

For migration, take the stage 23 archive out of service, retain its verified current journal, and provision two empty files using `create_recovery_journal`. Pass all three paths to `ReplicatedJournalRecoveryArchive(receipts, image_roots, journals)` and recover into a fresh destination before publishing there. Reuse the existing offline provider fencing procedure before cutover.

- ABD uses intersecting majorities and writes an observed value back across a majority. This prototype uses its overlap argument for freshness while checking full publication-chain compatibility across the visible files. [Attiya, Bar-Noy and Dolev, JACM 1995](https://groups.csail.mit.edu/tds/papers/Attiya/JACM95.pdf)
- LogDrive composes durability separately from sequencing. The experiment keeps the existing data replicas and varies only the durability of publication metadata. [Vickers et al., OSDI 2026](https://www.usenix.org/conference/osdi26/presentation/vickers)
- Nimble replicates an append-only freshness service with trusted execution. This prototype assumes trusted writers and models fixed membership and offline storage faults on one host. [Angel et al., OSDI 2023](https://www.usenix.org/conference/osdi23/presentation/angel)

The three journals must be placed across separate rollback domains in a deployment. If no current journal or higher local receipt survives, an internally valid old history can still be selected. Physical power loss, network partitions, membership changes and arbitrary storage fabrication require a separate validation model.

```bash
python scripts/run_journal_quorum.py --check results/journal_quorum_v1.json
python -m unittest discover -s tests -p test_journal_quorum.py -v
```

[Implementation](../../resumecert/journal_quorum.py) · [Runner](../../scripts/run_journal_quorum.py) · [Traces](../../results/journal_quorum_v1.json) · [Persian report](REPLICATED_RECOVERY_JOURNAL_V1_FA.md)
