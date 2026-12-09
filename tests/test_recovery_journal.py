"""Verify journal commit boundaries, local repair, and trusted enrollment."""
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from resumecert import authority_checkpoint as checkpoint, authority_redo_chain as chain
from resumecert import recovery_archive as archive, recovery_journal as journal, recovery_watermarks as redundant
from resumecert import revocable_delivery as delivery, witnessed_authority as witnessed
from resumecert.archive_transfer import connect
from resumecert.effect_delivery import Notice
from resumecert.provider_authority import ProviderAuthority, create_authority


class JournalFixture:
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.authority = ProviderAuthority(self.root / "provider.sqlite3", "primary", "fixture")
        self.witness = self.root / "witness.sqlite3"
        self.stores = tuple(self.root / f"{letter}.sqlite3" for letter in ("a", "b", "c"))
        self.replicas = (self.root / "primary-copy", self.root / "mirror-copy")
        self.external = self.root / "journal.sqlite3"
        for path in self.replicas:
            path.mkdir()
        with closing(connect(self.authority.path)) as db:
            create_authority(db, "primary", "fixture")
        with closing(connect(self.witness)) as db:
            witnessed.create_witness(db)
            chain.create_redo_chain(db)
            checkpoint.create_checkpoint_store(db)
            checkpoint.create_fallback_checkpoint_store(db)
        for path in self.stores:
            with closing(connect(path)) as db:
                archive.create_recovery_watermark(db)
        with closing(connect(self.external)) as db:
            journal.create_recovery_journal(db)
        witnessed.enroll_fresh(self.authority, self.witness)
        self.service = checkpoint.OverlappingCheckpointAuthority(self.authority, self.witness, 4)
        self.archive = journal.JournaledRecoveryArchive(self.stores, self.replicas, self.external)

    def register(self, number, service=None):
        service = self.service if service is None else service
        notice = Notice(f"operation:{number}", "inert fixture")
        with service._session(("register", notice, None)) as (db, _):
            delivery._register_in_transaction(db, notice)

    def tip(self):
        with closing(connect(self.external)) as db:
            return journal._read_tip(db, self.service._identity)[0].revision

    def revisions(self):
        result = []
        for path in self.stores:
            with closing(connect(path)) as db:
                pin = archive._read_anchor(db, self.service._identity)
            result.append(pin.revision if pin else None)
        return result

    def restore(self, name):
        return self.archive.restore_latest(*self.service._identity, self.root / name)


class JournaledRecoveryArchiveTests(JournalFixture, unittest.TestCase):
    def crash_in_publication(self, after_commit):
        script = """
import os
from pathlib import Path
import sys
from resumecert import recovery_journal as journal
from resumecert.authority_checkpoint import OverlappingCheckpointAuthority
from resumecert.provider_authority import ProviderAuthority

provider, witness, a, b, c, primary, mirror, external = map(Path, sys.argv[1:9])
append = journal._append_entry

def interrupt_append(*args):
    append(*args)
    os._exit(79)

def interrupt_repair(*args):
    os._exit(79)

if sys.argv[9] == "after":
    journal._copy_anchor = interrupt_repair
else:
    journal._append_entry = interrupt_append

service = OverlappingCheckpointAuthority(ProviderAuthority(provider, "primary", "fixture"), witness, 4)
journal.JournaledRecoveryArchive((a, b, c), (primary, mirror), external).publish(service)
"""
        paths = (self.authority.path, self.witness, *self.stores, *self.replicas, self.external)
        child = subprocess.run(
            [sys.executable, "-c", script, *map(str, paths), "after" if after_commit else "before"],
            cwd=Path(__file__).resolve().parents[1], check=False, timeout=15,
        )
        self.assertEqual(child.returncode, 79)

    def test_exit_after_journal_commit_repairs_three_older_receipts(self):
        self.register(1)
        self.archive.publish(self.service)
        self.register(2)
        self.crash_in_publication(after_commit=True)
        self.assertEqual(self.tip(), 2)
        self.assertEqual(self.revisions(), [1, 1, 1])
        self.assertEqual(self.restore("repaired").verify_current(), 2)
        self.assertEqual(self.revisions(), [2, 2, 2])

    def test_exit_before_journal_commit_leaves_previous_point(self):
        self.register(1)
        self.archive.publish(self.service)
        self.register(2)
        self.crash_in_publication(after_commit=False)
        for root in self.replicas:
            self.assertEqual(len(list(root.glob("*.sqlite3"))), 2)
        self.assertEqual(self.tip(), 1)
        self.assertEqual(self.revisions(), [1, 1, 1])
        self.assertEqual(self.restore("before-retry").verify_current(), 1)
        self.assertEqual(self.archive.publish(self.service).revision, 2)
        self.assertEqual(self.restore("after-retry").verify_current(), 2)

    def test_trusted_bootstrap_enrolls_existing_redundant_archive(self):
        self.register(1)
        old = redundant.RedundantRecoveryArchive(self.stores, self.replicas)
        pin = old.publish(self.service)
        with self.assertRaisesRegex(witnessed.StateMismatch, "trusted bootstrap"):
            self.archive.publish(self.service)
        self.assertEqual(self.archive.publish(self.service, bootstrap_anchor=pin), pin)
        self.register(2)
        self.assertEqual(self.archive.publish(self.service).revision, 2)
        with self.assertRaisesRegex(witnessed.StateMismatch, "conflicts"):
            self.archive.publish(self.service, bootstrap_anchor=pin)
        self.assertEqual(self.restore("restored").verify_current(), 2)

    def test_journal_rejects_update_delete_and_replace(self):
        self.register(1)
        self.archive.publish(self.service)
        statements = ("UPDATE recovery_history SET revision=2",
                      "DELETE FROM recovery_history",
                      "INSERT OR REPLACE INTO recovery_history SELECT * FROM recovery_history")
        with closing(connect(self.external)) as db:
            for statement in statements:
                with self.subTest(statement=statement), self.assertRaises(sqlite3.IntegrityError):
                    db.execute(statement)
        self.assertEqual(self.tip(), 1)

    def test_restore_with_no_receipts_and_continue_after_their_reprovisioning(self):
        self.register(1)
        self.archive.publish(self.service)
        for path in self.stores:
            path.unlink()
        self.authority.path.unlink()
        self.witness.unlink()
        recovered = self.restore("restored")
        self.assertEqual(recovered.verify_current(), 1)
        self.assertTrue(all(not path.exists() for path in self.stores))
        for path in self.stores:
            with closing(connect(path)) as db:
                archive.create_recovery_watermark(db)
        self.register(2, recovered)
        self.assertEqual(self.archive.publish(recovered).revision, 2)
        self.assertEqual(self.revisions(), [2, 2, 2])
        self.assertEqual(self.restore("after-new-publish").verify_current(), 2)
