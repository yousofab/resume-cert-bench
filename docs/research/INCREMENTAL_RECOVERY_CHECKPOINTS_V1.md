# Retain publication checkpoints with linear metadata growth

[Stage 26](AUTOMATIC_RECOVERY_CHECKPOINT_V1.md) protects acknowledged publications by independently pinning an immutable checkpoint. It stores a new copy of the complete receipt history at every publication. With one new bounded-size receipt per publication, retaining all copies takes quadratic space. Stage 27 keeps the same pin commit and stores a full checkpoint at history lengths 1, 2, 4, 8 and successive powers of two. Other commits store a suffix and the digest of the pinned parent object. A publication that adds several receipts makes a full checkpoint if it crosses a power-of-two boundary.

## Publishing and restoring

Read and authenticate the object by its pinned digest. A suffix names its parent by SHA-256. Walk the links to a full checkpoint, concatenate suffixes in order, and validate authority identity, revision order and receipt-chain continuity before using the history as a floor. A valid copy can come from either archive at each hop. If a necessary object is missing from both, recovery stops before applying the older local receipts.

When publishing a suffix, verify that each archive still contains all objects on which that suffix will depend. Commit the new object in both archives before advancing the independent pin. A full checkpoint replaces the dependency chain for subsequent recovery. It can start a fresh chain if the prior pin remains readable across the archives. The prior publication semantics and journal quorum still apply. The SQLite register schema, path configuration and full checkpoint format remain usable by the incremental reader. Migrate by switching reads and writes to `IncrementalCheckpointArchive(receipts, image_roots, journals, pin_store)` with the current pin in place. The stage 26 reader needs a full checkpoint at the current pin.

For a healthy sequence of $n$ single-receipt publications, the total number of rows written in full checkpoints is $1+2+4+\dots+2^{\lfloor\log_2 n\rfloor}<2n$. Each remaining publication writes one suffix row. With bounded row size, retained checkpoint metadata is therefore $O(n)$ instead of $O(n^2)$ for full snapshots at every publication. The comparison counts logical file lengths and includes every retained checkpoint object. It excludes data images, journal files, physical block overhead, and extra objects from failed or competing writers. The implementation retains older objects. Validation still reconstructs the receipt history and can read multiple objects.

## Results

| Published checkpoints | Stage 26 bytes per archive | Stage 27 bytes per archive | Stage 27 active objects |
| ---: | ---: | ---: | ---: |
| 8 | 12,962 | 7,392 | 1 |
| 16 | 48,058 | 16,399 | 1 |
| 32 | 184,682 | 34,838 | 1 |
| 64 | 723,658 | 72,141 | 1 |
| 127 | 2,820,700 | 102,854 | 64 |
| 128 | 2,865,083 | 147,237 | 1 |

Stage 27 uses 94.9% fewer retained checkpoint bytes per archive at 128 publications. Active objects measure the number of logical checkpoint objects needed to reconstruct the pinned history. Stage 26 uses one at every measurement. Stage 27 shifts work from history rewriting to object retrieval and verification.

The fault study removes the live provider and witness and rolls all local journals and receipts back to the fourth publication, revision 8. Exact recovery verifies the latest authority and the original signed receipts. It also confirms both source operations and checks that both retired dispatches remain denied.

| Archive fault after local rollback | Full snapshots | Suffixes with full checkpoints |
| --- | --- | --- |
| Both archives healthy | Revision 11 | Revision 11 |
| Required intermediate objects survive in different archives | Revision 11 | Revision 11 |
| Both copies of a required intermediate object lost | Revision 11 | Refused |
| All objects older than the latest full checkpoint lost | Revision 13 | Revision 13 |
| Both copies of the independently pinned object lost | Refused | Refused |

Unit tests also cover an existing full pin, a durable suffix before a failed pin commit, idempotent retry, an incompatible suffix, and publication with a missing ancestor copy. The measurement uses controlled file faults on one SQLite host. It measures space and logical object counts without making latency or physical durability claims.

## Related work

- Iceberg reuses immutable manifests across snapshots. Here an immutable checkpoint suffix links to its predecessor and both replicas are installed before the independent pin advances. [Apache Iceberg table specification](https://iceberg.apache.org/spec/)
- Delta Lake compacts incremental log entries into checkpoints. This experiment uses geometrically spaced full checkpoints to bound total retained metadata without deleting older objects. [Delta Lake checkpointing](https://docs.delta.io/optimizations-oss/)
- LogDrive separates durable data from sequencing. The independent register in this prototype orders the pinned recovery object, which can either be a suffix or a full checkpoint. [Vickers et al., OSDI 2026](https://www.usenix.org/conference/osdi26/presentation/vickers)

```bash
python scripts/run_incremental_checkpoint.py --check results/incremental_checkpoint_v1.json
python -m unittest discover -s tests -p test_incremental_checkpoint.py -v
```

[Implementation](../../resumecert/incremental_checkpoint.py) · [Results](../../results/incremental_checkpoint_v1.json) · [Persian report](INCREMENTAL_RECOVERY_CHECKPOINTS_V1_FA.md) · [Contributions](../../CONTRIBUTORS.md)
