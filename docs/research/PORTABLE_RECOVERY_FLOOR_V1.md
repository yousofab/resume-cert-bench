# Recover at or above an independently recorded checkpoint

In the [three-journal study](REPLICATED_RECOVERY_JOURNAL_V1.md), four of 27 storage-fault combinations returned revision 3 after publishing revision 6. Every readable journal and local receipt had lost the evidence of revision 6. A portable checkpoint adds an independent lower bound on the recoverable history using the same two image archives.

## Protocol

1. Export after publication. The exporter locks the reachable local receipts and all three journals, checks that the journal histories agree, compares reachable receipts, and verifies that at least one archived image matches the selected receipt.
2. Keep the checkpoint payload in backup media and independently retain the expected SHA-256 digest through a trusted channel outside their rollback scope. The canonical JSON payload contains the authority identities, all recorded publication receipts and their chain digests. The trusted digest covers the exact payload bytes.
3. Before restoring or publishing, validate the payload, its authority identity, and its complete receipt chain. When all valid journal histories and the checkpoint are compatible prefixes, select the longest. Verify the selected image, then append the missing history to the reachable journals and update the local receipts.

Recovery still requires two valid journal files because it repairs two copies before returning. Empty pre-provisioned files can receive the pinned history. Publication still requires all three journals and three local receipts, plus verified continuation from the selected point. A divergent valid journal, a conflicting reachable receipt, insufficient journal files, or no matching archive image stops recovery. A newly observed verified extension can advance beyond an earlier checkpoint.

```python
from pathlib import Path

from resumecert.recovery_floor import (
    CheckpointedJournalRecoveryArchive,
    export_recovery_checkpoint,
)

checkpoint, pin = export_recovery_checkpoint(three_journal_archive, provider_id, store_id)
Path("checkpoint.json").write_bytes(checkpoint)
# Record pin in the independent operator record before relying on this checkpoint.

protected = CheckpointedJournalRecoveryArchive(
    receipts, image_roots, journals, Path("checkpoint.json").read_bytes(), trusted_pin,
)
restored = protected.restore_latest(provider_id, store_id, fresh_destination)
```

In the example, `trusted_pin` is read from the independent operator record. Calculating it from the candidate payload at recovery time would remove the independent freshness evidence. Refresh the operator record after exporting a later checkpoint and follow the existing offline provider fencing procedure before serving from the restored state.

## Measured results

Both policies publish revisions 3 and 6. The operator records the revision 6 checkpoint before faults. The original provider and witness are then removed, all three local receipts roll back, and each journal is independently set to current, older or absent. An exact recovery includes revision 6, both original signed provider receipts, both source confirmations, and rejection of the two retired dispatches.

| Outcome across 27 matched conditions | Stage 24 | Stage 25 |
| --- | --- | --- |
| Exact recovery of 6 | 16 | 20 |
| Older recovery of 3 | 4 | 0 |
| Refused | 7 | 7 |

| Paired boundary control | Stage 24 | Stage 25 |
| --- | --- | --- |
| Both revision 6 images lost, revision 3 images remain | 3 | Refused |
| The available independent checkpoint is itself revision 3 during shared rollback | 3 | 3 |
| Two empty journal files reprovisioned, third journal and all local receipts absent | Refused | 6 |

The fixture's two-entry payload is 757 bytes and the separately retained SHA-256 pin is 32 bytes, or 64 hexadecimal characters. The payload size grows with the number of published receipts. The image-copy count is unchanged. The counts describe controlled SQLite file faults on one host. The checkpoint establishes a minimum known history. If the separately trusted pin and its payload both revert and every recent journal is lost, the earlier pin cannot distinguish that run from its earlier state.

## Related work

- Timelock Drive isolates backup metadata and retains historical states with an append-only design. This study places a small authority for recovery outside the backup rollback scope. [Rosenblum et al., OSDI 2026](https://www.usenix.org/conference/osdi26/presentation/rosenblum)
- TUF uses trusted metadata and checks version continuity to protect updates from rollback. Here the operator retains the exact digest of a complete recovery history, and recovery checks lineage and the matching image. [The Update Framework specification](https://theupdateframework.github.io/specification/latest/)
- Certificate Transparency defines consistency proofs for append-only Merkle logs. This prototype compares complete hash-linked prefixes, using an externally retained digest and trusted writers. [RFC 9162, §2.1.4](https://www.rfc-editor.org/rfc/rfc9162.html#section-2.1.4)

```bash
python scripts/run_recovery_floor.py --check results/recovery_floor_v1.json
python -m unittest discover -s tests -p test_recovery_floor.py -v
```

[Implementation](../../resumecert/recovery_floor.py) · [Results](../../results/recovery_floor_v1.json) · [Persian report](PORTABLE_RECOVERY_FLOOR_V1_FA.md) · [Contributions](../../CONTRIBUTORS.md)
