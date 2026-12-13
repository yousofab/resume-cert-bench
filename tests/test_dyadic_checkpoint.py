"""Verify flat block references, migration and the publication boundary."""
from hashlib import sha256
import json
from unittest.mock import patch
import unittest

from test_automatic_recovery import AutomaticCheckpointFixture
from resumecert import automatic_recovery, dyadic_checkpoint, incremental_checkpoint, recovery_floor
from resumecert.witnessed_authority import StateMismatch


class DyadicCheckpointTests(AutomaticCheckpointFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.enrolled()
        self.archive = dyadic_checkpoint.DyadicCheckpointArchive(
            self.stores, self.replicas, self.replicated.journals, self.pin_store,
        )
        self.pins = {1: self.pin()[1]}

    def advance(self, through):
        for revision in range(self.service.verify_current() + 1, through + 1):
            self.register(revision)
            self.assertEqual(self.archive.publish(self.service).revision, revision)
            self.pins[revision] = self.pin()[1]

    def path(self, root, digest):
        return automatic_recovery._checkpoint_path(root, digest)

    def blocks(self):
        payload = self.path(self.replicas[0], self.pin()[1]).read_bytes()
        return dyadic_checkpoint._read_manifest(payload)

    def recover_at(self, name):
        return self.archive.restore_latest(*self.identity, self.root / name)

    def test_reads_an_existing_stage_27_suffix_then_publishes_in_new_format(self):
        previous = incremental_checkpoint.IncrementalCheckpointArchive(
            self.stores, self.replicas, self.replicated.journals, self.pin_store,
        )
        for revision in (2, 3):
            self.register(revision)
            previous.publish(self.service)
        old = self.pin()
        self.assertIsNotNone(incremental_checkpoint._read_suffix(self.path(self.replicas[0], old[1]).read_bytes()))
        self.assertEqual(self.recover_at("migrate").verify_current(), 3)
        self.assertEqual(self.archive.publish(self.service).revision, 3)
        self.assertEqual(self.pin(), old)
        self.advance(5)
        self.assertEqual([count for count, _ in self.blocks()], [4, 1])
        self.assertEqual(self.recover_at("after-migration").verify_current(), 5)

    def test_reads_only_manifest_and_binary_blocks_and_reuses_full_prefix(self):
        self.advance(14)
        previous_refs = self.blocks()
        self.advance(15)
        refs = self.blocks()
        self.assertEqual([count for count, _ in refs], [8, 4, 2, 1])
        self.assertEqual(refs[:3], previous_refs)
        self.assertEqual(refs[0][1], self.pins[8])
        with patch.object(dyadic_checkpoint, "_read_checkpoint",
                          wraps=dyadic_checkpoint._read_checkpoint) as read:
            self.assertEqual(self.recover_at("bounded").verify_current(), 15)
        self.assertEqual([call.args[1] for call in read.call_args_list],
                         [self.pin()[1], *(digest for _, digest in refs)])
        self.advance(16)
        self.assertIsNone(self.blocks())

    def test_reconstructs_from_complementary_block_copies_after_local_rollback(self):
        self.advance(4)
        old = self.keep_old_metadata()
        self.advance(7)
        refs = self.blocks()
        self.path(self.replicas[0], refs[0][1]).unlink()
        self.path(self.replicas[1], refs[1][1]).write_bytes(b"damaged")
        self.roll_back_metadata(old)
        self.assertEqual(self.recover_at("complementary-blocks").verify_current(), 7)
        self.assertEqual(self.revisions(), [7, 7, 7])

    def test_loss_of_both_copies_stops_before_touching_local_rollback_state(self):
        self.advance(4)
        old = self.keep_old_metadata()
        self.advance(7)
        digest = self.blocks()[1][1]
        for root in self.replicas:
            self.path(root, digest).unlink()
        self.roll_back_metadata(old)
        with self.assertRaisesRegex(StateMismatch, "no checkpoint replica"):
            self.recover_at("missing-block")
        self.assertFalse((self.root / "missing-block").exists())
        self.assertEqual(self.revisions(), [4, 4, 4])
        self.assertEqual(self.pin()[0], 7)

    def test_full_frontier_finalizes_after_old_unneeded_manifest_objects_disappear(self):
        self.advance(4)
        old = self.keep_old_metadata()
        self.advance(8)
        for root in self.replicas:
            retained = self.path(root, self.pins[8])
            for path in root.glob("*.checkpoint.json"):
                if path != retained:
                    path.unlink()
        self.roll_back_metadata(old)
        self.assertEqual(self.recover_at("new-full").verify_current(), 8)

    def test_retry_after_uncommitted_manifest_is_idempotent(self):
        self.advance(4)
        old = self.keep_old_metadata()
        previous = self.pin()
        self.register(5)
        with patch.object(automatic_recovery, "_replace_pin", side_effect=StateMismatch("interrupted")):
            with self.assertRaisesRegex(StateMismatch, "interrupted"):
                self.archive.publish(self.service)
        self.assertEqual(self.pin(), previous)
        candidates = [sorted(root.glob("*.checkpoint.json")) for root in self.replicas]
        self.roll_back_metadata(old)
        self.assertEqual(self.recover_at("before-retry").verify_current(), 4)
        self.assertEqual(self.archive.publish(self.service).revision, 5)
        self.assertEqual([sorted(root.glob("*.checkpoint.json")) for root in self.replicas], candidates)
        self.roll_back_metadata(old)
        self.assertEqual(self.recover_at("after-retry").verify_current(), 5)

    def test_validly_hashed_block_with_wrong_receipt_history_stops_recovery(self):
        self.advance(2)
        root = self.replicas[0]
        root_bytes = self.path(root, self.pins[2]).read_bytes()
        row = json.loads(root_bytes)["entries"][-1]
        block = recovery_floor._canonical_json(
            {"format": dyadic_checkpoint._BLOCK_FORMAT, "entries": [row]},
        )
        digest = sha256(block).hexdigest()
        automatic_recovery._store_checkpoint(self.replicas, block, digest)
        manifest = recovery_floor._canonical_json(
            {"format": dyadic_checkpoint._MANIFEST_FORMAT, "blocks": [(2, self.pins[2]), (1, digest)]},
        )
        pin = sha256(manifest).hexdigest()
        automatic_recovery._store_checkpoint(self.replicas, manifest, pin)
        with self.archive._connect_pin() as db, automatic_recovery.write_transaction(db):
            automatic_recovery._replace_pin(db, self.identity, (2, self.pins[2]), (3, pin))
        with self.assertRaisesRegex(StateMismatch, "broken receipt chain"):
            self.recover_at("invalid-block")
