"""Reproduce the portable checkpoint floor across correlated journal faults."""
import argparse
from collections import Counter
from contextlib import closing
from itertools import product
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run_journal_quorum import attempt_restore, inject_journal, provision_replicated
from run_recovery_archive import Fixture
from run_recovery_journal import roll_back_receipts
from run_recovery_watermarks import configured_stores
from resumecert import recovery_archive, recovery_floor, recovery_journal
from resumecert.archive_transfer import connect


def fixture_at_six(root):
    return Fixture(root, "anchored_two_copies", open_archive=provision_replicated)


def checkpoint_of(fixture):
    return recovery_floor.export_recovery_checkpoint(fixture.archive, *fixture.service._identity)


def install_checkpoint(fixture, checkpoint):
    archive = fixture.archive
    fixture.archive = recovery_floor.CheckpointedJournalRecoveryArchive(
        archive.watermarks, archive.replicas, archive.journals, *checkpoint,
    )


def matched(states, protected):
    with TemporaryDirectory() as work:
        fixture = fixture_at_six(Path(work))
        checkpoint = checkpoint_of(fixture)
        if protected:
            install_checkpoint(fixture, checkpoint)
        journals = fixture.archive.journals
        roll_back_receipts(fixture)
        for path, state in zip(journals, states, strict=True):
            inject_journal(fixture, path, state)
        readable = len(states) - states.count("absent")
        expected = None
        if readable >= 2:
            expected = 6 if "current" in states or protected else 3
        run = attempt_restore(fixture, expected, journals)
        return run["restored"]["revision"] if run["restored"] else None


def control(name, protected):
    with TemporaryDirectory() as work:
        fixture = fixture_at_six(Path(work))
        latest = checkpoint_of(fixture)
        journals = fixture.archive.journals
        roll_back_receipts(fixture)
        for path in journals:
            inject_journal(fixture, path, "older")
        earlier = checkpoint_of(fixture)
        checkpoint = latest
        if name == "older_pin_and_shared_rollback":
            checkpoint = earlier
            expected = 3
        elif name == "certified_images_missing":
            for replica in fixture.replicas:
                recovery_archive._object_path(replica, fixture.latest).unlink()
            expected = None if protected else 3
        else:
            assert name == "two_empty_journals_no_local_receipts"
            for path in configured_stores(fixture):
                path.unlink()
            for path in journals:
                path.unlink()
            for path in journals[:2]:
                with closing(connect(path)) as db:
                    recovery_journal.create_recovery_journal(db)
            expected = 6 if protected else None
        if protected:
            install_checkpoint(fixture, checkpoint)
        return attempt_restore(fixture, expected, journals)


def result():
    cases = []
    for states in product(("current", "older", "absent"), repeat=3):
        baseline = matched(states, protected=False)
        protected = matched(states, protected=True)
        cases.append({"journals": states, "stage_24": baseline, "stage_25": protected})
    baseline = Counter(row["stage_24"] for row in cases)
    protected = Counter(row["stage_25"] for row in cases)
    assert baseline == {6: 16, 3: 4, None: 7}
    assert protected == {6: 20, None: 7}

    controls = {}
    for name in ("older_pin_and_shared_rollback", "certified_images_missing",
                 "two_empty_journals_no_local_receipts"):
        controls[name] = {"stage_24": control(name, False), "stage_25": control(name, True)}
    with TemporaryDirectory() as work:
        payload, digest = checkpoint_of(fixture_at_six(Path(work)))
        storage = {"checkpoint_bytes": len(payload), "pin_bytes_binary": len(bytes.fromhex(digest)),
                   "pin_hex_characters": len(digest)}
    return {"schema": "resumecert-portable-recovery-floor-v1", "matrix": cases,
            "counts": {"stage_24": {"exact": baseline[6], "stale": baseline[3], "refused": baseline[None]},
                       "stage_25": {"exact": protected[6], "stale": protected[3], "refused": protected[None]}},
            "controls": controls, "storage": storage}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    output = json.dumps(result(), sort_keys=True, indent=2) + "\n"
    if args.check is None:
        print(output, end="")
    elif args.check.read_text() != output:
        parser.exit(1, "Portable recovery floor results differ\n")
    else:
        print("Reproduced 54 matched SQLite runs and six boundary-control runs")


if __name__ == "__main__":
    main()
