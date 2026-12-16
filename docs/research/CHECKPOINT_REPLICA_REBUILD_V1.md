# Rebuilding an archive replica after total directory loss

## Research question and evidence

Stage 30 verifies file copies inside the bound replica directories. After the loss of an entire directory, an ordinary restore can use the survivor. Publication and maintenance requiring every gate will fail until the missing slot returns. A separate complication comes from publication order. The recovery image and journal receipts can be durable before the independent pin moves. A replacement that carries only the pinned image may fail when ordinary restore selects a compatible later journal history.

The review on 2026-12-16 used targeted searches of FAST and OSDI proceedings, storage-system documentation, and Linux filesystem interfaces. Searches covered replica replacement, recovery availability, end-to-end integrity, and crash-consistent installation. We retained sources that directly inform the fault model, implementation contract, or evaluation. The review serves this engineering question and has no systematic-review coverage claim.

| Primary source | Finding or mechanism | Use in this study |
| --- | --- | --- |
| [Gupta et al., FAST 2026](https://www.usenix.org/conference/fast26/presentation/gupta) | Carries integrity metadata through the Linux I/O stack and evaluates FS-PI. | Verify bytes against application-level digests before activating the replica. |
| [Liu et al., FAST 2025](https://www.usenix.org/conference/fast25/presentation/liu-jing) | Validates filesystem process recovery with controlled and random fault injection. | Test process death at explicit namespace transition boundaries. |
| [Ganesan et al., FAST 2017](https://www.usenix.org/conference/fast17/technical-sessions/presentation/ganesan) | Finds that replicated systems can lose availability or data after a single filesystem fault. | Exercise recovery with the original source disconnected. |
| [OpenZFS replacement](https://openzfs.github.io/openzfs-docs/man/v2.3/8/zpool-replace.8.html) and [Ceph backfill](https://docs.ceph.com/en/latest/rados/operations/monitoring-osd-pg/) | Reconstructs assigned data when a replacement device or OSD joins. | Rebuild one known replica slot from surviving copies. |
| [Mohan et al., OSDI 2018](https://www.usenix.org/conference/osdi18/presentation/mohan) and Linux [rename](https://man7.org/linux/man-pages/man2/rename.2.html) and [fsync](https://man7.org/linux/man-pages/man2/fsync.2.html) contracts | Bounded crash cuts can expose persistence errors. Linux supports no-replace rename and separate directory synchronization. | Stage before activation, reject competing destinations, and sync the parent before acknowledgement. |

## Design and testable claims

For each authority, let the independent pin end at revision \(p\) and the longest compatible journal history end at \(h\). The replacement carries the checkpoint dependencies of the current pin and the recovery images referenced by the history from \(p\) through \(h\), inclusive. Each image digest is checked against its recovery anchor. The resolver also applies the existing receipt and journal compatibility checks. If \(h=p\), the replacement needs one image for that authority. Shared digest paths across authorities are copied once.

| Design considered | Recovery coverage and cost |
| --- | --- |
| Bind an empty directory and run stage 30 scrub | Repairs checkpoint files. A separate step is required to populate recovery images. |
| Copy the surviving directory in full | Preserves historical images and unrelated content. Used as the measured baseline. |
| Copy the current pin and its image | Covers rollback below the pin. A compatible journal ahead of the pin can require another image. |
| Copy the verified recovery window | Covers each compatible journal tip in the window. Selected for the implementation and tested against the full copy. |

The operation takes the exclusive gates on surviving archive roots and a transaction on the independent pin store. It checks every enrolled identity, stages the artifacts in a private sibling directory, writes the bound gate, and synchronizes the staged data. A Linux no-replace rename activates the complete directory in one step. The parent directory is synchronized before success is returned. New publication still uses the existing gates and pin protocol.

### Results

| Pinned publications | Later committed journal entries | Full copy files / logical bytes | Rebuilt files / logical bytes | Revisions recovered with the original archive offline |
| ---: | ---: | ---: | ---: | --- |
| 15 | 0 | 21 / 743,103 | 6 / 54,949 | 19 |
| 255 | 2 | 267 / 18,243,040 | 12 / 359,878 | 259, 260, 261 |

Both variants matched the recorded revision and state digest in all four paired restore cases. The original source confirmed both terminal proofs in every case, and each earlier dispatch remained retired. The larger workload wrote about 98.03% fewer logical payload bytes than the full copy. The comparison excludes the gate and includes a small unrelated fixture file in the full copy. Counts describe logical file payloads, with no inference about device writes or elapsed time.

Unit controls cover a corrupt source image, complete loss of the archive domain, a competing empty destination, two concurrent rebuild attempts, publication after installation, and abrupt process exit directly before and after the install. A separate test exercises the intermediate image when the pin lags the journals. Process exit before installation can leave a private staging directory. A fresh attempt ignores it. An exit after installation leaves a complete active directory under the tested process-failure model.

### Operating scope

Use the already configured, absent archive path with an existing parent directory. The operation assumes cooperating processes on one Linux host, a filesystem supporting no-replace rename, all other archive gates, at least two valid journals per authority, and surviving bytes for the required recovery artifacts. The independent register and journals stay external to every archive root. The test corpus is synthetic SQLite data. The tests exercise process exits and injected errors. Host power-loss behavior and throughput under concurrent workload are outside the measured scope.

```python
report = archive.rebuild_checkpoint_replica(archive.replicas[0])
```

```bash
python scripts/run_checkpoint_replica_rebuild.py --check results/checkpoint_replica_rebuild_v1.json
python -m unittest discover -s tests -p test_checkpoint_replica_rebuild.py -v
```

[Implementation](../../resumecert/checkpoint_retention.py) · [Data](../../results/checkpoint_replica_rebuild_v1.json) · [Persian report](CHECKPOINT_REPLICA_REBUILD_V1_FA.md)
