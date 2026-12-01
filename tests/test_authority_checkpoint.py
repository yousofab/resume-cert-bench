"""Verify independently retained images, failed sealing, and safe publication."""
from contextlib import closing, contextmanager
from hashlib import sha256
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from resumecert import authority_checkpoint as checkpoint, authority_redo_chain as chain
from resumecert import revocable_delivery as delivery, witnessed_authority as witnessed
from resumecert.archive_transfer import connect
from resumecert.effect_delivery import Notice
from resumecert.provider_authority import AuthorityUnavailable, ProviderAuthority, create_authority
from resumecert.provider_failover import Dispatch


class RejectProviderRevisionWrite(ProviderAuthority):
    @contextmanager
    def _connect(self):
        with super()._connect() as db:
            def authorize(action, first_arg, *_):
                if action == sqlite3.SQLITE_UPDATE and first_arg == "authority_revision":
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK

            db.set_authorizer(authorize)
            yield db


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.root / "provider.sqlite3"
        self.witness = self.root / "witness.sqlite3"
        self.out = self.root / "rebuilt.sqlite3"
        self.authority = ProviderAuthority(self.path, "provider", "store")
        self.service = checkpoint.CheckpointedAuthority(self.authority, self.witness, 2)
        with closing(connect(self.path)) as db:
            create_authority(db, "provider", "store")
        with closing(connect(self.witness)) as db:
            witnessed.create_witness(db)
            chain.create_redo_chain(db)
            checkpoint.create_checkpoint_store(db)
        witnessed.enroll_fresh(self.authority, self.witness)

    def register(self, key="op"):
        notice = Notice(key, "synthetic payload")
        with self.service._session(("register", notice, None)) as (db, _):
            epoch = delivery._register_in_transaction(db, notice)
        return Dispatch("provider", notice, epoch)

    def record(self):
        with closing(connect(self.witness)) as db:
            return db.execute("SELECT revision, state_digest, image_digest, image "
                              "FROM authority_checkpoints").fetchone()

    def rebuilt(self):
        return checkpoint.CheckpointedAuthority(ProviderAuthority(self.out, "provider", "store"),
                                                self.witness, self.service.capacity)

    def test_wal_provider_and_checkpoint_survive_provider_commit_failure(self):
        with closing(connect(self.path)) as db:
            self.assertEqual(db.execute("PRAGMA journal_mode=WAL").fetchone(), ("wal",))
        dispatch = self.register()
        self.service.apply(dispatch)
        # Revision 3 rotates the checkpoint. Deny only the final original
        # provider write, after the witness transaction has committed.
        fault = checkpoint.CheckpointedAuthority(
            RejectProviderRevisionWrite(self.path, "provider", "store"), self.witness, 2)
        key = b"k" * 32
        expected = self.service.issue(dispatch, key)
        with self.assertRaises(sqlite3.DatabaseError):
            fault.issue(dispatch, key, terminal=True)
        self.assertEqual(self.record()[0], 3)
        with self.authority._connect() as db:
            self.assertEqual(self.service._revision(db), 2)
        self.assertEqual(self.service.rebuild_into(self.out), checkpoint.CheckpointRecovery(3, 3, 0))
        rebuilt = self.rebuilt()
        self.assertEqual(rebuilt.verify_current(), 3)
        self.assertEqual(rebuilt.issue(dispatch, key, terminal=True), expected)
        with self.assertRaises(delivery.DispatchDenied):
            rebuilt.apply(dispatch)

    def test_failed_checkpoint_rotation_rolls_back_head_and_pruning(self):
        dispatch = self.register()
        receipt = self.service.apply(dispatch)
        old = self.record()
        with closing(connect(self.witness)) as db:
            db.execute("""
                CREATE TRIGGER break_seal BEFORE UPDATE ON authority_checkpoints
                BEGIN SELECT RAISE(ABORT, 'seal refused'); END
            """)
        key = b"k" * 32
        with self.assertRaisesRegex(sqlite3.IntegrityError, "seal refused"):
            self.service.issue(dispatch, key, terminal=True)
        self.assertEqual(self.service.verify_current(), 2)
        self.assertEqual(self.record(), old)
        with closing(connect(self.witness)) as db:
            self.assertEqual(db.execute("SELECT revision FROM authority_redo_chain ORDER BY revision")
                             .fetchall(), [(1,), (2,)])
            db.execute("DROP TRIGGER break_seal")
        self.assertEqual(self.service.apply(dispatch), receipt)
        self.service.issue(dispatch, key, terminal=True)
        with closing(connect(self.witness)) as db:
            self.assertEqual(db.execute("SELECT revision FROM authority_redo_chain ORDER BY revision")
                             .fetchall(), [(2,), (3,)])
        self.assertEqual(self.record()[0], 3)

    def test_changed_logical_image_fails_after_valid_byte_hash(self):
        self.register()
        revision, _, _, raw = self.record()
        candidate = self.root / "altered.sqlite3"
        candidate.write_bytes(raw)
        with closing(connect(candidate)) as db:
            db.execute("UPDATE handoff_authority SET payload_digest=?", ("0" * 64,))
        raw = candidate.read_bytes()
        with closing(connect(self.witness)) as db:
            db.execute("UPDATE authority_checkpoints SET image_digest=?, image=? WHERE revision=?",
                       (sha256(raw).hexdigest(), raw, revision))
        with self.assertRaisesRegex(witnessed.StateMismatch, "differs from its witnessed state"):
            self.service.rebuild_into(self.out)
        self.assertFalse(self.out.exists())

    def test_publication_refuses_occupied_path_and_orphan_sidecar(self):
        self.register()
        existing = b"keep existing contents"
        self.out.write_bytes(existing)
        with self.assertRaises(FileExistsError):
            self.service.rebuild_into(self.out)
        self.assertEqual(self.out.read_bytes(), existing)
        self.out.unlink()
        sidecar = self.out.with_suffix(".sqlite3-wal")
        sidecar.write_bytes(existing)
        with self.assertRaisesRegex(FileExistsError, "sidecars"):
            self.service.rebuild_into(self.out)
        self.assertFalse(self.out.exists())
        self.assertEqual(sidecar.read_bytes(), existing)

    def test_unavailable_witness_or_missing_seal_does_not_publish(self):
        with self.assertRaisesRegex(witnessed.StateMismatch, "no checkpoint"):
            self.service.rebuild_into(self.out)
        self.assertFalse(self.out.exists())
        self.register()
        self.witness.rename(self.root / "witness.offline")
        with self.assertRaisesRegex(AuthorityUnavailable, "independent witness unavailable"):
            self.service.rebuild_into(self.out)
        self.assertFalse(self.out.exists())

    def test_artifact_for_older_witness_snapshot_is_refused_at_admission(self):
        first = self.register()
        link = os.link

        def advance_then_publish(stage, destination):
            self.service.apply(first)
            link(stage, destination)

        with patch.object(checkpoint.os, "link", advance_then_publish):
            self.assertEqual(self.service.rebuild_into(self.out), checkpoint.CheckpointRecovery(1, 1, 0))
        rebuilt = self.rebuilt()
        with self.assertRaises(witnessed.StateMismatch):
            rebuilt.verify_current()
        self.assertEqual(rebuilt.recover(), chain.ChainRecovery(2, 1))
        self.assertEqual(rebuilt.verify_current(), 2)
