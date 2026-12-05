"""Verify concurrent publication, interruption, and continued recovery."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from resumecert import authority_checkpoint as checkpoint, authority_redo_chain as chain
from resumecert import recovery_catalog as catalog
from resumecert import revocable_delivery as delivery, witnessed_authority as witnessed
from resumecert.archive_transfer import connect
from resumecert.effect_delivery import Notice
from resumecert.provider_authority import AuthorityUnavailable, ProviderAuthority, create_authority


class RecoveryCatalogTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.authority = ProviderAuthority(self.root / "provider.sqlite3", "primary", "fixture")
        self.witness = self.root / "witness.sqlite3"
        self.path = self.root / "catalog.sqlite3"
        with closing(connect(self.authority.path)) as db:
            create_authority(db, "primary", "fixture")
        with closing(connect(self.witness)) as db:
            witnessed.create_witness(db)
            chain.create_redo_chain(db)
            checkpoint.create_checkpoint_store(db)
            checkpoint.create_fallback_checkpoint_store(db)
        with closing(connect(self.path)) as db:
            catalog.create_recovery_catalog(db)
        witnessed.enroll_fresh(self.authority, self.witness)
        self.service = checkpoint.OverlappingCheckpointAuthority(self.authority, self.witness, 4)
        self.index = catalog.RecoveryCatalog(self.path)

    def register(self, service, number):
        notice = Notice(f"operation:{number}", "inert fixture")
        with service._session(("register", notice, None)) as (db, _):
            delivery._register_in_transaction(db, notice)

    def restore(self, name):
        return self.index.restore_latest("primary", "fixture", self.root / name)

    def test_publisher_that_finishes_late_cannot_replace_a_newer_publication(self):
        self.register(self.service, 1)
        self.index.publish(self.service)
        self.register(self.service, 2)
        prepared, resume = Event(), Event()
        original = catalog._advance_bundle

        def pause_revision_two(*args):
            anchor = original(*args)
            if anchor.revision == 2:
                prepared.set()
                if not resume.wait(10):
                    raise AssertionError("late publisher was never released")
            return anchor

        with patch.object(catalog, "_advance_bundle", side_effect=pause_revision_two):
            with ThreadPoolExecutor(max_workers=1) as pool:
                late = pool.submit(self.index.publish, self.service)
                try:
                    self.assertTrue(prepared.wait(10))
                    self.register(self.service, 3)
                    self.assertEqual(self.index.publish(self.service).revision, 3)
                finally:
                    resume.set()
                with self.assertRaisesRegex(witnessed.StateMismatch, "advanced during publication"):
                    late.result(timeout=10)
        self.assertEqual(self.restore("ready").verify_current(), 3)

    def test_process_exit_before_commit_preserves_previous_complete_pair(self):
        self.register(self.service, 1)
        self.index.publish(self.service)
        self.register(self.service, 2)
        script = """
import os
from contextlib import contextmanager
from pathlib import Path
import sys
from resumecert.authority_checkpoint import OverlappingCheckpointAuthority
from resumecert.provider_authority import ProviderAuthority
from resumecert.recovery_catalog import RecoveryCatalog

provider, witness, catalog = map(Path, sys.argv[1:])
original = RecoveryCatalog._connect

def interrupt_commit(statement):
    if statement == "COMMIT":
        os._exit(79)

@contextmanager
def instrumented(self):
    with original(self) as db:
        db.set_trace_callback(interrupt_commit)
        yield db

RecoveryCatalog._connect = instrumented
archive = RecoveryCatalog(catalog)
archive.publish(OverlappingCheckpointAuthority(ProviderAuthority(provider, "primary", "fixture"), witness, 4))
"""
        child = subprocess.run(
            [sys.executable, "-c", script, str(self.authority.path), str(self.witness), str(self.path)],
            cwd=Path(__file__).resolve().parents[1], check=False, timeout=15,
        )
        self.assertEqual(child.returncode, 79)
        self.assertEqual(self.restore("before-retry").verify_current(), 1)
        self.assertEqual(self.index.publish(self.service).revision, 2)
        self.assertEqual(self.restore("after-retry").verify_current(), 2)

    def test_recovered_witness_can_continue_and_publish_to_original_catalog(self):
        self.register(self.service, 1)
        first = self.index.publish(self.service)
        self.assertEqual(self.index.publish(self.service), first)
        self.witness.unlink()
        self.authority.path.unlink()
        recovered = self.restore("first-recovery")
        self.register(recovered, 2)
        self.assertEqual(self.index.publish(recovered).revision, 2)
        self.assertEqual(self.restore("second-recovery").verify_current(), 2)

    def test_missing_catalog_and_missing_identity_never_create_recovery_paths(self):
        without_head = self.root / "not-ready"
        with self.assertRaisesRegex(witnessed.StateMismatch, "no head"):
            self.restore(without_head.name)
        self.assertFalse(without_head.exists())
        self.path.unlink()
        with self.assertRaisesRegex(AuthorityUnavailable, "independent recovery catalog unavailable"):
            self.restore(without_head.name)
        self.assertFalse(self.path.exists())
        self.assertFalse(without_head.exists())

    def test_recovery_refuses_inconsistent_image_in_catalog(self):
        self.register(self.service, 1)
        anchor = self.index.publish(self.service)
        invalid_path = self.root / "damaged.sqlite3"
        with closing(connect(invalid_path)) as db:
            catalog.create_recovery_catalog(db)
            db.execute("INSERT INTO recovery_heads VALUES (?, ?, ?, ?, ?, ?, ?)",
                       ("primary", "fixture", 1, anchor.state_digest, anchor.bundle_digest, 4, b"wrong"))
        dest = self.root / "bad-output"
        with self.assertRaisesRegex(witnessed.StateMismatch, "bundle bytes"):
            catalog.RecoveryCatalog(invalid_path).restore_latest("primary", "fixture", dest)
        self.assertFalse(dest.exists())
