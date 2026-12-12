"""Verify the publication pin, controlled crashes, and concurrent publication."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from threading import Event
import unittest
from unittest.mock import patch

from test_journal_quorum import ReplicatedJournalFixture
from resumecert import automatic_recovery as automatic, recovery_floor
from resumecert.archive_transfer import connect
from resumecert.provider_authority import AuthorityUnavailable
from resumecert.witnessed_authority import StateMismatch


class AutomaticCheckpointFixture(ReplicatedJournalFixture):
    def setUp(self):
        super().setUp()
        self.pin_store = self.root / "pin.sqlite3"
        with closing(connect(self.pin_store)) as db:
            automatic.create_publication_pin_store(db)
        self.automatic = automatic.AutomaticCheckpointArchive(
            self.stores, self.replicas, self.replicated.journals, self.pin_store,
        )
        self.identity = self.service._identity
        self.register(1)
        self.replicated.publish(self.service)
        self.seed = recovery_floor.export_recovery_checkpoint(self.replicated, *self.identity)

    def pin(self):
        with closing(connect(self.pin_store)) as db:
            return automatic._read_pin(db, self.identity)

    def enrolled(self):
        self.automatic.enroll(*self.identity, *self.seed)
        self.assertEqual(self.pin(), (1, self.seed[1]))

    def restore_auto(self, name):
        return self.automatic.restore_latest(*self.identity, self.root / name)

    def keep_old_metadata(self):
        old_journal, old_receipt = self.root / "old-journal.sqlite3", self.root / "old-receipt.sqlite3"
        shutil.copyfile(self.replicated.journals[0], old_journal)
        shutil.copyfile(self.stores[0], old_receipt)
        return old_journal, old_receipt

    def roll_back_metadata(self, snapshots):
        old_journal, old_receipt = snapshots
        for path in self.replicated.journals:
            shutil.copyfile(old_journal, path)
        for path in self.stores:
            shutil.copyfile(old_receipt, path)


class AutomaticCheckpointTests(AutomaticCheckpointFixture, unittest.TestCase):
    def test_requires_trusted_enrollment_and_retries_idempotently(self):
        with self.assertRaisesRegex(StateMismatch, "requires trusted enrollment"):
            self.automatic.publish(self.service)
        with self.assertRaisesRegex(StateMismatch, "independent pin"):
            self.automatic.enroll(*self.identity, self.seed[0], "0" * 64)
        self.enrolled()
        self.enrolled()
        self.register(2)
        first = self.automatic.publish(self.service)
        pin = self.pin()
        self.assertEqual(first.revision, pin[0])
        self.assertEqual(self.automatic.publish(self.service), first)
        self.assertEqual(self.pin(), pin)
        with self.assertRaisesRegex(StateMismatch, "already enrolled"):
            self.automatic.enroll(*self.identity, *self.seed)

    def test_corrupted_checkpoint_uses_mirror_and_two_missing_refuse(self):
        self.enrolled()
        snapshots = self.keep_old_metadata()
        self.register(2)
        self.automatic.publish(self.service)
        digest = self.pin()[1]
        first, second = [automatic._checkpoint_path(root, digest) for root in self.replicas]
        first.write_bytes(b"damaged checkpoint")
        self.roll_back_metadata(snapshots)
        self.assertEqual(self.restore_auto("mirror").verify_current(), 2)
        second.unlink()
        with self.assertRaisesRegex(StateMismatch, "no checkpoint replica"):
            self.restore_auto("both-unusable")
        self.assertFalse((self.root / "both-unusable").exists())

    def test_missing_independent_pin_prevents_publication_and_recovery(self):
        self.enrolled()
        self.pin_store.unlink()
        self.register(2)
        with self.assertRaisesRegex(AuthorityUnavailable, "publication pin store unavailable"):
            self.automatic.publish(self.service)
        with self.assertRaisesRegex(AuthorityUnavailable, "publication pin store unavailable"):
            self.restore_auto("without-pin")
        self.assertEqual(self.revisions(), [1, 1, 1])
        self.assertFalse(self.pin_store.exists())

    def test_register_rejects_replacing_or_lowering_the_pin(self):
        self.enrolled()
        statements = ("DELETE FROM publication_pins",
                      "UPDATE publication_pins SET digest='other'",
                      "INSERT OR REPLACE INTO publication_pins SELECT * FROM publication_pins")
        with closing(connect(self.pin_store)) as db:
            for statement in statements:
                with self.subTest(statement=statement), self.assertRaises(sqlite3.IntegrityError):
                    db.execute(statement)
        self.assertEqual(self.pin(), (1, self.seed[1]))

    def test_stalled_writer_cannot_replace_the_newer_pinned_checkpoint(self):
        self.enrolled()
        self.register(2)
        pending, release = Event(), Event()
        store = automatic._store_checkpoint

        def pause_before_commit(replicas, payload, digest):
            store(replicas, payload, digest)
            history = recovery_floor._load_checkpoint(payload, digest)
            if history[-1][0].revision == 2:
                pending.set()
                if not release.wait(5):
                    raise TimeoutError("publication did not resume")

        with patch.object(automatic, "_store_checkpoint", side_effect=pause_before_commit):
            with ThreadPoolExecutor(1) as pool:
                first = pool.submit(self.automatic.publish, self.service)
                try:
                    self.assertTrue(pending.wait(5))
                    self.assertEqual(self.pin()[0], 1)
                    self.register(3)
                    self.assertEqual(self.automatic.publish(self.service).revision, 3)
                finally:
                    release.set()
                with self.assertRaisesRegex(StateMismatch, "publication pin changed"):
                    first.result(timeout=5)
        self.assertEqual(self.pin()[0], 3)
        self.assertEqual(self.automatic.publish(self.service).revision, 3)
        self.assertEqual(self.restore_auto("after-race").verify_current(), 3)

    def interrupt(self, boundary):
        script = """
from contextlib import contextmanager
import os
from pathlib import Path
import sys

from resumecert import automatic_recovery as automatic
from resumecert.authority_checkpoint import OverlappingCheckpointAuthority
from resumecert.provider_authority import ProviderAuthority

provider, witness, a, b, c, primary, mirror, j1, j2, j3, pin = map(Path, sys.argv[1:12])
boundary = sys.argv[12]
transaction = automatic.write_transaction

@contextmanager
def interrupt(db):
    with transaction(db):
        yield
        if boundary == "before":
            os._exit(79)
    os._exit(79)

automatic.write_transaction = interrupt
service = OverlappingCheckpointAuthority(ProviderAuthority(provider, "primary", "fixture"), witness, 4)
automatic.AutomaticCheckpointArchive((a, b, c), (primary, mirror), (j1, j2, j3), pin).publish(service)
"""
        paths = (self.authority.path, self.witness, *self.stores, *self.replicas,
                 *self.replicated.journals, self.pin_store)
        child = subprocess.run(
            [sys.executable, "-c", script, *map(str, paths), boundary],
            cwd=Path(__file__).resolve().parents[1], check=False, timeout=15,
        )
        self.assertEqual(child.returncode, 79)
        self.assertEqual(self.revisions(), [2, 2, 2])
        for root in self.replicas:
            self.assertEqual(len(list(root.glob("*.checkpoint.json"))), 2)
            self.assertEqual(len(list(root.glob("*.sqlite3"))), 2)

    def test_process_exit_before_pin_commit_leaves_previous_floor(self):
        self.enrolled()
        snapshots = self.keep_old_metadata()
        self.register(2)
        self.interrupt("before")
        self.assertEqual(self.pin()[0], 1)
        self.assertEqual(self.restore_auto("locally-visible").verify_current(), 2)
        self.roll_back_metadata(snapshots)
        self.assertEqual(self.restore_auto("before").verify_current(), 1)
        self.assertEqual(self.automatic.publish(self.service).revision, 2)
        self.assertEqual(self.pin()[0], 2)

    def test_process_exit_after_pin_commit_keeps_new_floor_despite_joint_rollback(self):
        self.enrolled()
        snapshots = self.keep_old_metadata()
        self.register(2)
        self.interrupt("after")
        self.assertEqual(self.pin()[0], 2)
        self.roll_back_metadata(snapshots)
        self.assertEqual(self.restore_auto("after").verify_current(), 2)
        self.assertEqual(self.revisions(), [2, 2, 2])
