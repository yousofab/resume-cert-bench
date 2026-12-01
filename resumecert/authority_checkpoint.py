"""Rebuild an offline provider image from a witnessed checkpoint and redo suffix."""
from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from .archive_transfer import write_transaction
from .authority_redo_chain import BoundedRedoAuthority
from .provider_authority import ProviderAuthority
from .witnessed_authority import StateMismatch, _commitment


def create_checkpoint_store(witness):
    """Provision alongside the witness head and bounded redo tables."""
    witness.execute("""
        CREATE TABLE authority_checkpoints (
            provider_id TEXT NOT NULL, store_id TEXT NOT NULL, revision INTEGER NOT NULL,
            state_digest TEXT NOT NULL, image_digest TEXT NOT NULL, image BLOB NOT NULL,
            PRIMARY KEY (provider_id, store_id)
        ) WITHOUT ROWID
    """)


@dataclass(frozen=True, slots=True)
class CheckpointRecovery:
    checkpoint_revision: int
    revision: int
    replayed: int


class CheckpointedAuthority(BoundedRedoAuthority):
    """Seal the first change and renew the base before its redo coverage expires."""

    def _advance(self, witness, head, candidate, transition, db):
        super()._advance(witness, head, candidate, transition, db)
        revision = head[0] + 1
        checkpoint = witness.execute("""
            SELECT revision FROM authority_checkpoints WHERE provider_id=? AND store_id=?
        """, self._identity).fetchone()
        if checkpoint is None or revision - checkpoint[0] >= self.capacity:
            image = self._seal(db, head[0], revision, candidate)
            witness.execute("""
                INSERT INTO authority_checkpoints VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(provider_id, store_id) DO UPDATE SET revision=excluded.revision,
                    state_digest=excluded.state_digest, image_digest=excluded.image_digest,
                    image=excluded.image
            """, (*self._identity, revision, candidate, sha256(image).hexdigest(), image))

    def _verify_image(self, db, revision, digest):
        if (self._revision(db), _commitment(db)) != (revision, digest):
            raise StateMismatch("checkpoint image differs from its witnessed state")

    def _seal(self, db, predecessor, revision, digest):
        # The provider transaction still has the predecessor revision. Give
        # its pending content the new revision only in the isolated copy.
        with TemporaryDirectory() as work:
            path = Path(work) / "checkpoint.sqlite3"
            path.write_bytes(db.serialize())
            with ProviderAuthority(path, *self._identity)._connect() as image:
                image.execute("PRAGMA journal_mode=DELETE")
                with write_transaction(image):
                    self._verify_image(image, predecessor, digest)
                    image.execute("UPDATE authority_revision SET revision=? WHERE singleton=1", (revision,))
            return path.read_bytes()

    def rebuild_into(self, destination):
        """Publish a verified new image for the observed head without opening the provider."""
        destination = Path(destination).absolute()
        with self._witness() as witness:
            witness.execute("BEGIN")
            try:
                head = self._head(witness)
                checkpoint = witness.execute("""
                    SELECT revision, state_digest, image_digest, image FROM authority_checkpoints
                    WHERE provider_id=? AND store_id=?
                """, self._identity).fetchone()
                if checkpoint is None:
                    raise StateMismatch("no checkpoint for the pinned provider")
                revision, state_digest, image_digest, image = checkpoint
                links = self._read_suffix(witness, head, revision, state_digest)
            except sqlite3.Error as error:
                raise StateMismatch("checkpoint or redo chain unavailable") from error
            finally:
                witness.execute("ROLLBACK")

        if type(image) is not bytes or sha256(image).hexdigest() != image_digest:
            raise StateMismatch("checkpoint bytes differ from their witness digest")
        with TemporaryDirectory(dir=destination.parent) as work:
            stage = Path(work) / "candidate.sqlite3"
            stage.write_bytes(image)
            with ProviderAuthority(stage, *self._identity)._connect() as db, write_transaction(db):
                self._verify_image(db, revision, state_digest)
                replay = self._replay_suffix(db, head, links)
                if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                    raise StateMismatch("rebuilt database failed SQLite integrity check")
            stage.chmod(0o600)
            with stage.open("rb") as file:
                os.fsync(file.fileno())
            if any(os.path.lexists(f"{destination}{suffix}") for suffix in ("-wal", "-shm", "-journal")):
                raise FileExistsError("destination has SQLite sidecars")
            # Atomic no-clobber publication in the destination filesystem.
            os.link(stage, destination)
        return CheckpointRecovery(revision, replay.revision, replay.replayed)
