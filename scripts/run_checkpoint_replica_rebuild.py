"""Compare whole-archive copy and verified rebuild after complete replica loss."""
import argparse
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run_automatic_recovery import current_pin
from run_authority_redo_chain import local_state
from run_dyadic_checkpoint import active_objects, start
from run_incremental_checkpoint import publish
from resumecert import automatic_recovery, revocable_delivery
from resumecert.checkpoint_retention import RetainedCheckpointArchive, _GATE
from resumecert.effect_delivery import Notice
from resumecert.witnessed_authority import StateMismatch


def keep_metadata(root, archive, revision):
    journal, receipt = root / f"journal-{revision}.sqlite3", root / f"receipt-{revision}.sqlite3"
    shutil.copyfile(archive.journals[0], journal)
    shutil.copyfile(archive.watermarks[0], receipt)
    return journal, receipt


def publish_without_advancing_pin(archive, service, number):
    notice = Notice(f"replica-rebuild-fixture:{number}", "inert registration")
    with service._session(("register", notice, None)) as (db, _):
        revocable_delivery._register_in_transaction(db, notice)
    with patch.object(automatic_recovery, "_replace_pin", side_effect=OSError("interrupted pin")):
        try:
            archive.publish(service)
        except OSError as error:
            assert str(error) == "interrupted pin"
        else:
            raise AssertionError("independent publication pin was advanced")
    return service.verify_current()


def archive_footprint(directory):
    files = [path for path in directory.iterdir() if path.name != _GATE and path.is_file()]
    return {"payload_files": len(files), "payload_bytes": sum(file.stat().st_size for file in files)}


def run_case(root, pinned_publications, unpinned_publications):
    fixture, service, pins = start(root, "stage_28")
    previous = fixture.archive
    archive = RetainedCheckpointArchive(previous.watermarks, previous.replicas,
                                        previous.journals, previous.pin_store)
    archive.bind_checkpoint_retention()
    fixture.archive = archive
    for number in range(3, pinned_publications + 1):
        revision = publish(fixture, service, number, pins)
        if number == 4:
            old_metadata = keep_metadata(root, archive, revision)

    pin = current_pin(fixture)
    rollback_cases = {"older_than_pin": (old_metadata, pin[0], local_state(service))}
    for number in range(pinned_publications + 1, pinned_publications + unpinned_publications + 1):
        revision = publish_without_advancing_pin(archive, service, number)
        key = "latest_journal" if number == pinned_publications + unpinned_publications else "intermediate_journal"
        rollback_cases[key] = (keep_metadata(root, archive, revision), revision, local_state(service))
    archive.collect_checkpoints(dry_run=False)
    service.authority.path.unlink()
    service.witness_path.unlink()
    target, survivor = archive.replicas
    live = active_objects(survivor, pin[1])
    target.rename(root / "failed-archive")
    (survivor / "unrelated.txt").write_text("unrelated fixture content\n")
    confirmation_databases = {path: path.read_bytes() for path in (fixture.source, fixture.guard)}

    def restore_cases(label):
        results = {}
        for scenario, ((journal, receipt), revision, expected) in rollback_cases.items():
            for path in archive.journals:
                shutil.copyfile(journal, path)
            for path in archive.watermarks:
                shutil.copyfile(receipt, path)
            recovered = archive.restore_latest(*service._identity, root / f"{label}-{scenario}")
            assert recovered.verify_current() == revision and local_state(recovered) == expected
            for path, payload in confirmation_databases.items():
                path.write_bytes(payload)
            fixture.original = expected
            results[scenario] = {"revision": revision, "confirmations": fixture.confirm(recovered)}
        return results

    try:
        archive.scrub_checkpoints(dry_run=False)
    except StateMismatch as error:
        assert "not bound" in str(error)
    else:
        raise AssertionError("stage 30 unexpectedly rebuilt a missing directory")
    assert not target.exists()

    shutil.copytree(survivor, target)
    complete_copy = archive_footprint(target)
    offline = root / "offline-survivor"
    survivor.rename(offline)
    try:
        copy_recovery = restore_cases("copy")
    finally:
        offline.rename(survivor)
    target.rename(root / "full-copy-control")

    rebuilt = archive.rebuild_checkpoint_replica(target)
    compact_copy = archive_footprint(target)
    assert rebuilt.checkpoint_objects == len(live)
    assert rebuilt.recovery_images == unpinned_publications + 1
    assert compact_copy == {"payload_files": rebuilt.checkpoint_objects + rebuilt.recovery_images,
                            "payload_bytes": rebuilt.checkpoint_bytes + rebuilt.image_bytes}
    assert not (target / "unrelated.txt").exists()
    assert current_pin(fixture) == pin
    assert not archive.scrub_checkpoints().defects
    survivor.rename(offline)
    try:
        rebuilt_recovery = restore_cases("rebuild")
    finally:
        offline.rename(survivor)
    assert copy_recovery == rebuilt_recovery

    return {"pinned_publications": pinned_publications, "unpinned_publications": unpinned_publications,
            "pin_revision": pin[0], "stage_30_refused_missing_root": True,
            "complete_copy": complete_copy, "verified_rebuild": compact_copy,
            "checkpoint_objects": rebuilt.checkpoint_objects, "recovery_images": rebuilt.recovery_images,
            "isolated_recovery": rebuilt_recovery}


def result():
    cases = []
    for pinned, unpinned in ((15, 0), (255, 2)):
        with TemporaryDirectory() as work:
            cases.append(run_case(Path(work), pinned, unpinned))
    return {"schema": "resumecert-checkpoint-replica-rebuild-v1", "cases": cases}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    output = json.dumps(result(), sort_keys=True, indent=2) + "\n"
    if args.check is None:
        print(output, end="")
    elif args.check.read_text() != output:
        parser.exit(1, "Checkpoint replica rebuild results differ\n")
    else:
        print("Reproduced two archive replacements and four matched solo recovery cases")


if __name__ == "__main__":
    main()
