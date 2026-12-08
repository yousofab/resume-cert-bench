"""Compare redundant and independently journaled receipt recovery."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run_authority_redo_chain import local_state
from run_recovery_archive import Fixture
from run_recovery_watermarks import configured_stores, observations, provision_archive
from resumecert import recovery_archive as archive, recovery_journal as journal
from resumecert.archive_transfer import connect
from resumecert.provider_authority import AuthorityUnavailable

POLICIES = ("redundant_receipts", "independent_journal")
EXPECTED = {
    "healthy": (6, 6),
    "all_receipts_rolled_back": (3, 6),
    "all_receipts_missing": (None, 6),
    "all_receipts_empty": (None, 6),
    "all_receipts_rolled_back_and_primary_corrupt": (3, 6),
    "all_receipts_rolled_back_and_latest_images_missing": (3, None),
    "journal_unavailable": (6, None),
    "journal_link_missing": (6, None),
    "journal_rolled_back_alone": (6, None),
}


def provision_journal(first, replicas):
    local = provision_archive(first, replicas)
    journal_path = first.with_name("external-journal.sqlite3")
    with closing(connect(journal_path)) as db:
        journal.create_recovery_journal(db)
    return journal.JournaledRecoveryArchive(local.watermarks, replicas, journal_path)


def replace_with_earlier_journal(fixture):
    path = fixture.archive.journal.with_name("earlier-journal.sqlite3")
    with closing(connect(path)) as db:
        journal.create_recovery_journal(db)
        journal._append_entry(db, fixture.earlier, "")
    shutil.copyfile(path, fixture.archive.journal)


def roll_back_receipts(fixture):
    for path in configured_stores(fixture):
        shutil.copyfile(fixture.old, path)


def inject(fixture, policy, scenario):
    if scenario.startswith("all_receipts_rolled_back"):
        roll_back_receipts(fixture)
    elif scenario in ("all_receipts_missing", "all_receipts_empty"):
        for path in configured_stores(fixture):
            path.unlink()
            if scenario == "all_receipts_empty":
                with closing(connect(path)) as db:
                    archive.create_recovery_watermark(db)

    if scenario.endswith("primary_corrupt"):
        archive._object_path(fixture.replicas[0], fixture.latest).write_bytes(b"synthetic damaged bytes")
    elif scenario.endswith("images_missing"):
        for path in fixture.replicas:
            archive._object_path(path, fixture.latest).unlink()

    if policy == "independent_journal":
        if scenario == "journal_unavailable":
            fixture.archive.journal.unlink()
        elif scenario == "journal_link_missing":
            # Simulate a missing historical row in a disposable copy.
            with closing(connect(fixture.archive.journal)) as db:
                db.execute("DROP TRIGGER recovery_history_no_delete")
                db.execute("DELETE FROM recovery_history WHERE revision=3")
        elif scenario == "journal_rolled_back_alone":
            replace_with_earlier_journal(fixture)


def run_case(root, policy, scenario):
    factory = provision_journal if policy == "independent_journal" else provision_archive
    fixture = Fixture(root, "anchored_two_copies", open_archive=factory)
    inject(fixture, policy, scenario)
    before = observations(fixture)
    expected = EXPECTED[scenario][POLICIES.index(policy)]
    try:
        restored = fixture.restore()
    except AuthorityUnavailable as error:
        assert expected is None and not fixture.target.exists()
        state, failure, confirmations = None, str(error), []
    else:
        state = local_state(restored)
        assert restored.verify_current() == state["revision"] == expected
        failure = None
        confirmations = fixture.confirm(restored) if expected == 6 else []
    after = observations(fixture)
    if expected == 6:
        assert all(revision is None or revision == 6 for revision in after)
    return {"policy": policy, "scenario": scenario, "before": before, "after": after,
            "restored": state, "confirmations": confirmations, "failure": failure}


def result():
    runs = []
    for policy in POLICIES:
        for scenario in EXPECTED:
            with TemporaryDirectory() as work:
                runs.append(run_case(Path(work), policy, scenario))
    with TemporaryDirectory() as work:
        fixture = Fixture(Path(work), "anchored_two_copies", open_archive=provision_journal)
        with closing(connect(fixture.archive.journal)) as db:
            rows = db.execute("SELECT COUNT(*) FROM recovery_history").fetchone()[0]
        storage = {"journal_bytes": fixture.archive.journal.stat().st_size,
                   "journal_rows": rows, "image_copies": len(fixture.replicas)}
        roll_back_receipts(fixture)
        replace_with_earlier_journal(fixture)
        stale = fixture.restore().verify_current()
        assert stale == 3
    return {"schema": "resumecert-external-recovery-journal-v1", "runs": runs, "storage": storage,
            "complete_rollback_control": {"expected_current": 6, "restored": stale}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    output = json.dumps(result(), sort_keys=True, indent=2) + "\n"
    if args.check is None:
        print(output, end="")
    elif args.check.read_text() != output:
        parser.exit(1, "Independent recovery journal results differ\n")
    else:
        print(f"Reproduced {len(POLICIES) * len(EXPECTED)} matched runs and the complete rollback control")


if __name__ == "__main__":
    main()
