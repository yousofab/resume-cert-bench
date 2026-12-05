# Rebuild a lost witness and provider from a pinned recovery bundle

The [overlapping checkpoint policy](OVERLAPPING_CHECKPOINTS_V1.md) tolerates local damage to a checkpoint. Its two images and redo still share the active witness. The active provider and witness can disappear together or roll back to an older mutually consistent state. In the latter case the old pair can pass a check that compares only those two files.

## Recovery boundary

Export asks the live witness to rebuild a verified provider image using its existing latest-or-previous checkpoint selection. It seals that complete image at the observed head. The image is a standalone SQLite file. The receipt is a versioned `RecoveryAnchor` with the provider and store identity, revision, logical state digest, SHA-256 of the entire image and redo capacity for the rebuilt service. Retain the receipt in a trusted location independent of both the archive and the live files.

Restore copies the candidate to a private directory and checks its byte digest against the supplied receipt before opening it with SQLite. It then verifies pinned identity, revision, logical digest and SQLite integrity. A new witness starts at the same head with the complete image as its first seal. After the staged pair passes normal admission it is published at a fresh path with a directory rename. A path already in use is preserved. A process killed between reserving the name and renaming the pair can leave an empty reservation. The restored witness can accept later writes and rotate checkpoints normally. Historical redo and previous seals are outside the scoped export. The bundle preserves the data of one provider and store.

Use the capture receipt produced by the trusted witness and pass the receipt from its trusted location when restoring. Expose the restored pair to writers only after the old provider has been stopped or fenced. The bundle does not export source requests, guard state, signing keys, other providers or provider effects external to this SQLite authority. The capture records the observed head. An older officially retained receipt defines an older recovery point, so writes after that point are outside the bundle.

```python
import json
from dataclasses import asdict

from resumecert.recovery_bundle import RecoveryAnchor, export_recovery_bundle, restore_recovery_bundle

receipt = export_recovery_bundle(service, archive_path)
serialized_receipt = json.dumps(asdict(receipt), sort_keys=True, separators=(",", ":"))
# Preserve serialized_receipt in a separately trusted store.

trusted = RecoveryAnchor(**json.loads(receipt_from_trusted_store))
recovered = restore_recovery_bundle(archive_path, trusted, fresh_recovery_directory)
assert recovered.verify_current() == trusted.revision
```

## Matched evaluation

Both methods see the same synthetic six-revision history, provider faults and source/guard state. The live-witness control uses the overlapping checkpoint policy. The archive condition has an external receipt for revision 6. Exact recovery requires the logical digest, both original signed receipts, both source confirmations and rejection of the two retired dispatches.

| Condition | Live witness only | Independently pinned bundle |
| --- | --- | --- |
| Healthy | Revision 6 | Revision 6 |
| Both live files missing | Refused | Revision 6 |
| Both live files rolled back to revision 3 | Revision 3 admitted by the old witness | Revision 6 |
| Shared redo at revision 6 missing, provider absent | Refused | Revision 6 |
| Provider and witness absent, stale revision-3 bundle substituted | Refused | Refused against revision-6 receipt |
| Provider and witness absent, one archive byte changed | Refused | Refused against revision-6 receipt |
| Exact revision-6 recovery and both requests confirmed | 1 of 6 | 4 of 6 |

The revision-6 artifact is 49,152 bytes for this SQLite fixture and the separate compact JSON receipt is 257 bytes. The paired archive and receipt from revision 3 are a separate trust-root control. Presenting both produces a valid revision-3 service, three transitions behind revision 6. This is the verified recovery-point boundary. The experiment represents independent failure domains using separate paths and controlled losses on one host.

The unit suite also tests exporting through a damaged latest image using the previous valid seal, successful writes after recovery, an old receipt's ability to anchor only its exact revision, refusal of wrong identity and logical digest, byte validation before SQLite opens the candidate, no-clobber publication, and cleanup when directory publication fails.

## Sources and scope

- PostgreSQL's verification utility checks backups against a manifest and calls for test restores to validate actual service. This prototype checks a separately retained receipt and runs real application calls on each successful restore. [PostgreSQL 19, pg_verifybackup](https://www.postgresql.org/docs/19/app-pgverifybackup.html)
- Nimble uses an external append-only ledger for rollback protection. Here the recovery operator supplies a separately trusted pin for one closed capture. [Angel et al., OSDI 2023](https://www.usenix.org/conference/osdi23/presentation/angel)
- Timelock Drive uses isolated storage protection for old versions. That work informs the separation of writable live files, the archive and the trusted receipt. The prototype's faults model the loss and rollback of files, with no infrastructure service for retention or latest-receipt selection. [Rosenblum et al., OSDI 2026](https://www.usenix.org/conference/osdi26/presentation/rosenblum)

The archive must survive and the trusted receipt must still designate the intended recovery point. The experiment relies on an intact source and guard and on offline cutover on a local filesystem. Atomic publication was exercised under ordinary process I/O failure. Hardware power-loss durability and concurrent online failover are outside this experiment.

```bash
python scripts/run_recovery_bundle.py --check results/recovery_bundle_v1.json
python -m unittest discover -s tests -p test_recovery_bundle.py -v
```

[Implementation](../../resumecert/recovery_bundle.py) · [Runner](../../scripts/run_recovery_bundle.py) · [Traces](../../results/recovery_bundle_v1.json) · [Persian report](PINNED_RECOVERY_BUNDLE_V1_FA.md)
