"""Verify checkpoint rollover, migration, and recovery across complementary replicas."""
from hashlib import sha256
import json
from unittest.mock import patch
import unittest

from test_automatic_recovery import AutomaticCheckpointFixture
from resumecert import automatic_recovery, incremental_checkpoint, recovery_floor
from resumecert.witnessed_authority import StateMismatch


class IncrementalCheckpointTests(AutomaticCheckpointFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.enrolled()
        self.incremental = incremental_checkpoint.IncrementalCheckpointArchive(
            self.stores, self.replicas, self.replicated.journals, self.pin_store,
        )
        self.pins = {1: self.pin()[1]}

    def advance(self, through):
        for revision in range(self.service.verify_current() + 1, through + 1):
            self.register(revision)
            self.assertEqual(self.incremental.publish(self.service).revision, revision)
            self.pins[revision] = self.pin()[1]

    def object_path(self, root, revision):
        return automatic_recovery._checkpoint_path(root, self.pins[revision])

    def restore(self, name):
        return self.incremental.restore_latest(*self.identity, self.root / name)

    def test_existing_full_pin_is_used_and_retry_does_not_add_an_object(self):
        self.register(2)
        self.automatic.publish(self.service)
        previous = self.pin()
        self.assertEqual(self.restore("migrated").verify_current(), 2)
        self.advance(3)
        current = self.pin()
        for root in self.replicas:
            data = json.loads(self.object_path(root, 3).read_bytes())
            self.assertEqual(data["format"], incremental_checkpoint._DELTA_FORMAT)
            self.assertEqual(data["parent"], previous[1])
            self.assertEqual([row["anchor"]["revision"] for row in data["entries"]], [3])
        self.assertEqual(self.incremental.publish(self.service).revision, 3)
        self.assertEqual(self.pin(), current)
        self.assertEqual([len(list(root.glob("*.checkpoint.json"))) for root in self.replicas], [3, 3])

    def test_recovery_can_read_consecutive_objects_from_different_archives(self):
        self.advance(4)
        old = self.keep_old_metadata()
        self.advance(7)
        self.object_path(self.replicas[0], 5).write_bytes(b"damaged")
        self.object_path(self.replicas[1], 6).unlink()
        self.roll_back_metadata(old)
        self.assertEqual(self.restore("complementary-paths").verify_current(), 7)
        self.assertEqual(self.revisions(), [7, 7, 7])
        for path in self.replicated.journals:
            self.assertEqual([anchor.revision for anchor, _ in self.history(path)], list(range(1, 8)))

    def test_missing_link_in_both_archives_stops_before_repairing_old_state(self):
        self.advance(4)
        old = self.keep_old_metadata()
        self.advance(7)
        for root in self.replicas:
            self.object_path(root, 5).unlink()
        self.roll_back_metadata(old)
        with self.assertRaisesRegex(StateMismatch, "no checkpoint replica"):
            self.restore("missing-link")
        self.assertFalse((self.root / "missing-link").exists())
        self.assertEqual(self.pin()[0], 7)
        self.assertEqual(self.revisions(), [4, 4, 4])

    def test_geometric_full_checkpoint_has_no_dependency_on_older_objects(self):
        self.advance(4)
        old = self.keep_old_metadata()
        self.advance(9)
        for root in self.replicas:
            full = json.loads(self.object_path(root, 8).read_bytes())
            self.assertEqual(full["format"], recovery_floor._FORMAT)
            self.assertEqual(len(full["entries"]), 8)
            for revision in range(1, 8):
                self.object_path(root, revision).unlink()
        self.roll_back_metadata(old)
        self.assertEqual(self.restore("after-full-checkpoint").verify_current(), 9)

    def test_new_suffix_requires_two_intact_ancestries_before_acknowledgement(self):
        self.advance(5)
        expected = self.pin()
        self.object_path(self.replicas[0], 4).unlink()
        self.register(6)
        with self.assertRaisesRegex(StateMismatch, "no checkpoint replica"):
            self.incremental.publish(self.service)
        self.assertEqual(self.pin(), expected)
        self.assertEqual(self.restore("one-ancestry-left").verify_current(), 6)

    def test_failed_pin_commit_keeps_prior_floor_and_retry_adopts_durable_suffix(self):
        self.advance(2)
        old = self.keep_old_metadata()
        previous = self.pin()
        self.register(3)
        with patch.object(automatic_recovery, "_replace_pin", side_effect=StateMismatch("interrupted")):
            with self.assertRaisesRegex(StateMismatch, "interrupted"):
                self.incremental.publish(self.service)
        self.assertEqual(self.pin(), previous)
        self.assertEqual([len(list(root.glob("*.checkpoint.json"))) for root in self.replicas], [3, 3])
        self.roll_back_metadata(old)
        self.assertEqual(self.restore("before-retry").verify_current(), 2)
        self.assertEqual(self.incremental.publish(self.service).revision, 3)
        self.roll_back_metadata(old)
        self.assertEqual(self.restore("after-retry").verify_current(), 3)

    def test_suffix_payload_must_extend_the_authenticated_parent_history(self):
        self.advance(2)
        root = self.replicas[0]
        previous, digest = self.pin()
        entry = json.loads(self.object_path(root, previous).read_bytes())["entries"][-1]
        payload = recovery_floor._canonical_json(
            {"format": incremental_checkpoint._DELTA_FORMAT, "parent": digest, "entries": [entry]},
        )
        invalid = sha256(payload).hexdigest()
        automatic_recovery._store_checkpoint(self.replicas, payload, invalid)
        with self.incremental._connect_pin() as db, automatic_recovery.write_transaction(db):
            automatic_recovery._replace_pin(db, self.identity, (previous, digest), (3, invalid))
        with self.assertRaisesRegex(StateMismatch, "broken receipt chain"):
            self.restore("invalid-suffix")
