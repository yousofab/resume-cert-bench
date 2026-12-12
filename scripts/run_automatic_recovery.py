"""Reproduce the gap between acknowledged publication and a manual checkpoint pin."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run_journal_quorum import attempt_restore, inject_journal, provision_replicated
from run_recovery_archive import Fixture
from run_recovery_floor import checkpoint_of, install_checkpoint
from run_recovery_journal import roll_back_receipts
from run_recovery_watermarks import configured_stores
from resumecert import automatic_recovery as automatic, recovery_archive, recovery_journal
from resumecert.archive_transfer import connect


POLICIES = ("manual_pin", "automatic_pin")
EXPECTED = {
    "healthy": (6, 6),
    "all_local_metadata_rolled_back": (3, 6),
    "two_empty_journals_and_no_local_receipts": (3, 6),
    "joint_rollback_and_primary_checkpoint_corrupt": (3, 6),
    "joint_rollback_and_current_images_missing": (3, None),
    "joint_rollback_and_two_journals_missing": (None, None),
    "joint_rollback_including_pin": (3, 3),
    "manual_pin_refreshed_before_joint_rollback": (6, 6),
}


def setup(root, policy, *, archive_type=automatic.AutomaticCheckpointArchive):
    def enroll(fixture):
        seed = checkpoint_of(fixture)
        if policy == "manual_pin":
            install_checkpoint(fixture, seed)
            return
        path = root / "publication-pin.sqlite3"
        with closing(connect(path)) as db:
            automatic.create_publication_pin_store(db)
        legacy = fixture.archive
        fixture.archive = archive_type(
            legacy.watermarks, legacy.replicas, legacy.journals, path,
        )
        fixture.archive.enroll(*fixture.service._identity, *seed)
        shutil.copyfile(path, root / "older-pin.sqlite3")

    return Fixture(root, "anchored_two_copies", open_archive=provision_replicated,
                   after_first_publish=enroll)


def current_pin(fixture):
    with closing(connect(fixture.archive.pin_store)) as db:
        return automatic._read_pin(db, fixture.service._identity)


def inject(fixture, policy, scenario, root):
    journals = fixture.archive.journals
    automated = policy == "automatic_pin"
    if scenario == "healthy":
        return
    if scenario == "manual_pin_refreshed_before_joint_rollback" and not automated:
        install_checkpoint(fixture, checkpoint_of(fixture))
    if scenario == "two_empty_journals_and_no_local_receipts":
        for path in configured_stores(fixture):
            path.unlink()
        for path in journals:
            path.unlink()
        for path in journals[:2]:
            with closing(connect(path)) as db:
                recovery_journal.create_recovery_journal(db)
        return

    roll_back_receipts(fixture)
    for path in journals:
        inject_journal(fixture, path, "older")
    if scenario == "joint_rollback_and_current_images_missing":
        for replica in fixture.replicas:
            recovery_archive._object_path(replica, fixture.latest).unlink()
    elif scenario == "joint_rollback_and_two_journals_missing":
        for path in journals[:2]:
            path.unlink()
    elif automated:
        if scenario == "joint_rollback_including_pin":
            shutil.copyfile(root / "older-pin.sqlite3", fixture.archive.pin_store)
        elif scenario == "joint_rollback_and_primary_checkpoint_corrupt":
            automatic._checkpoint_path(fixture.replicas[0], current_pin(fixture)[1]).write_bytes(b"damaged")


def result():
    runs = []
    for scenario, revisions in EXPECTED.items():
        for policy, expected in zip(POLICIES, revisions, strict=True):
            with TemporaryDirectory() as work:
                root = Path(work)
                fixture = setup(root, policy)
                inject(fixture, policy, scenario, root)
                floor = (current_pin(fixture)[0] if policy == "automatic_pin"
                         else fixture.archive._floor[-1][0].revision)
                run = attempt_restore(fixture, expected, fixture.archive.journals)
                runs.append({"scenario": scenario, "policy": policy, "floor": floor, **run})

    controls = {}
    for scenario in ("pin_store_unavailable", "both_current_checkpoint_objects_missing"):
        with TemporaryDirectory() as work:
            fixture = setup(Path(work), "automatic_pin")
            _, digest = current_pin(fixture)
            if scenario == "pin_store_unavailable":
                fixture.archive.pin_store.unlink()
            else:
                for replica in fixture.replicas:
                    automatic._checkpoint_path(replica, digest).unlink()
            controls[scenario] = attempt_restore(fixture, None, fixture.archive.journals)

    with TemporaryDirectory() as work:
        fixture = setup(Path(work), "automatic_pin")
        _, digest = current_pin(fixture)
        with closing(connect(fixture.archive.pin_store)) as db:
            rows = db.execute("SELECT COUNT(*) FROM publication_pins").fetchone()[0]
        storage = {"pin_rows": rows, "pin_sqlite_bytes": fixture.archive.pin_store.stat().st_size,
                   "checkpoint_bytes": automatic._checkpoint_path(fixture.replicas[0], digest).stat().st_size,
                   "checkpoint_copies": len(fixture.replicas), "image_copies": len(fixture.replicas)}
    return {"schema": "resumecert-automatic-publication-pin-v1", "runs": runs, "controls": controls,
            "storage": storage}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    output = json.dumps(result(), sort_keys=True, indent=2) + "\n"
    if args.check is None:
        print(output, end="")
    elif args.check.read_text() != output:
        parser.exit(1, "Automatic publication pin results differ\n")
    else:
        print(f"Reproduced {len(POLICIES) * len(EXPECTED)} matched runs and two pin dependency controls")


if __name__ == "__main__":
    main()
