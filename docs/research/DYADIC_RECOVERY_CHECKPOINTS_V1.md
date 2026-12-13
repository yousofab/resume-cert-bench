# Limit checkpoint lookups with directly addressed receipt blocks

[Stage 27](INCREMENTAL_RECOVERY_CHECKPOINTS_V1.md) archives full checkpoints at powers of two and links new receipt suffixes between them. The retained metadata grows linearly for a healthy sequence of single-receipt publications. The active suffix path can still span half that sequence. Stage 28 represents a pinned history by its binary decomposition into contiguous power-of-two blocks. A canonical manifest commits to each block's row count and SHA-256 digest. If the receipt count is itself a power of two, the independent pin directly names one full checkpoint.

## Publishing and restoring

1. Reconstruct the verified receipt history using the current independent pin. The reader accepts the stage 26 full and stage 27 suffix formats during migration.
2. Partition the new history into contiguous blocks in descending powers of two. Reuse blocks that are identical to the ones in the current manifest or full checkpoint. Verify all reused copies and durably install both replicas of any new blocks and new manifest before advancing the existing compare-and-swap pin.
3. During recovery, authenticate each referenced object using its expected digest, using either archive for each object. Check manifest structure and block lengths. Assemble the history in order and validate all authority and receipt links before using it as a recovery floor.

For a history of $n$ receipts, a multi-block checkpoint requires $1 + \operatorname{popcount}(n)$ logical objects. A full checkpoint requires one. The manifest provides direct references to its blocks without dependency on earlier publication manifests. Total validation still processes $n$ receipt rows. Reads in this implementation are sequential. A missing or corrupt object in both archives stops recovery whenever that object is in the current manifest.

For a healthy sequence retaining every object, at each block size the distinct contiguous runs contain $O(n)$ rows in total. There are $O(\log n)$ sizes, and the total size of the manifests is $O(n\log n)$ as well. This gives a retained checkpoint byte bound of $O(n\log n)$ with bounded row sizes. Failed or competing publication attempts may leave additional objects. This study counts logical checkpoint file bytes. Data images, physical blocks, network latency, and wall-clock recovery times are outside the measurement.

## Measurements

| Published checkpoints | Stage 27 active objects | Stage 28 active objects | Stage 27 bytes per archive | Stage 28 bytes per archive |
| ---: | ---: | ---: | ---: | ---: |
| 63 | 32 | 7 | 49,935 | 87,658 |
| 127 | 64 | 8 | 102,854 | 202,988 |
| 128 | 1 | 1 | 147,237 | 247,371 |
| 255 | 128 | 9 | 209,213 | 460,989 |
| 256 | 1 | 1 | 298,012 | 549,788 |

At 255 publications, stage 28 cuts logical object reads by 93.0% and uses 2.20 times the retained checkpoint bytes per archive. The recovered path reads 89,542 logical bytes across those nine objects, versus 106,359 across the 128 stage 27 objects. At 256 both policies pin an independent full checkpoint. Results include 14 measurements in all.

## Fault cases

The fault study deletes the live provider and witness and restores all local journals and receipts to the fourth publication, revision 8. Exact recovery validates the latest authority and original signed receipts, confirms both source operations, and rejects both retired dispatches.

| Archive condition after local rollback | Stage 27 | Stage 28 |
| --- | --- | --- |
| Both archives healthy | Revision 11 | Revision 11 |
| Different required copies damaged in different archives | Revision 11 | Revision 11 |
| Both copies of the fifth publication's pinned file lost | Refused | Revision 11 |
| Both copies of a currently required non-head object lost | Refused | Refused |
| All objects outside the current checkpoint's dependency set lost | Revision 13 | Revision 13 |

Unit tests also cover migration from a live stage 27 suffix pin, block reuse, the read count at publication 15, retry after failure to advance the pin, and rejection of a validly hashed block with an incompatible receipt history. The tests use controlled file faults on one SQLite host.

## Related work

- Bentley and Saxe's binary transformation organizes static components by the powers of two in a changing population. This checkpoint design uses that partition for ordered receipt history. [Bentley and Saxe, Journal of Algorithms, 1980](https://www.sciencedirect.com/science/article/pii/0196677480900152)
- Iceberg reuses immutable manifests across snapshots. The checkpoint manifest takes the reuse pattern and binds its directly addressed receipt blocks by digest. [Apache Iceberg table specification](https://iceberg.apache.org/spec/)
- LogDrive separates durable data from sequencing. The independent register in this prototype orders the recovery manifest without storing the receipt blocks itself. [Vickers et al., OSDI 2026](https://www.usenix.org/conference/osdi26/presentation/vickers)

```bash
python scripts/run_dyadic_checkpoint.py --check results/dyadic_checkpoint_v1.json
python -m unittest discover -s tests -p test_dyadic_checkpoint.py -v
```

[Implementation](../../resumecert/dyadic_checkpoint.py) · [Results](../../results/dyadic_checkpoint_v1.json) · [Persian report](DYADIC_RECOVERY_CHECKPOINTS_V1_FA.md) · [Contributions](../../CONTRIBUTORS.md)
