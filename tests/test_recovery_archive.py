"""Verify replica installation, incomplete publication, and concurrent publishers."""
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
from resumecert import recovery_archive as archive
from resumecert import revocable_delivery as delivery, witnessed_authority as witnessed
from resumecert.archive_transfer import connect
from resumecert.effect_delivery import Notice
from resumecert.provider_authority import ProviderAuthority, create_authority


class ReplicatedRecoveryArchiveTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.authority = ProviderAuthority(self.root / "provider.sqlite3", "primary", "fixture")
        self.witness = self.root / "witness.sqlite3"
        self.watermark = self.root / "watermark.sqlite3"
        self.primary = self.root / "first"
        self.mirror = self.root / "second"
        self.primary.mkdir()
        self.mirror.mkdir()
        with closing(connect(self.authority.path)) as db:
            create_authority(db, "primary", "fixture")
        with closing(connect(self.witness)) as db:
            witnessed.create_witness(db)
            chain.create_redo_chain(db)
            checkpoint.create_checkpoint_store(db)
            checkpoint.create_fallback_checkpoint_store(db)
        with closing(connect(self.watermark)) as db:
            archive.create_recovery_watermark(db)
        witnessed.enroll_fresh(self.authority, self.witness)
        self.service = checkpoint.OverlappingCheckpointAuthority(self.authority, self.witness, 4)
        self.archive = archive.ReplicatedRecoveryArchive(self.watermark, (self.primary, self.mirror))

    def register(self, number):
        notice = Notice(f"operation:{number}", "inert fixture")
        with self.service._session(("register", notice, None)) as (db, _):
            delivery._register_in_transaction(db, notice)

    def verify_restore(self, name, revision):
        restored = self.archive.restore_latest("primary", "fixture", self.root / name)
        self.assertEqual(restored.verify_current(), revision)

    def test_same_revision_republish_reinstalls_missing_replica(self):
        self.register(1)
        anchor = self.archive.publish(self.service)
        lost = archive._object_path(self.primary, anchor)
        lost.unlink()
        self.assertEqual(self.archive.publish(self.service), anchor)
        self.assertEqual(lost.read_bytes(), archive._object_path(self.mirror, anchor).read_bytes())
        self.verify_restore("restored", 1)

    def test_second_replica_failure_does_not_advance_the_watermark(self):
        self.register(1)
        self.archive.publish(self.service)
        old_objects = set(self.primary.iterdir())
        self.register(2)
        offline = self.mirror.rename(self.root / "offline")
        with self.assertRaises(FileNotFoundError):
            self.archive.publish(self.service)
        self.assertEqual(len(set(self.primary.iterdir()) - old_objects), 1)
        self.verify_restore("before-retry", 1)
        offline.rename(self.mirror)
        self.assertEqual(self.archive.publish(self.service).revision, 2)
        self.verify_restore("after-retry", 2)

    def test_a_corrupt_existing_replica_is_preserved_and_the_mirror_is_read(self):
        self.register(1)
        anchor = self.archive.publish(self.service)
        damaged = archive._object_path(self.primary, anchor)
        damaged.write_bytes(b"synthetic corrupt data")
        with self.assertRaisesRegex(witnessed.StateMismatch, "bundle bytes"):
            self.archive.publish(self.service)
        self.assertEqual(damaged.read_bytes(), b"synthetic corrupt data")
        self.verify_restore("restored", 1)

    def test_exit_after_syncing_both_replicas_leaves_previous_point(self):
        self.register(1)
        self.archive.publish(self.service)
        self.register(2)
        script = """
import os
from pathlib import Path
import sys
from resumecert import recovery_archive as archive
from resumecert.authority_checkpoint import OverlappingCheckpointAuthority
from resumecert.provider_authority import ProviderAuthority

provider, witness, watermark, primary, mirror = map(Path, sys.argv[1:])
original = archive._install_replica

def interrupt_after_mirror(root, image, anchor):
    original(root, image, anchor)
    if root == mirror:
        os._exit(79)

archive._install_replica = interrupt_after_mirror
service = OverlappingCheckpointAuthority(ProviderAuthority(provider, "primary", "fixture"), witness, 4)
archive.ReplicatedRecoveryArchive(watermark, (primary, mirror)).publish(service)
"""
        paths = (self.authority.path, self.witness, self.watermark, self.primary, self.mirror)
        child = subprocess.run(
            [sys.executable, "-c", script, *map(str, paths)],
            cwd=Path(__file__).resolve().parents[1], check=False, timeout=15,
        )
        self.assertEqual(child.returncode, 79)
        for root in (self.primary, self.mirror):
            self.assertEqual(len(list(root.glob("*.sqlite3"))), 2)
        self.verify_restore("before-retry", 1)
        self.assertEqual(self.archive.publish(self.service).revision, 2)
        self.verify_restore("after-retry", 2)

    def test_delayed_publisher_cannot_replace_newer_watermark(self):
        self.register(1)
        self.archive.publish(self.service)
        self.register(2)
        prepared, resume = Event(), Event()
        original = archive._install_replica

        def pause_revision_two(root, image, anchor):
            if anchor.revision == 2 and root == self.primary:
                prepared.set()
                if not resume.wait(10):
                    raise AssertionError("late publisher was never released")
            original(root, image, anchor)

        with patch.object(archive, "_install_replica", side_effect=pause_revision_two):
            with ThreadPoolExecutor(max_workers=1) as pool:
                late = pool.submit(self.archive.publish, self.service)
                try:
                    self.assertTrue(prepared.wait(10))
                    self.register(3)
                    self.assertEqual(self.archive.publish(self.service).revision, 3)
                finally:
                    resume.set()
                with self.assertRaisesRegex(witnessed.StateMismatch, "watermark advanced"):
                    late.result(timeout=10)
        self.verify_restore("restored", 3)
