"""Verify that a separately pinned checkpoint cannot silently lose its floor."""
from contextlib import closing
from hashlib import sha256
import shutil
import unittest

from test_journal_quorum import ReplicatedJournalFixture
from resumecert import recovery_archive, recovery_floor, recovery_journal
from resumecert.archive_transfer import connect
from resumecert.witnessed_authority import StateMismatch


class CheckpointedJournalRecoveryTests(ReplicatedJournalFixture, unittest.TestCase):
    def publish(self, revision):
        self.register(revision)
        return self.replicated.publish(self.service)

    def export(self):
        return recovery_floor.export_recovery_checkpoint(self.replicated, *self.service._identity)

    def protected(self, checkpoint, pin):
        return recovery_floor.CheckpointedJournalRecoveryArchive(
            self.stores, self.replicas, self.replicated.journals, checkpoint, pin,
        )

    def snapshot_receipts(self):
        snapshot = self.root / "receipt-backup.sqlite3"
        shutil.copyfile(self.stores[0], snapshot)
        return snapshot

    def snapshot_journal(self):
        snapshot = self.root / "journal-backup.sqlite3"
        shutil.copyfile(self.replicated.journals[0], snapshot)
        return snapshot

    def test_pinned_history_repairs_correlated_rollback_with_one_missing_journal(self):
        self.publish(1)
        journal_backup = self.snapshot_journal()
        receipt_backup = self.snapshot_receipts()
        self.publish(2)
        expected = self.history(self.replicated.journals[0])
        protected = self.protected(*self.export())
        first, second, missing = self.replicated.journals
        missing.unlink()
        for path in (first, second):
            shutil.copyfile(journal_backup, path)
        for path in self.stores:
            shutil.copyfile(receipt_backup, path)
        self.assertEqual(self.recover().verify_current(), 1)
        restored = protected.restore_latest(*self.service._identity, self.root / "checkpoint-restored")
        self.assertEqual(restored.verify_current(), 2)
        self.assertEqual([self.history(first), self.history(second)], [expected, expected])
        self.assertEqual(self.revisions(), [2, 2, 2])
        self.assertFalse(missing.exists())

    def test_old_checkpoint_still_allows_a_verified_extension(self):
        self.publish(1)
        protected = self.protected(*self.export())
        self.publish(2)
        restored = protected.restore_latest(*self.service._identity, self.root / "newer")
        self.assertEqual(restored.verify_current(), 2)
        self.assertEqual(
            recovery_floor.export_recovery_checkpoint(protected, *self.service._identity), self.export(),
        )

    def test_publish_extends_the_pinned_chain_even_after_all_journals_roll_back(self):
        self.publish(1)
        backup = self.snapshot_journal()
        self.publish(2)
        protected = self.protected(*self.export())
        for path in self.replicated.journals:
            shutil.copyfile(backup, path)
        self.register(3)
        self.assertEqual(protected.publish(self.service).revision, 3)
        for path in self.replicated.journals:
            self.assertEqual([anchor.revision for anchor, _ in self.history(path)], [1, 2, 3])

    def test_checkpoint_does_not_override_an_incompatible_journal(self):
        self.publish(1)
        latest = self.publish(2)
        protected = self.protected(*self.export())
        other = self.replicated.journals[0]
        other.unlink()
        with closing(connect(other)) as db:
            recovery_journal.create_recovery_journal(db)
            recovery_journal._append_entry(db, latest, "")
        before = [self.history(path) for path in self.replicated.journals]
        destination = self.root / "divergent"
        with self.assertRaisesRegex(StateMismatch, "histories diverge"):
            protected.restore_latest(*self.service._identity, destination)
        self.assertFalse(destination.exists())
        self.assertEqual([self.history(path) for path in self.replicated.journals], before)

    def test_changed_bytes_wrong_pin_invalid_format_and_identity_refuse(self):
        self.publish(1)
        payload, pin = self.export()
        with self.assertRaisesRegex(StateMismatch, "independent pin"):
            self.protected(payload + b"\n", pin)
        with self.assertRaisesRegex(StateMismatch, "independent pin"):
            self.protected(payload, "0" * 64)
        malformed = b'{"entries":[]}'
        with self.assertRaisesRegex(StateMismatch, "checkpoint format"):
            self.protected(malformed, sha256(malformed).hexdigest())
        with self.assertRaisesRegex(StateMismatch, "different authority"):
            self.protected(payload, pin).restore_latest("other", "fixture", self.root / "wrong")
        self.assertFalse((self.root / "wrong").exists())

    def test_export_requires_all_journals_to_match_and_a_verified_image(self):
        self.publish(1)
        backup = self.snapshot_journal()
        latest = self.publish(2)
        path = self.replicated.journals[0]
        shutil.copyfile(backup, path)
        with self.assertRaisesRegex(StateMismatch, "matching history"):
            self.export()
        shutil.copyfile(self.replicated.journals[1], path)
        for root in self.replicas:
            recovery_archive._object_path(root, latest).unlink()
        with self.assertRaisesRegex(StateMismatch, "no archive replica matches"):
            self.export()

    def test_new_floor_blocks_fallback_when_both_certified_images_are_lost(self):
        self.publish(1)
        journal_backup = self.snapshot_journal()
        receipt_backup = self.snapshot_receipts()
        latest = self.publish(2)
        protected = self.protected(*self.export())
        for path in self.replicated.journals:
            shutil.copyfile(journal_backup, path)
        for path in self.stores:
            shutil.copyfile(receipt_backup, path)
        for root in self.replicas:
            recovery_archive._object_path(root, latest).unlink()
        with self.assertRaisesRegex(StateMismatch, "no archive replica matches"):
            protected.restore_latest(*self.service._identity, self.root / "no-image")
        self.assertFalse((self.root / "no-image").exists())
        self.assertEqual(self.revisions(), [1, 1, 1])
        self.assertEqual([self.history(p)[-1][0].revision for p in self.replicated.journals], [1, 1, 1])
