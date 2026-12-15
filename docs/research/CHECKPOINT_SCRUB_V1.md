# Restore independent checkpoint replicas after complementary faults

[Stage 29](CHECKPOINT_RETENTION_V1.md) retains the checkpoint objects needed by current pins. A recovery can then succeed by reading some objects from one archive and the rest from another. That successful recovery can conceal that neither archive independently contains a complete verified history. Stage 30 adds explicit checkpoint scrubbing and repair using the independent pin and the same bound archive domain.

## Scrub protocol

1. Hold the exclusive archive gate used by collection and keep a transaction open on the pin database. Traverse every current pin with the existing readers for full, incremental and dyadic checkpoints.
2. At each reachable digest, check all configured copies. Classify missing paths and checksum mismatches separately. A surviving copy is a source only if its bytes match the expected digest. Complete history validation, including authority identity and revision, before repairing any path. Stop without modification if an object has no valid copy or a replica path is not a regular file.
3. Default to reporting defects. Applying the scrub revalidates the current pins, writes a temporary file from authentic bytes, synchronizes and rehashes it, atomically replaces the damaged or missing copy, and synchronizes the directory. If repair fails after some replacements, repeat the scrub. The earlier completed replacements remain verified.

```python
preview = archive.scrub_checkpoints()
for defect in preview.defects:
    print(defect.reason, defect.path)
```

`archive` is a bound `RetainedCheckpointArchive`. `scrub_checkpoints(dry_run=False)` is the explicit repair operation. It preserves pin values. Its scope is the checkpoint objects reachable from current pins. It uses the single Linux host and cooperating processes assumed by stage 29. Operators must restore access to the configured archive directories before running repair.

## Experiment

At 15 and 255 publications, collect obsolete checkpoint objects and inject complementary faults into two active objects. Corrupt a copy in the first archive and remove a different copy from the second. Delete the live provider and witness and roll the local receipts and journals back to revision 8 before each recovery attempt. Test both archives together, then test each archive alone before and after repair.

| Published checkpoints | Active checkpoint objects | Independent recovery paths before | Independent recovery paths after | Bytes rewritten | Recovered revision |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 15 | 5 | 0 of 2 | 2 of 2 | 4,278 | 19 |
| 255 | 9 | 0 of 2 | 2 of 2 | 66,655 | 259 |

Combined recovery succeeded before repair in both cases. After repair each archive independently recovered the current revision, and the recovered state still verified both original signed source confirmations and rejected both retired dispatches. A separate control in each fixture removes both copies of a later required object while an earlier object remains repairable. The scrub stops before writing even the repairable copy. Unit tests also cover an interrupted atomic replacement sequence, an unexpected nonregular path, and a damaged ancestor of a legacy suffix checkpoint.

These are controlled file faults on one SQLite host. Bytes rewritten sums the logical payload size for each completed copy. Fault occurrence and correlation in production storage need separate measurements.

## Related work

- The FAST 2008 storage study documents checksum mismatches and correlated corruption across disks. This fixture targets the difference between combined availability and independent replica health. [Bairavasundaram et al., FAST 2008](https://www.usenix.org/conference/fast-08/analysis-data-corruption-storage-stack)
- OpenZFS scrub verifies block checksums and repairs replicated damage from healthy copies. Here the eligible objects and expected hashes come from the independently pinned application checkpoint graph. [OpenZFS scrub documentation](https://openzfs.github.io/openzfs-docs/man/master/8/zpool-scrub.8.html)

```bash
python scripts/run_checkpoint_scrub.py --check results/checkpoint_scrub_v1.json
python -m unittest discover -s tests -p test_checkpoint_scrub.py -v
```

[Implementation](../../resumecert/checkpoint_retention.py) · [Results](../../results/checkpoint_scrub_v1.json) · [Persian report](CHECKPOINT_SCRUB_V1_FA.md) · [Contributions](../../CONTRIBUTORS.md)
