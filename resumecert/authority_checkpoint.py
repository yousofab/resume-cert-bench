"""Rebuild an offline provider image from a witnessed checkpoint and redo suffix."""
from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from .archive_transfer import write_transaction
from .authority_redo_chain import BoundedRedoAuthority
from .provider_authority import AuthorityUnavailable, ProviderAuthority
from .witnessed_authority import StateMismatch, _commitment


def create_checkpoint_store(witness):
    """Provision alongside the witness head and bounded redo tables."""
    _create_slot(witness, "authority_checkpoints")


def create_fallback_checkpoint_store(witness):
    """Provision the older checkpoint slot for overlapping retention."""
    _create_slot(witness, "authority_previous_checkpoints")


def _create_slot(witness, table):
    witness.execute(f"""
        CREATE TABLE {table} (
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

    @property
    def _seal_interval(self):
        return self.capacity

    def _advance(self, witness, head, candidate, transition, db):
        super()._advance(witness, head, candidate, transition, db)
        revision = head[0] + 1
        checkpoint = witness.execute("""
            SELECT revision FROM authority_checkpoints WHERE provider_id=? AND store_id=?
        """, self._identity).fetchone()
        if checkpoint is None or revision - checkpoint[0] >= self._seal_interval:
            image = self._seal(db, head[0], revision, candidate)
            self._store_checkpoint(witness, revision, candidate, image)

    def _store_checkpoint(self, witness, revision, digest, image):
        witness.execute("""
            INSERT INTO authority_checkpoints VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(provider_id, store_id) DO UPDATE SET revision=excluded.revision,
                state_digest=excluded.state_digest, image_digest=excluded.image_digest,
                image=excluded.image
        """, (*self._identity, revision, digest, sha256(image).hexdigest(), image))

    def _checkpoint_rows(self, witness):
        return witness.execute("""
            SELECT revision, state_digest, image_digest, image FROM authority_checkpoints
            WHERE provider_id=? AND store_id=?
        """, self._identity).fetchall()

    def _verify_image(self, db, revision, digest):
        try:
            observed = self._revision(db), _commitment(db)
        except sqlite3.DatabaseError as error:
            raise StateMismatch("checkpoint state cannot be read") from error
        if observed != (revision, digest):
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
                checkpoints = self._checkpoint_rows(witness)
                if not checkpoints:
                    raise StateMismatch("no checkpoint for the pinned provider")
                plans = []
                for row in checkpoints:
                    try:
                        links = self._read_suffix(witness, head, row[0], row[1])
                    except StateMismatch as error:
                        plans.append((row, error))
                    else:
                        plans.append((row, links))
            except sqlite3.Error as error:
                raise StateMismatch("checkpoint or redo chain unavailable") from error
            finally:
                witness.execute("ROLLBACK")

        failures = []
        for row, links in plans:
            if isinstance(links, StateMismatch):
                failures.append(links)
                continue
            try:
                return self._publish_checkpoint(destination, head, row, links)
            except AuthorityUnavailable as error:
                failures.append(error)
        raise failures[0]

    def _publish_checkpoint(self, destination, head, row, links):
        revision, state_digest, image_digest, image = row
        if type(image) is not bytes or sha256(image).hexdigest() != image_digest:
            raise StateMismatch("checkpoint bytes differ from their witness digest")
        with TemporaryDirectory(dir=destination.parent) as work:
            stage = Path(work) / "candidate.sqlite3"
            stage.write_bytes(image)
            try:
                with ProviderAuthority(stage, *self._identity)._connect() as db, write_transaction(db):
                    self._verify_image(db, revision, state_digest)
                    replay = self._replay_suffix(db, head, links)
                    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                        raise StateMismatch("rebuilt database failed SQLite integrity check")
            except sqlite3.DatabaseError as error:
                code = getattr(error, "sqlite_errorcode", 0) & 255
                if code not in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB):
                    raise
                raise StateMismatch("checkpoint SQLite image is corrupt") from error
            stage.chmod(0o600)
            with stage.open("rb") as file:
                os.fsync(file.fileno())
            if any(os.path.lexists(f"{destination}{suffix}") for suffix in ("-wal", "-shm", "-journal")):
                raise FileExistsError("destination has SQLite sidecars")
            # Atomic no-clobber publication in the destination filesystem.
            os.link(stage, destination)
        return CheckpointRecovery(revision, replay.revision, replay.replayed)


class OverlappingCheckpointAuthority(CheckpointedAuthority):
    """Keep two seals whose redo requirements fit within the same bounded suffix."""

    @property
    def _seal_interval(self):
        return (self.capacity + 1) // 2

    def _store_checkpoint(self, witness, revision, digest, image):
        witness.execute("""
            INSERT INTO authority_previous_checkpoints
            SELECT * FROM authority_checkpoints WHERE provider_id=? AND store_id=?
            ON CONFLICT(provider_id, store_id) DO UPDATE SET revision=excluded.revision,
                state_digest=excluded.state_digest, image_digest=excluded.image_digest,
                image=excluded.image
        """, self._identity)
        super()._store_checkpoint(witness, revision, digest, image)

    def _checkpoint_rows(self, witness):
        newest = super()._checkpoint_rows(witness)
        previous = witness.execute("""
            SELECT revision, state_digest, image_digest, image FROM authority_previous_checkpoints
            WHERE provider_id=? AND store_id=?
        """, self._identity).fetchall()
        return newest + previous
