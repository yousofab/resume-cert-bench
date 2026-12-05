# Publish the latest recoverable state with verified history

The [pinned recovery bundle](PINNED_RECOVERY_BUNDLE_V1.md) restores exactly the image selected by an independent receipt. An older valid receipt still selects an older state. This stage gives an independent SQLite catalog the responsibility for choosing the latest published point and verifies the history between successive published points.

## Publication and recovery

Provision the catalog outside the live provider and witness failure domain. The first publication trusts the configured live witness and uses the existing verified export. Subsequent publication reads the committed catalog image and the live witness's bounded redo suffix. It verifies the old image, checks the suffix from the catalog's committed revision and logical digest, then replays all intervening commands into a private copy. Each successor digest and the final SQLite integrity check must pass.

The final transaction compares the catalog row against the row observed before verification. A concurrent change forces the delayed publisher to retry from the newly committed image. A retry of the same head is a no-op. The receipt and full SQLite image share one SQLite commit, with one logical image per provider and store. A process killed just before commit leaves the previous pair usable. The implementation uses full SQLite synchronization during publication.

Recovery selects a row by the configured provider and store identity. It takes the catalog writer lock through offline reconstruction, verifies the image and receipt using the existing recovery path, and publishes a new provider and witness pair at a fresh directory. Access to the old provider or witness is unnecessary. The existing offline cutover constraint applies.

A snapshot can lag live changes accepted after it was observed. The catalog defines the latest *successfully published* point. With redo capacity K, an advance by d revisions requires 1 ≤ d ≤ K and every verified link. Advancing beyond K requires earlier publication while the needed links still exist. The last verified point remains usable when later evidence is missing.

```python
from contextlib import closing

from resumecert.archive_transfer import connect
from resumecert.recovery_catalog import RecoveryCatalog, create_recovery_catalog

with closing(connect(independent_path)) as db:
    create_recovery_catalog(db)

catalog = RecoveryCatalog(independent_path)
receipt = catalog.publish(service)
recovered = catalog.restore_latest(receipt.provider_id, receipt.store_id, fresh_directory)
```

## Matched evaluation

A six-revision SQLite workload produces two signed receipts and retires both dispatches. Both policies publish revisions 3 and 6. Each then receives the same update proposal. The version-only control verifies an exported candidate and replaces the current point solely on increasing revision. The history-checked policy replays from the previously published image. After each decision, the original live files are removed before restoration. Intended-history restores also verify both original signed receipts, both source confirmations and rejection of the old dispatches.

| Publication proposal | Version-only control | History-checked catalog |
| --- | --- | --- |
| Retry published revision 6 | Restores 6 | Restores 6 |
| Valid successor 7 | Restores 7 | Restores 7 |
| Late revision 3 | Refused, restores 6 | Refused, restores 6 |
| Different state at revision 6 | Refused, restores 6 | Refused, restores 6 |
| Higher fork at revision 7 | **Restores divergent 7** | **Refused, restores 6** |
| Genuine revision 11 with earlier redo pruned | Restores 11 | Refused, restores 6 |
| Genuine revision 8 with redo 7 removed | Restores 8 | Refused, restores 6 |
| Valid successor 7 with both live checkpoint images damaged | Refused, restores 6 | Restores 7 from existing catalog image and redo |

All eight history-checked runs restored a published point on the intended history, compared with seven for the version-only control. Two legitimate proposed revisions were held at revision 6 because the catalog could not verify the path. Recovery from the catalog also enabled one safe advance with both active checkpoint images damaged. These are counts for deliberately constructed conditions, with no estimate of production frequency.

The tests cover a delayed publication racing a newer commit, real subprocess exit after the update statement and before commit, continued publication from a restored witness, refusal of an incomplete catalog image and failure to open a missing catalog. A separate control rolled back the entire catalog file to revision 3. That previously trusted file still produced a valid revision-3 restore. The catalog's own independent storage is the freshness root.

## Sources and scope

- Nimble uses an append-only ledger for independently detecting rollback. This prototype relies on one trusted catalog with a bounded redo chain for each forward publication. [Angel et al., OSDI 2023](https://www.usenix.org/conference/osdi23/presentation/angel)
- Certificate Transparency consistency proofs verify the previous history as a prefix of a newer view. Here the verified relation is application-state continuity through exact SQLite replay. [RFC 9162, §2.1.4](https://www.rfc-editor.org/rfc/rfc9162.html#name-merkle-consistency-proofs)
- Timelock Drive uses isolated storage and append-only metadata to protect backup versions under a stronger threat model. The same-host evaluation here models independent storage paths and controlled failures. [Rosenblum et al., OSDI 2026](https://www.usenix.org/conference/osdi26/presentation/rosenblum)

The experiment assumes one trusted live witness at bootstrap, an independently retained catalog, intact source and guard state, and an offline cutover. It verifies local logical transitions. A fully rolled-back catalog, concurrent online operation of multiple authorities, external effects and physical power-loss durability remain distinct failure boundaries.

```bash
python scripts/run_recovery_catalog.py --check results/recovery_catalog_v1.json
python -m unittest discover -s tests -p test_recovery_catalog.py -v
```

[Implementation](../../resumecert/recovery_catalog.py) · [Runner](../../scripts/run_recovery_catalog.py) · [Traces](../../results/recovery_catalog_v1.json) · [Persian report](RECOVERY_CATALOG_V1_FA.md)
