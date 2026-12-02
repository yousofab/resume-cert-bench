"""Exercise overlap coverage, witness atomicity, and publication failures."""
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from resumecert import authority_checkpoint as checkpoint, authority_redo_chain as chain
from resumecert import revocable_delivery as delivery, witnessed_authority as witnessed
from resumecert.archive_transfer import connect
from resumecert.effect_delivery import Notice
from resumecert.provider_authority import ProviderAuthority, create_authority


class OverlappingCheckpointTests(unittest.TestCase):
    def provision(self, root, capacity):
        authority = ProviderAuthority(root / "provider.sqlite3", "primary", "fixture")
        witness = root / "witness.sqlite3"
        with closing(connect(authority.path)) as db:
            create_authority(db, "primary", "fixture")
        with closing(connect(witness)) as db:
            witnessed.create_witness(db)
            chain.create_redo_chain(db)
            checkpoint.create_checkpoint_store(db)
            checkpoint.create_fallback_checkpoint_store(db)
        witnessed.enroll_fresh(authority, witness)
        return checkpoint.OverlappingCheckpointAuthority(authority, witness, capacity)

    def register(self, service, number):
        notice = Notice(f"operation:{number}", "inert test document")
        with service._session(("register", notice, None)) as (db, _):
            delivery._register_in_transaction(db, notice)

    def test_exact_fallback_at_each_head_after_warmup_for_capacities_one_to_eight(self):
        for capacity in range(1, 9):
            with self.subTest(capacity=capacity), TemporaryDirectory() as work:
                root = Path(work)
                service = self.provision(root, capacity)
                interval = (capacity + 1) // 2
                target = root / "recovered.sqlite3"
                replay_counts = []
                for revision in range(1, 3 * interval + 1):
                    self.register(service, revision)
                    if revision <= interval:
                        continue
                    with closing(connect(service.witness_path)) as db:
                        (saved,) = db.execute("SELECT image FROM authority_checkpoints").fetchone()
                        db.execute("UPDATE authority_checkpoints SET image=x'00'")
                    outcome = service.rebuild_into(target)
                    self.assertEqual(outcome.revision, revision)
                    self.assertEqual(outcome.replayed, revision - outcome.checkpoint_revision)
                    self.assertLessEqual(outcome.replayed, capacity)
                    replay_counts.append(outcome.replayed)
                    rebuilt = witnessed.WitnessedAuthority(
                        ProviderAuthority(target, "primary", "fixture"), service.witness_path)
                    self.assertEqual(rebuilt.verify_current(), revision)
                    target.unlink()
                    with closing(connect(service.witness_path)) as db:
                        db.execute("UPDATE authority_checkpoints SET image=?", (saved,))
                self.assertEqual(max(replay_counts), 2 * interval - 1)

    def test_failed_rotation_keeps_both_old_seals_and_entire_redo_window(self):
        with TemporaryDirectory() as work:
            service = self.provision(Path(work), 4)
            for revision in range(1, 5):
                self.register(service, revision)
            with closing(connect(service.witness_path)) as db:
                db.execute("""
                    CREATE TRIGGER reject_new_seal BEFORE UPDATE ON authority_checkpoints
                    BEGIN SELECT RAISE(ABORT, 'rotation refused'); END
                """)
                old_slots = service._checkpoint_rows(db)
            with self.assertRaisesRegex(sqlite3.IntegrityError, "rotation refused"):
                self.register(service, 5)
            self.assertEqual(service.verify_current(), 4)
            with closing(connect(service.witness_path)) as db:
                self.assertEqual(service._checkpoint_rows(db), old_slots)
                self.assertEqual(db.execute("SELECT revision FROM authority_redo_chain ORDER BY revision")
                                 .fetchall(), [(1,), (2,), (3,), (4,)])
                db.execute("DROP TRIGGER reject_new_seal")
            self.register(service, 5)
            with closing(connect(service.witness_path)) as db:
                self.assertEqual([row[0] for row in service._checkpoint_rows(db)], [5, 3])
            self.assertEqual(service.verify_current(), 5)

    def test_destination_conflict_does_not_attempt_other_checkpoint(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            service = self.provision(root, 2)
            self.register(service, 1)
            self.register(service, 2)
            target = root / "occupied.sqlite3"
            target.write_bytes(b"existing file")
            with patch.object(checkpoint.os, "link", side_effect=FileExistsError) as publish:
                with self.assertRaises(FileExistsError):
                    service.rebuild_into(target)
            self.assertEqual(publish.call_count, 1)
            self.assertEqual(target.read_bytes(), b"existing file")
