"""Verify pinned reachability, mixed-version reads and sweep coordination."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from threading import Event
from unittest.mock import patch
import unittest

from test_automatic_recovery import AutomaticCheckpointFixture
from resumecert import automatic_recovery, checkpoint_retention, dyadic_checkpoint
from resumecert import incremental_checkpoint, recovery_floor
from resumecert.archive_transfer import connect
from resumecert.recovery_journal import _entry_digest
from resumecert.witnessed_authority import StateMismatch


class CheckpointRetentionTests(AutomaticCheckpointFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.enrolled()
        self.archive = checkpoint_retention.RetainedCheckpointArchive(
            self.stores, self.replicas, self.replicated.journals, self.pin_store,
        )

    def advance(self, through, archive=None):
        archive = self.archive if archive is None else archive
        for revision in range(self.service.verify_current() + 1, through + 1):
            self.register(revision)
            self.assertEqual(archive.publish(self.service).revision, revision)

    def recover_at(self, name):
        return self.archive.restore_latest(*self.identity, self.root / name)

    def inventory(self):
        return {p for root in self.replicas for p in root.glob("*.checkpoint.json")}

    def test_preview_and_sweep_preserve_current_blocks_images_and_unrelated_files(self):
        self.archive.bind_checkpoint_retention()
        self.advance(4)
        old = self.keep_old_metadata()
        self.advance(7)
        images = {p for root in self.replicas for p in root.glob("*.sqlite3")}
        unrelated = self.replicas[0] / "notes.checkpoint.json"
        unrelated.write_bytes(b"leave intact")
        before = self.inventory()
        preview = self.archive.collect_checkpoints()
        self.assertEqual(self.inventory(), before)
        self.assertEqual((preview.pins, preview.live_objects, preview.removed), (1, 4, 0))
        self.assertTrue(preview.candidates)
        self.assertEqual(preview.reclaimable_bytes, sum(p.stat().st_size for p in preview.candidates))
        result = self.archive.collect_checkpoints(dry_run=False)
        self.assertEqual(result.candidates, preview.candidates)
        self.assertEqual(result.removed, len(preview.candidates))
        self.assertEqual(self.inventory(), before.difference(preview.candidates))
        self.assertTrue(all(path.is_file() for path in images))
        self.assertEqual(unrelated.read_bytes(), b"leave intact")
        self.roll_back_metadata(old)
        self.assertEqual(self.recover_at("after-gc").verify_current(), 7)
        self.assertEqual(self.archive.collect_checkpoints().candidates, ())
        self.advance(8)
        self.archive.collect_checkpoints(dry_run=False)
        self.assertEqual(self.recover_at("after-next-publish").verify_current(), 8)

    def test_preserves_history_reachable_from_a_legacy_suffix_pin(self):
        earlier = incremental_checkpoint.IncrementalCheckpointArchive(
            self.stores, self.replicas, self.replicated.journals, self.pin_store,
        )
        self.advance(7, archive=earlier)
        self.archive.bind_checkpoint_retention()
        result = self.archive.collect_checkpoints(dry_run=False)
        self.assertEqual((result.live_objects, result.removed), (4, 6))
        self.assertEqual(self.recover_at("after-legacy-gc").verify_current(), 7)

    def test_other_enrolled_identity_is_a_root_in_same_checkpoint_domain(self):
        self.archive.bind_checkpoint_retention()
        self.advance(7)
        start = recovery_floor._load_checkpoint(*self.seed)[0][0]
        second = replace(start, provider_id="secondary-provider")
        payload = recovery_floor._checkpoint_bytes(((second, _entry_digest(second, "")),))
        digest = sha256(payload).hexdigest()
        automatic_recovery._store_checkpoint(self.replicas, payload, digest)
        with self.archive._connect_pin() as db, automatic_recovery.write_transaction(db):
            automatic_recovery._replace_pin(db, (second.provider_id, second.store_id), None, (1, digest))
        result = self.archive.collect_checkpoints(dry_run=False)
        self.assertEqual((result.pins, result.live_objects), (2, 5))
        for root in self.replicas:
            self.assertTrue(automatic_recovery._checkpoint_path(root, digest).exists())
        self.assertEqual(self.recover_at("primary-gc").verify_current(), 7)

    def test_unavailable_root_stops_collection_before_removing_any_candidates(self):
        self.archive.bind_checkpoint_retention()
        self.advance(7)
        for root in self.replicas:
            automatic_recovery._checkpoint_path(root, self.pin()[1]).unlink()
        before = self.inventory()
        self.assertTrue(before)
        with self.assertRaisesRegex(StateMismatch, "no checkpoint replica"):
            self.archive.collect_checkpoints(dry_run=False)
        self.assertEqual(self.inventory(), before)

    def test_domain_rejects_unbound_collection_and_another_pin_store(self):
        with self.assertRaisesRegex(StateMismatch, "not bound"):
            self.archive.collect_checkpoints(dry_run=False)
        self.archive.bind_checkpoint_retention()
        with self.assertRaises(TypeError):
            self.archive.collect_checkpoints(dry_run=None)
        other = self.root / "other-pin.sqlite3"
        with closing(connect(other)) as db:
            automatic_recovery.create_publication_pin_store(db)
        other_archive = checkpoint_retention.RetainedCheckpointArchive(
            self.stores, self.replicas, self.replicated.journals, other,
        )
        with self.assertRaisesRegex(StateMismatch, "belongs to a different"):
            other_archive.bind_checkpoint_retention()
        with self.assertRaisesRegex(StateMismatch, "belongs to a different"):
            other_archive.collect_checkpoints(dry_run=False)

    def test_recovery_with_one_archive_missing_remains_possible(self):
        self.archive.bind_checkpoint_retention()
        self.advance(7)
        self.replicas[0].rename(self.root / "disconnected-archive")
        self.assertEqual(self.recover_at("one-replica").verify_current(), 7)
        with self.assertRaisesRegex(StateMismatch, "not bound"):
            self.archive.collect_checkpoints(dry_run=False)

    def test_partial_sweep_can_resume_without_touching_live_objects(self):
        self.archive.bind_checkpoint_retention()
        self.advance(7)
        before = self.inventory()
        unlink, removed = Path.unlink, []

        def interrupt(path):
            if removed:
                raise OSError("interrupted sweep")
            unlink(path)
            removed.append(path)

        with patch.object(Path, "unlink", interrupt):
            with self.assertRaisesRegex(OSError, "interrupted sweep"):
                self.archive.collect_checkpoints(dry_run=False)
        self.assertEqual(self.inventory(), before.difference(removed))
        self.assertEqual(self.recover_at("partial-gc").verify_current(), 7)
        self.assertTrue(self.archive.collect_checkpoints(dry_run=False).removed)
        self.assertEqual(len(self.inventory()), 8)

    def test_sweep_waits_for_publication_before_classifying_prepared_objects(self):
        self.archive.bind_checkpoint_retention()
        self.advance(4)
        self.register(5)
        prepared, resume, exclusive_requested = Event(), Event(), Event()
        store, flock = dyadic_checkpoint._store_checkpoint, checkpoint_retention.fcntl.flock

        def pause(replicas, payload, digest):
            store(replicas, payload, digest)
            if dyadic_checkpoint._read_manifest(payload) is not None:
                prepared.set()
                if not resume.wait(5):
                    raise TimeoutError("publication did not resume")

        def observe(fd, operation):
            if operation == checkpoint_retention.fcntl.LOCK_EX:
                exclusive_requested.set()
            return flock(fd, operation)

        with patch.object(dyadic_checkpoint, "_store_checkpoint", side_effect=pause), \
                patch.object(checkpoint_retention.fcntl, "flock", side_effect=observe):
            with ThreadPoolExecutor(2) as pool:
                writer = pool.submit(self.archive.publish, self.service)
                try:
                    self.assertTrue(prepared.wait(5))
                    sweep = pool.submit(self.archive.collect_checkpoints, dry_run=False)
                    self.assertTrue(exclusive_requested.wait(5))
                    self.assertFalse(sweep.done())
                    self.assertEqual(self.pin()[0], 4)
                finally:
                    resume.set()
                self.assertEqual(writer.result(timeout=5).revision, 5)
                result = sweep.result(timeout=5)
        self.assertEqual(result.live_objects, 3)
        self.assertTrue(result.removed)
        self.assertEqual(self.recover_at("after-concurrent-sweep").verify_current(), 5)
