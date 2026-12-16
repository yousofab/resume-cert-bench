"""Exercise whole-directory loss, recovery windows, and atomic replacement."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from test_automatic_recovery import AutomaticCheckpointFixture
from resumecert import automatic_recovery, checkpoint_retention
from resumecert.recovery_archive import _object_path
from resumecert.witnessed_authority import StateMismatch


_REBUILD_WITH_CRASH = """
import os
from pathlib import Path
import sys
from resumecert import checkpoint_retention as r

cut, target, pin, *paths = sys.argv[1:]
heads, replicas, journals = paths[:3], paths[3:5], paths[5:]
archive = r.RetainedCheckpointArchive(tuple(heads), tuple(replicas), tuple(journals), pin)
install = r._install_archive_directory

def crash_at_commit(staged, destination):
    if cut == "after":
        install(staged, destination)
    os._exit(47)

r._install_archive_directory = crash_at_commit
archive.rebuild_checkpoint_replica(Path(target))
"""


class CheckpointReplicaRebuildTests(AutomaticCheckpointFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.enrolled()
        self.archive = checkpoint_retention.RetainedCheckpointArchive(
            self.stores, self.replicas, self.replicated.journals, self.pin_store,
        )
        self.archive.bind_checkpoint_retention()
        self.advance(4)
        self.old = self.keep_old_metadata()
        self.advance(7)
        self.first, self.second = self.replicas

    def advance(self, through):
        for revision in range(self.service.verify_current() + 1, through + 1):
            self.register(revision)
            self.assertEqual(self.archive.publish(self.service).revision, revision)

    def disconnect(self, replica):
        hidden = self.root / f"offline-{replica.name}"
        replica.rename(hidden)
        return hidden

    def recover_at(self, name):
        return self.archive.restore_latest(*self.identity, self.root / name)

    def test_rebuild_restores_cold_recovery_and_normal_publication(self):
        self.disconnect(self.first)
        with self.assertRaisesRegex(StateMismatch, "not bound"):
            self.archive.scrub_checkpoints(dry_run=False)
        result = self.archive.rebuild_checkpoint_replica(self.first)
        self.assertEqual((result.replica, result.pins, result.checkpoint_objects, result.recovery_images),
                         (self.first, 1, 4, 1))
        self.assertEqual(len(list(self.first.glob("*.sqlite3"))), 1)
        self.assertFalse(self.archive.scrub_checkpoints().defects)
        offline = self.disconnect(self.second)
        try:
            self.roll_back_metadata(self.old)
            self.assertEqual(self.recover_at("from-replacement-only").verify_current(), 7)
        finally:
            offline.rename(self.second)
        self.advance(8)
        self.assertEqual(self.pin()[0], 8)

    def test_rebuild_includes_images_between_pin_and_latest_verified_journals(self):
        pin = self.pin()
        with patch.object(automatic_recovery, "_replace_pin", side_effect=OSError("interrupted pin")):
            for revision in (8, 9):
                self.register(revision)
                with self.assertRaisesRegex(OSError, "interrupted pin"):
                    self.archive.publish(self.service)
                if revision == 8:
                    intermediate = self.keep_old_metadata()
        self.disconnect(self.second)
        result = self.archive.rebuild_checkpoint_replica(self.second)
        self.assertEqual(result.recovery_images, 3)
        self.assertEqual(self.pin(), pin)
        self.disconnect(self.first)
        self.assertEqual(self.recover_at("latest-from-replacement").verify_current(), 9)
        self.roll_back_metadata(intermediate)
        self.assertEqual(self.recover_at("middle-from-replacement").verify_current(), 8)

    def test_rebuild_refuses_corrupt_source_image_before_installing(self):
        _, protected = self.archive._read_protected(self.identity)
        anchor, _ = protected._floor[-1]
        self.disconnect(self.first)
        _object_path(self.second, anchor).write_bytes(b"bad recovery image")
        pin = self.pin()
        with self.assertRaisesRegex(StateMismatch, "no archive replica matches"):
            self.archive.rebuild_checkpoint_replica(self.first)
        self.assertEqual(self.pin(), pin)
        self.assertFalse(self.first.exists())
        self.assertFalse(tuple(self.first.parent.glob(".resumecert-rebuild-*")))

    def test_no_overwrite_when_empty_destination_appears_after_staging(self):
        self.disconnect(self.second)
        install = checkpoint_retention._install_archive_directory
        sentinel = []

        def create_destination_then_install(staged, destination):
            destination.mkdir()
            sentinel.append(destination.stat().st_ino)
            install(staged, destination)

        with patch.object(checkpoint_retention, "_install_archive_directory",
                          side_effect=create_destination_then_install):
            with self.assertRaises(FileExistsError):
                self.archive.rebuild_checkpoint_replica(self.second)
        self.assertEqual(self.second.stat().st_ino, sentinel[0])
        self.assertEqual(list(self.second.iterdir()), [])
        self.second.rmdir()
        self.assertEqual(self.archive.rebuild_checkpoint_replica(self.second).recovery_images, 1)

    def test_rebuild_requires_a_surviving_bound_domain(self):
        self.disconnect(self.first)
        self.disconnect(self.second)
        with self.assertRaisesRegex(StateMismatch, "not bound"):
            self.archive.rebuild_checkpoint_replica(self.first)
        with self.assertRaisesRegex(ValueError, "configured replica"):
            self.archive.rebuild_checkpoint_replica(self.root / "unconfigured")
        self.assertFalse(self.first.exists())

    def test_two_rebuilders_commit_only_one_directory(self):
        self.disconnect(self.second)
        with ThreadPoolExecutor(max_workers=2) as pool:
            tasks = [pool.submit(self.archive.rebuild_checkpoint_replica, self.second) for _ in range(2)]
            self.assertEqual(sum(task.exception(timeout=8) is None for task in tasks), 1)
            errors = [task.exception() for task in tasks if task.exception() is not None]
        self.assertIsInstance(errors[0], StateMismatch)
        self.assertIn("absent destination", str(errors[0]))
        self.assertFalse(self.archive.scrub_checkpoints().defects)

    def test_process_exit_on_either_side_of_directory_install(self):
        self.disconnect(self.first)
        args = [self.first, self.pin_store, *self.stores, *self.replicas, *self.replicated.journals]
        for cut in ("before", "after"):
            self.assertFalse(self.first.exists())
            proc = subprocess.run((sys.executable, "-c", _REBUILD_WITH_CRASH, cut, *map(str, args)),
                                  cwd=Path(__file__).resolve().parents[1], capture_output=True, timeout=12)
            self.assertEqual(proc.returncode, 47, proc.stderr.decode())
            self.assertEqual(self.first.exists(), cut == "after")
        self.disconnect(self.second)
        self.roll_back_metadata(self.old)
        self.assertEqual(self.recover_at("after-process-exit").verify_current(), 7)
