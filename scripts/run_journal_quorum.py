"""Reproduce journal-copy recovery and enumerate three-copy storage faults."""
import argparse
from collections import Counter
from contextlib import closing
from itertools import product
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run_authority_redo_chain import local_state
from run_recovery_archive import Fixture
from run_recovery_journal import provision_journal, roll_back_receipts
from run_recovery_watermarks import configured_stores, observations, provision_archive
from resumecert import journal_quorum, recovery_archive, recovery_journal
from resumecert.archive_transfer import connect
from resumecert.provider_authority import AuthorityUnavailable

POLICIES = ("single_journal", "replicated_journals")
CASES = {
    "healthy": ("current", "current", "current"),
    "first_journal_missing": ("absent", "current", "current"),
    "first_journal_rolled_back": ("older", "current", "current"),
    "first_journal_broken": ("broken", "current", "current"),
    "first_journal_and_primary_image_missing": ("absent", "current", "current"),
    "two_journals_missing": ("absent", "absent", "current"),
    "two_journals_rolled_back": ("older", "older", "current"),
    "current_images_missing": ("current", "current", "current"),
    "all_journals_rolled_back_local_current": ("older", "older", "older"),
}
EXPECTED = {
    "healthy": (6, 6),
    "first_journal_missing": (None, 6),
    "first_journal_rolled_back": (3, 6),
    "first_journal_broken": (None, 6),
    "first_journal_and_primary_image_missing": (None, 6),
    "two_journals_missing": (None, None),
    "two_journals_rolled_back": (3, 6),
    "current_images_missing": (None, None),
    "all_journals_rolled_back_local_current": (None, None),
}


def provision_replicated(first, replicas):
    local = provision_archive(first, replicas)
    journals = tuple(first.with_name(f"external-journal-{i}.sqlite3") for i in range(3))
    for path in journals:
        with closing(connect(path)) as db:
            recovery_journal.create_recovery_journal(db)
    return journal_quorum.ReplicatedJournalRecoveryArchive(local.watermarks, replicas, journals)


def inject_journal(fixture, path, status):
    if status == "current":
        return
    if status in ("absent", "older"):
        path.unlink()
        if status == "older":
            with closing(connect(path)) as db:
                recovery_journal.create_recovery_journal(db)
                recovery_journal._append_entry(db, fixture.earlier, "")
    elif status == "broken":
        with closing(connect(path)) as db:
            db.execute("DROP TRIGGER recovery_history_no_delete")
            db.execute("DELETE FROM recovery_history WHERE revision=3")


def journal_revisions(fixture, paths):
    revisions = []
    for path in paths:
        if not path.exists():
            revisions.append(None)
            continue
        try:
            with closing(connect(path)) as db:
                tip, _ = recovery_journal._read_tip(db, fixture.service._identity)
        except AuthorityUnavailable:
            revisions.append("broken")
        else:
            revisions.append(tip.revision if tip else None)
    return revisions


def attempt_restore(fixture, expected, journals):
    before = {"journals": journal_revisions(fixture, journals), "local": observations(fixture)}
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
    after = {"journals": journal_revisions(fixture, journals), "local": observations(fixture)}
    if expected == 6:
        assert all(value in (6, None, "broken") for value in after["journals"])
        assert all(value in (6, None) for value in after["local"])
    if expected is None:
        assert before == after
    return {"before": before, "after": after, "restored": state,
            "confirmations": confirmations, "failure": failure}


def matched(root, policy, case):
    replicated = policy == "replicated_journals"
    factory = provision_replicated if replicated else provision_journal
    fixture = Fixture(root, "anchored_two_copies", open_archive=factory)
    journals = fixture.archive.journals if replicated else (fixture.archive.journal,)
    if case == "first_journal_and_primary_image_missing":
        for path in configured_stores(fixture):
            path.unlink()
        recovery_archive._object_path(fixture.replicas[0], fixture.latest).unlink()
    elif case not in ("healthy", "all_journals_rolled_back_local_current"):
        roll_back_receipts(fixture)
    if case == "current_images_missing":
        for replica in fixture.replicas:
            recovery_archive._object_path(replica, fixture.latest).unlink()
    for path, status in zip(journals, CASES[case]):
        inject_journal(fixture, path, status)
    expected = EXPECTED[case][POLICIES.index(policy)]
    return {"policy": policy, "case": case, **attempt_restore(fixture, expected, journals)}


def enumerate_faults():
    rows = []
    for states in product(("current", "older", "absent"), repeat=3):
        with TemporaryDirectory() as work:
            fixture = Fixture(Path(work), "anchored_two_copies", open_archive=provision_replicated)
            roll_back_receipts(fixture)
            for path, status in zip(fixture.archive.journals, states, strict=True):
                inject_journal(fixture, path, status)
            readable = len(states) - states.count("absent")
            expected = max({"current": 6, "older": 3, "absent": 0}[s] for s in states)
            run = attempt_restore(fixture, expected if readable >= 2 else None, fixture.archive.journals)
            revision = run["restored"]["revision"] if run["restored"] else None
            if states.count("current") >= 2:
                assert revision == 6
            rows.append({"journals": states, "restored": revision})
    counts = Counter({6: 0, 3: 0, None: 0})
    counts.update(row["restored"] for row in rows)
    assert counts == {6: 16, 3: 4, None: 7}
    return {"case_count": len(rows), "exact": counts[6], "stale": counts[3],
            "refused": counts[None], "cases": rows}


def result():
    runs = []
    for policy in POLICIES:
        for case in CASES:
            with TemporaryDirectory() as work:
                runs.append(matched(Path(work), policy, case))
    with TemporaryDirectory() as work:
        fixture = Fixture(Path(work), "anchored_two_copies", open_archive=provision_replicated)
        storage = {"journal_bytes": [p.stat().st_size for p in fixture.archive.journals],
                   "image_copies": len(fixture.replicas)}
    return {"schema": "resumecert-replicated-recovery-journal-v1", "runs": runs,
            "simultaneous_local_rollback_matrix": enumerate_faults(), "storage": storage}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    output = json.dumps(result(), sort_keys=True, indent=2) + "\n"
    if args.check is None:
        print(output, end="")
    elif args.check.read_text() != output:
        parser.exit(1, "Replicated recovery journal results differ\n")
    else:
        print(f"Reproduced {len(POLICIES) * len(CASES)} matched runs and 27 journal fault combinations")


if __name__ == "__main__":
    main()
