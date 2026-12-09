"""Verify read repair, inconsistent histories, and real process interruption."""
from contextlib import closing
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

from test_recovery_journal import JournalFixture
from resumecert import journal_quorum, recovery_journal
from resumecert.archive_transfer import connect
from resumecert.witnessed_authority import StateMismatch


class ReplicatedJournalFixture(JournalFixture):
    def setUp(self):
        super().setUp()
        copies = tuple(self.root / f"mirror-journal-{i}.sqlite3" for i in range(2))
        for path in copies:
            with closing(connect(path)) as db:
                recovery_journal.create_recovery_journal(db)
        self.replicated = journal_quorum.ReplicatedJournalRecoveryArchive(
            self.stores, self.replicas, (self.external, *copies),
        )

    def history(self, path):
        with closing(connect(path)) as db:
            return tuple(recovery_journal._read_entries(db, self.service._identity))

    def recover(self, name="recovered"):
        return self.replicated.restore_latest(*self.service._identity, self.root / name)


class ReplicatedJournalRecoveryTests(ReplicatedJournalFixture, unittest.TestCase):
    def test_longest_prefix_repairs_two_shorter_majority_copies(self):
        self.register(1)
        self.replicated.publish(self.service)
        backup = self.root / "older.sqlite3"
        journals = self.replicated.journals
        shutil.copyfile(journals[0], backup)
        self.register(2)
        latest = self.replicated.publish(self.service)
        full = self.history(journals[-1])
        for path in journals[:2]:
            shutil.copyfile(backup, path)
            self.assertEqual(self.history(path), full[:1])
        self.assertEqual(self.recover().verify_current(), latest.revision)
        self.assertEqual([self.history(path) for path in journals], [full] * 3)

    def test_equal_tips_with_different_valid_ancestry_stop_both_paths(self):
        self.register(1)
        self.replicated.publish(self.service)
        self.register(2)
        latest = self.replicated.publish(self.service)
        other = self.replicated.journals[-1]
        other.unlink()
        with closing(connect(other)) as db:
            recovery_journal.create_recovery_journal(db)
            recovery_journal._append_entry(db, latest, "")
        before = [self.history(path) for path in self.replicated.journals]
        self.assertEqual([rows[-1][0] for rows in before], [latest] * 3)
        with self.assertRaisesRegex(StateMismatch, "histories diverge"):
            self.recover()
        with self.assertRaisesRegex(StateMismatch, "histories diverge"):
            self.replicated.publish(self.service)
        self.assertFalse((self.root / "recovered").exists())
        self.assertEqual([self.history(path) for path in self.replicated.journals], before)

    def test_existing_stage_23_journal_seeds_two_empty_copies(self):
        for revision in (1, 2):
            self.register(revision)
            self.archive.publish(self.service)
        expected = self.history(self.external)
        self.assertEqual(self.recover().verify_current(), 2)
        self.assertEqual([self.history(p) for p in self.replicated.journals], [expected] * 3)

    def test_missing_copy_allows_recovery_and_delays_new_publication(self):
        self.register(1)
        self.replicated.publish(self.service)
        missing = self.replicated.journals[0]
        missing.unlink()
        self.register(2)
        with self.assertRaisesRegex(StateMismatch, "requires 3 valid recovery journals"):
            self.replicated.publish(self.service)
        self.assertEqual(self.recover().verify_current(), 1)
        self.assertFalse(missing.exists())
        with closing(connect(missing)) as db:
            recovery_journal.create_recovery_journal(db)
        self.assertEqual(self.replicated.publish(self.service).revision, 2)
        self.assertEqual(self.recover("after-reprovision").verify_current(), 2)

    def test_hardlinked_copy_cannot_count_as_distinct_member(self):
        self.register(1)
        self.replicated.publish(self.service)
        first, second, third = self.replicated.journals
        second.unlink()
        third.unlink()
        second.hardlink_to(first)
        with self.assertRaisesRegex(ValueError, "distinct files"):
            self.recover()

    def interrupt(self, boundary):
        script = """
from contextlib import contextmanager
import os
from pathlib import Path
import sys

from resumecert import journal_quorum
from resumecert.authority_checkpoint import OverlappingCheckpointAuthority
from resumecert.provider_authority import ProviderAuthority

provider, witness, a, b, c, primary, mirror, *journals = map(Path, sys.argv[1:11])
boundary = sys.argv[11]
write = journal_quorum.write_transaction

@contextmanager
def interrupt(db):
    with write(db):
        yield
        if boundary == "before":
            os._exit(79)
    os._exit(79)

journal_quorum.write_transaction = interrupt
service = OverlappingCheckpointAuthority(ProviderAuthority(provider, "primary", "fixture"), witness, 4)
journal_quorum.ReplicatedJournalRecoveryArchive((a, b, c), (primary, mirror), tuple(journals)).publish(service)
"""
        paths = (self.authority.path, self.witness, *self.stores, *self.replicas,
                 *self.replicated.journals)
        child = subprocess.run(
            [sys.executable, "-c", script, *map(str, paths), boundary],
            cwd=Path(__file__).resolve().parents[1], check=False, timeout=15,
        )
        self.assertEqual(child.returncode, 79)

    def test_exit_before_first_journal_commit_keeps_previous_publication(self):
        self.register(1)
        self.replicated.publish(self.service)
        self.register(2)
        self.interrupt("before")
        for root in self.replicas:
            self.assertEqual(len(list(root.glob("*.sqlite3"))), 2)
        self.assertEqual([self.history(p)[-1][0].revision for p in self.replicated.journals], [1, 1, 1])
        self.assertEqual(self.revisions(), [1, 1, 1])
        self.assertEqual(self.recover().verify_current(), 1)

    def test_exit_after_first_journal_commit_promotes_exact_verified_image(self):
        self.register(1)
        self.replicated.publish(self.service)
        self.register(2)
        self.interrupt("after")
        first, second, newest = self.replicated.journals
        self.assertEqual([self.history(p)[-1][0].revision for p in (first, second, newest)], [1, 1, 2])
        self.assertEqual(self.revisions(), [1, 1, 1])
        second.unlink()
        self.assertEqual(self.recover().verify_current(), 2)
        self.assertEqual(self.history(first), self.history(newest))
        self.assertTrue(not second.exists())
        self.assertEqual(self.revisions(), [2, 2, 2])
