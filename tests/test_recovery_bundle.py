"""Verify independent pins, output publication, and witness re-enrollment."""
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from resumecert import authority_checkpoint as checkpoint, authority_redo_chain as chain
from resumecert import recovery_bundle as archive
from resumecert import revocable_delivery as delivery, witnessed_authority as witnessed
from resumecert.archive_transfer import connect
from resumecert.effect_delivery import Notice
from resumecert.provider_authority import AuthorityUnavailable, ProviderAuthority, create_authority


class RecoveryBundleTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        provider = ProviderAuthority(self.root / "provider.sqlite3", "primary", "fixture")
        witness = self.root / "witness.sqlite3"
        with closing(connect(provider.path)) as db:
            create_authority(db, "primary", "fixture")
        with closing(connect(witness)) as db:
            witnessed.create_witness(db)
            chain.create_redo_chain(db)
            checkpoint.create_checkpoint_store(db)
            checkpoint.create_fallback_checkpoint_store(db)
        witnessed.enroll_fresh(provider, witness)
        self.service = checkpoint.OverlappingCheckpointAuthority(provider, witness, 4)
        self.bundle = self.root / "bundle.sqlite3"
        self.output = self.root / "ready"

    def register(self, service, number):
        notice = Notice(f"operation:{number}", "inert fixture")
        with service._session(("register", notice, None)) as (db, _):
            delivery._register_in_transaction(db, notice)

    def test_capture_using_previous_seal_and_resume_after_both_originals_disappear(self):
        for number in range(1, 5):
            self.register(self.service, number)
        with closing(connect(self.service.witness_path)) as db:
            db.execute("UPDATE authority_checkpoints SET image=x'00'")
        self.service.authority.path.unlink()
        anchor = archive.export_recovery_bundle(self.service, self.bundle)
        self.assertEqual(anchor.revision, 4)
        self.service.witness_path.unlink()
        recovered = archive.restore_recovery_bundle(self.bundle, anchor, self.output)
        self.assertEqual(recovered.verify_current(), 4)
        reconstructed = recovered.rebuild_into(self.root / "new-copy.sqlite3")
        self.assertEqual(reconstructed, checkpoint.CheckpointRecovery(4, 4, 0))
        for number in (5, 6):
            self.register(recovered, number)
        self.assertEqual(recovered.verify_current(), 6)
        with closing(connect(recovered.witness_path)) as db:
            self.assertEqual([row[0] for row in recovered._checkpoint_rows(db)], [6, 4])

    def test_anchor_binds_identity_revision_and_logical_digest(self):
        self.register(self.service, 1)
        anchor = archive.export_recovery_bundle(self.service, self.bundle)
        for changes in ({"provider_id": "different"}, {"store_id": "different"},
                        {"revision": 2}, {"state_digest": "0" * 64}):
            with self.subTest(changes=changes):
                with self.assertRaises(AuthorityUnavailable):
                    archive.restore_recovery_bundle(self.bundle, replace(anchor, **changes), self.output)
                self.assertFalse(self.output.exists())

    def test_wrong_byte_digest_is_rejected_before_opening_sqlite(self):
        self.register(self.service, 1)
        anchor = archive.export_recovery_bundle(self.service, self.bundle)
        self.bundle.write_bytes(b"synthetic unreadable file")
        with patch.object(ProviderAuthority, "_connect") as open_provider:
            with self.assertRaisesRegex(witnessed.StateMismatch, "bundle bytes"):
                archive.restore_recovery_bundle(self.bundle, anchor, self.output)
            open_provider.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_existing_paths_are_preserved(self):
        self.register(self.service, 1)
        anchor = archive.export_recovery_bundle(self.service, self.bundle)
        original = self.bundle.read_bytes()
        self.register(self.service, 2)
        with self.assertRaises(FileExistsError):
            archive.export_recovery_bundle(self.service, self.bundle)
        self.assertEqual(self.bundle.read_bytes(), original)
        self.output.mkdir()
        original_file = self.output / "keep.txt"
        original_file.write_text("existing output")
        with self.assertRaises(FileExistsError):
            archive.restore_recovery_bundle(self.bundle, anchor, self.output)
        self.assertEqual({x.name for x in self.output.iterdir()}, {"keep.txt"})
        self.assertEqual(original_file.read_text(), "existing output")

    def test_publication_failure_does_not_leave_part_of_the_pair(self):
        self.register(self.service, 1)
        anchor = archive.export_recovery_bundle(self.service, self.bundle)
        with patch.object(archive.os, "replace", side_effect=OSError("publication interrupted")):
            with self.assertRaisesRegex(OSError, "publication interrupted"):
                archive.restore_recovery_bundle(self.bundle, anchor, self.output)
        self.assertFalse(self.output.exists())
        recovered = archive.restore_recovery_bundle(self.bundle, anchor, self.output)
        self.assertEqual(recovered.verify_current(), 1)
        self.assertEqual({x.name for x in self.output.iterdir()}, {"provider.sqlite3", "witness.sqlite3"})
