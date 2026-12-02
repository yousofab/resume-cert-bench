# Overlapping checkpoint retention under a fixed redo limit

The [previous implementation](AUTHORITY_CHECKPOINT_V1.md) rebuilds a lost provider from one sealed SQLite image and a bounded redo suffix. An unreadable or missing sealed image leaves the witness head intact but prevents reconstruction. This experiment separates the effect of keeping an older image from the effect of keeping enough redo to make it usable.

## Retention rule

With redo capacity K, seal every S effective state changes after the first seal. Keep the two newest seals per pinned provider and store. After two regular seals, the older image has age S immediately after a seal and at most 2S − 1 just before the next seal. Therefore the largest fixed sealing interval that covers the previous image at every head is floor((K + 1) / 2). The bound assumes intact redo and an intact older image. For K = 4, seal every 2 changes and replay at most 3 changes from the previous seal. The first generation has only one image.

`OverlappingCheckpointAuthority` rotates the previous slot, stores the new image, advances the head and appends and prunes the redo chain in the same witness transaction. If rotation fails, all these writes roll back. An existing witness can enable the extra table with `create_fallback_checkpoint_store`. The steady-state guarantee starts after two seals under the new schedule. A capacity change likewise needs a new, covered pair.

Recovery reads both images, the head and each relevant suffix from the same witness read snapshot. The current slot is tried first. If it is unavailable or fails the checkpoint or suffix checks, the older slot is eligible only when it can reconstruct the exact same head. Both paths verify image bytes, pinned identity, revision and logical digest, then verify every replayed successor and SQLite integrity before publication. Publication is atomic at a fresh path. A filesystem conflict does not trigger a replay from a second image. The admission check still compares the output to the live witness before service.

## Matched evaluation

Three policies run eight paired conditions at head 6 with identical redo revisions 3–6. The original provider file is absent in every run. Success requires exact state, both original signed receipts, both source confirmations and rejection of both retired dispatches. The storage-matched control preserves two images at the original cadence of four changes.

| Policy | Images before fault | Image bytes | Rebuilt and confirmed |
| --- | --- | ---: | ---: |
| Single checkpoint, interval 4 | 5 | 49,152 | 2 / 8 |
| Two checkpoints, interval 4 | 1, 5 | 98,304 | 2 / 8 |
| Two checkpoints with overlap, interval 2 | 3, 5 | 98,304 | 5 / 8 |

| Condition | Single checkpoint | Two at original cadence | Two with overlap |
| --- | --- | --- | --- |
| Healthy data | Seal 5, one replay | Seal 5, one replay | Seal 5, one replay |
| Latest seal missing | Refused | Refused | Seal 3, three replays |
| Bit flip in latest seal | Refused | Refused | Seal 3, three replays |
| Different state with recomputed byte hash | Refused | Refused | Seal 3, three replays |
| All retained images damaged | Refused | Refused | Refused |
| Shared redo at revision 6 missing | Refused | Refused | Refused |
| Older-only redo missing, latest sound | Seal 5, one replay | Seal 5, one replay | Seal 5, one replay |
| Older-only redo missing, latest damaged | Refused | Refused | Refused |

At head 6 the storage-matched control's older image is five changes behind. It needs revision 2, which has already been pruned. The overlapping policy recovers through revisions 4–6. Every unsuccessful case leaves the output path absent. An independent test exercises 40 recovery positions after warm-up over capacities 1 through 8 and reaches the calculated worst-case age for each. Another test fails the new-slot write after previous-slot rotation and the pending prune and verifies that the entire witness transaction rolls back.

## Related work and limits

- Sprite LFS uses alternating checkpoint regions for crash recovery. Linux F2FS searches its two checkpoint copies for the latest valid data. This stage uses alternate application-state images and sizes their spacing to the redo budget. [Rosenblum and Ousterhout, SOSP 1991, §4.1](https://www.cis.upenn.edu/~bcpierce/courses/dd/papers/rosenblum91design.pdf) · [Linux F2FS documentation](https://www.kernel.org/doc/html/latest/filesystems/f2fs.html)
- PostgreSQL documents the continuous archived log sequence required after the base backup. Here each candidate must have its own contiguous route to the same committed head. [PostgreSQL PITR documentation](https://www.postgresql.org/docs/19/continuous-archiving.html)
- Timelock Drive uses isolated, append-only metadata and time-locked storage to protect backup versions against a stronger threat model. The two images here share a trusted SQLite witness. This experiment tests individual image loss or corruption with a surviving witness and sufficient redo. [Rosenblum et al., OSDI 2026](https://www.usenix.org/conference/osdi26/presentation/rosenblum)

The reported bytes count only the sealed SQLite images. At capacity four, doubling the seal frequency relative to the single-image policy adds full-image capture and writing work. This study measures coverage and retained bytes on a synthetic fixture. Both slots and the redo share a failure domain. Witness loss, joint rollback and external effects retain the earlier limits.

```bash
python scripts/run_overlapping_checkpoints.py --check results/overlapping_checkpoints_v1.json
python -m unittest discover -s tests -p test_overlapping_checkpoints.py -v
```

[Implementation](../../resumecert/authority_checkpoint.py) · [Runner](../../scripts/run_overlapping_checkpoints.py) · [Traces](../../results/overlapping_checkpoints_v1.json) · [Persian report](OVERLAPPING_CHECKPOINTS_V1_FA.md)
