"""Reproduce the space reclaimed by pin-aware checkpoint collection."""
import argparse
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run_automatic_recovery import current_pin
from run_authority_redo_chain import local_state
from run_dyadic_checkpoint import active_objects, start
from run_incremental_checkpoint import object_path, publish
from resumecert.checkpoint_retention import RetainedCheckpointArchive


SIZES = (31, 255, 256)


def inventory(root):
    return {path.name: path.stat().st_size for path in root.glob("*.checkpoint.json")}


def measure(root, publications):
    fixture, service, pins = start(root, "stage_28")
    previous = fixture.archive
    archive = RetainedCheckpointArchive(previous.watermarks, previous.replicas,
                                        previous.journals, previous.pin_store)
    archive.bind_checkpoint_retention()
    fixture.archive = archive
    old_journal, old_receipt = root / "earlier-journal.sqlite3", root / "earlier-receipt.sqlite3"
    for number in range(3, publications + 1):
        publish(fixture, service, number, pins)
        if number == 4:
            shutil.copyfile(archive.journals[0], old_journal)
            shutil.copyfile(archive.watermarks[0], old_receipt)

    fixture.original = local_state(service)
    first, second = archive.replicas
    pin = current_pin(fixture)
    needed = {object_path(first, digest).name for digest in active_objects(first, pin[1])}
    before = inventory(first)
    assert before == inventory(second)
    images = {path for replica in archive.replicas for path in replica.glob("*.sqlite3")}
    preview = archive.collect_checkpoints()
    assert preview.live_objects == len(needed) and preview.removed == 0
    assert before == inventory(first) and before == inventory(second)
    assert len(preview.candidates) == 2 * len(before.keys() - needed)
    result = archive.collect_checkpoints(dry_run=False)
    after = inventory(first)
    assert result.candidates == preview.candidates and result.removed == len(preview.candidates)
    assert after == inventory(second) and after.keys() == needed
    assert all(path.is_file() for path in images) and current_pin(fixture) == pin
    assert archive.collect_checkpoints().candidates == ()

    service.authority.path.unlink()
    service.witness_path.unlink()
    for path in archive.journals:
        shutil.copyfile(old_journal, path)
    for path in archive.watermarks:
        shutil.copyfile(old_receipt, path)
    recovered = archive.restore_latest(*service._identity, root / "after-checkpoint-collection")
    assert recovered.verify_current() == pin[0] == publications + 4
    assert result.reclaimable_bytes == 2 * (sum(before.values()) - sum(after.values()))
    return {"publications": publications, "retained_objects_before_per_archive": len(before),
            "retained_objects_after_per_archive": len(after),
            "bytes_before_per_archive": sum(before.values()),
            "bytes_after_per_archive": sum(after.values()),
            "removed_objects_both_archives": result.removed,
            "removed_bytes_both_archives": result.reclaimable_bytes,
            "recovered_revision": recovered.verify_current(), "confirmations": fixture.confirm(recovered)}


def result():
    rows = []
    for count in SIZES:
        with TemporaryDirectory() as work:
            rows.append(measure(Path(work), count))
    return {"schema": "resumecert-checkpoint-retention-v1", "measurements": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    output = json.dumps(result(), sort_keys=True, indent=2) + "\n"
    if args.check is None:
        print(output, end="")
    elif args.check.read_text() != output:
        parser.exit(1, "Checkpoint retention results differ\n")
    else:
        print("Reproduced three before-and-after checkpoint sweeps with verified cold recovery")


if __name__ == "__main__":
    main()
