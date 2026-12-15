"""Reproduce the loss and restoration of independent checkpoint recovery paths."""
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
from resumecert.provider_authority import AuthorityUnavailable
from resumecert.witnessed_authority import StateMismatch


def run_case(root, publications):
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
    service.authority.path.unlink()
    service.witness_path.unlink()
    archive.collect_checkpoints(dry_run=False)
    first, second = archive.replicas
    pin = current_pin(fixture)
    needed = active_objects(first, pin[1])
    damaged = object_path(first, needed[1])
    missing = object_path(second, needed[2])
    damaged.write_bytes(b"damaged checkpoint")
    missing.unlink()

    def restore(name, offline=None):
        for path in archive.journals:
            shutil.copyfile(old_journal, path)
        for path in archive.watermarks:
            shutil.copyfile(old_receipt, path)
        hidden = root / "disconnected-archive"
        if offline is not None:
            offline.rename(hidden)
        try:
            restored = archive.restore_latest(*service._identity, root / name)
        except AuthorityUnavailable:
            assert not (root / name).exists()
            return None
        finally:
            if offline is not None:
                hidden.rename(offline)
        assert restored.verify_current() == pin[0]
        assert local_state(restored) == fixture.original
        return restored

    assert restore("combined-before") is not None
    before = [restore(f"single-before-{i}", offline) is not None for i, offline in enumerate(archive.replicas)]
    assert before == [False, False]
    preview = archive.scrub_checkpoints()
    assert preview.live_objects == len(needed) and preview.repaired == 0
    assert sorted(d.reason for d in preview.defects) == ["corrupt", "missing"]
    assert not missing.exists() and damaged.read_bytes() == b"damaged checkpoint"
    applied = archive.scrub_checkpoints(dry_run=False)
    assert applied.defects == preview.defects and applied.repaired == 2
    assert not archive.scrub_checkpoints().defects and current_pin(fixture) == pin
    recovered = [restore(f"single-after-{i}", offline) for i, offline in enumerate(archive.replicas)]
    assert all(item is not None for item in recovered)
    confirmations = fixture.confirm(recovered[0])

    damaged.write_bytes(b"recoverable checkpoint")
    for replica in archive.replicas:
        object_path(replica, needed[-1]).unlink()
    try:
        archive.scrub_checkpoints(dry_run=False)
    except StateMismatch as error:
        assert "no verified checkpoint replica" in str(error)
    else:
        raise AssertionError("scrub did not stop on an unrecoverable object")
    assert damaged.read_bytes() == b"recoverable checkpoint" and current_pin(fixture) == pin
    return {"publications": publications, "active_objects": len(needed),
            "independent_recovery_paths_before": sum(before),
            "independent_recovery_paths_after": len(recovered),
            "combined_recovery_before": True, "defects": ["corrupt", "missing"],
            "repaired_copies": applied.repaired, "repaired_bytes": applied.repaired_bytes,
            "recovered_revision": pin[0], "confirmations": confirmations,
            "double_loss_stopped_before_any_repair": True}


def result():
    cases = []
    for publications in (15, 255):
        with TemporaryDirectory() as work:
            cases.append(run_case(Path(work), publications))
    return {"schema": "resumecert-checkpoint-scrub-v1", "cases": cases}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    output = json.dumps(result(), sort_keys=True, indent=2) + "\n"
    if args.check is None:
        print(output, end="")
    elif args.check.read_text() != output:
        parser.exit(1, "Checkpoint scrub results differ\n")
    else:
        print("Reproduced two verified replica repairs and two double-loss controls")


if __name__ == "__main__":
    main()
