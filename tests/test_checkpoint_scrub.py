"""Verify replica inspection and digest-checked repair of pinned checkpoints."""
from unittest.mock import patch
import unittest

from test_automatic_recovery import AutomaticCheckpointFixture
from resumecert import automatic_recovery, checkpoint_retention, dyadic_checkpoint, incremental_checkpoint
from resumecert.witnessed_authority import StateMismatch


class CheckpointScrubTests(AutomaticCheckpointFixture, unittest.TestCase):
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
        self.archive.collect_checkpoints(dry_run=False)
        self.first, self.second = self.replicas
        self.head = self.pin()[1]
        payload = self.path(self.first, self.head).read_bytes()
        self.blocks = [digest for _, digest in dyadic_checkpoint._read_manifest(payload)]

    def advance(self, through):
        for revision in range(self.service.verify_current() + 1, through + 1):
            self.register(revision)
            self.assertEqual(self.archive.publish(self.service).revision, revision)

    def path(self, root, digest):
        return automatic_recovery._checkpoint_path(root, digest)

    def complementary_faults(self):
        corrupt, missing = self.path(self.first, self.blocks[0]), self.path(self.second, self.blocks[1])
        correct = {path: path.read_bytes() for path in (corrupt, missing)}
        corrupt.write_bytes(b"damaged checkpoint")
        missing.unlink()
        return corrupt, missing, correct

    def recover_at(self, name):
        return self.archive.restore_latest(*self.identity, self.root / name)

    def test_preview_identifies_corruption_and_loss_without_writing(self):
        corrupt, missing, _ = self.complementary_faults()
        preview = self.archive.scrub_checkpoints()
        self.assertEqual((preview.pins, preview.live_objects, preview.repaired, preview.repaired_bytes),
                         (1, 4, 0, 0))
        self.assertEqual({d.path: d.reason for d in preview.defects}, {corrupt: "corrupt", missing: "missing"})
        self.assertFalse(missing.exists())
        self.assertEqual(corrupt.read_bytes(), b"damaged checkpoint")
        with self.assertRaises(TypeError):
            self.archive.scrub_checkpoints(dry_run=None)

    def test_repair_restores_both_independent_recovery_paths_after_rollback(self):
        _, _, correct = self.complementary_faults()
        head = self.pin()
        result = self.archive.scrub_checkpoints(dry_run=False)
        self.assertEqual(result.repaired, 2)
        self.assertEqual(result.repaired_bytes, sum(map(len, correct.values())))
        self.assertEqual(self.pin(), head)
        for path, content in correct.items():
            self.assertEqual(path.read_bytes(), content)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.archive.scrub_checkpoints(dry_run=False).repaired, 0)
        for i, offline in enumerate(self.replicas):
            hidden = offline.with_name("disconnected")
            offline.rename(hidden)
            try:
                self.roll_back_metadata(self.old)
                self.assertEqual(self.recover_at(f"single-{i}").verify_current(), 7)
            finally:
                hidden.rename(offline)

    def test_unrecoverable_later_object_stops_before_writing_repairable_copies(self):
        damaged = self.path(self.first, self.blocks[0])
        damaged.write_bytes(b"damaged")
        for root in self.replicas:
            self.path(root, self.blocks[-1]).unlink()
        pin = self.pin()
        with self.assertRaisesRegex(StateMismatch, "no verified checkpoint replica"):
            self.archive.scrub_checkpoints(dry_run=False)
        self.assertEqual(damaged.read_bytes(), b"damaged")
        self.assertEqual(self.pin(), pin)

    def test_interrupted_repair_retries_without_losing_verified_sources(self):
        self.complementary_faults()
        replace = checkpoint_retention.os.replace
        attempts = 0

        def interrupt(source, path):
            nonlocal attempts
            attempts += 1
            if attempts == 2:
                raise OSError("interrupted repair")
            replace(source, path)

        with patch.object(checkpoint_retention.os, "replace", side_effect=interrupt):
            with self.assertRaisesRegex(OSError, "interrupted repair"):
                self.archive.scrub_checkpoints(dry_run=False)
        self.assertEqual(self.recover_at("partial").verify_current(), 7)
        self.assertEqual(self.archive.scrub_checkpoints(dry_run=False).repaired, 1)
        self.assertEqual(self.archive.scrub_checkpoints().defects, ())

    def test_digest_mismatch_of_staged_copy_stops_before_replacing_target(self):
        damaged = self.path(self.first, self.blocks[0])
        damaged.write_bytes(b"damaged")
        with patch.object(checkpoint_retention, "_sha256", return_value="0" * 64):
            with self.assertRaisesRegex(StateMismatch, "staged checkpoint repair"):
                self.archive.scrub_checkpoints(dry_run=False)
        self.assertEqual(damaged.read_bytes(), b"damaged")
        self.assertEqual(self.archive.scrub_checkpoints(dry_run=False).repaired, 1)

    def test_non_regular_replica_is_not_replaced_or_followed(self):
        checkpoint = self.path(self.first, self.blocks[0])
        checkpoint.unlink()
        unrelated = self.root / "unrelated"
        unrelated.write_bytes(b"original")
        checkpoint.symlink_to(unrelated)
        with self.assertRaisesRegex(StateMismatch, "not a regular file"):
            self.archive.scrub_checkpoints(dry_run=False)
        self.assertTrue(checkpoint.is_symlink())
        self.assertEqual(unrelated.read_bytes(), b"original")

    def test_scrub_repairs_an_ancestor_of_a_legacy_suffix_pin(self):
        legacy = incremental_checkpoint.IncrementalCheckpointArchive(
            self.stores, self.replicas, self.replicated.journals, self.pin_store,
        )
        self.advance(8)
        ancestor = self.pin()[1]
        self.register(9)
        legacy.publish(self.service)
        damaged = self.path(self.first, ancestor)
        expected = damaged.read_bytes()
        damaged.write_bytes(b"damaged legacy ancestor")
        self.assertEqual(self.archive.scrub_checkpoints(dry_run=False).repaired, 1)
        self.assertEqual(damaged.read_bytes(), expected)
        self.assertEqual(self.recover_at("legacy-scrub").verify_current(), 9)
