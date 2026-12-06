"""Publish the latest independently verified recovery point for each authority."""
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from .archive_transfer import write_transaction
from .provider_authority import AuthorityUnavailable, ProviderAuthority
from .recovery_bundle import (
    RecoveryAnchor, _sha256, _verify_bundle_bytes, _verify_sqlite_integrity,
    export_recovery_bundle, restore_recovery_bundle,
)
from .witnessed_authority import StateMismatch


def create_recovery_catalog(db):
    """Provision independently of the live provider and witness."""
    db.executescript("""
        CREATE TABLE recovery_heads (
            provider_id TEXT NOT NULL, store_id TEXT NOT NULL, revision INTEGER NOT NULL,
            state_digest TEXT NOT NULL, bundle_digest TEXT NOT NULL, capacity INTEGER NOT NULL,
            image BLOB NOT NULL,
            PRIMARY KEY (provider_id, store_id)
        ) WITHOUT ROWID;
        CREATE TRIGGER recovery_head_forward_only BEFORE UPDATE ON recovery_heads
        WHEN NEW.provider_id != OLD.provider_id OR NEW.store_id != OLD.store_id
             OR NEW.revision <= OLD.revision
        BEGIN SELECT RAISE(ABORT, 'recovery head must advance'); END;
        CREATE TRIGGER recovery_head_retained BEFORE DELETE ON recovery_heads
        BEGIN SELECT RAISE(ABORT, 'recovery head is retained'); END;
    """)


def _anchor_from_columns(identity, columns):
    try:
        return RecoveryAnchor(*identity, *columns)
    except ValueError as error:
        raise StateMismatch("recovery catalog contains an invalid anchor") from error


def _read(db, identity):
    row = db.execute("""
        SELECT revision, state_digest, bundle_digest, capacity, image
        FROM recovery_heads WHERE provider_id=? AND store_id=?
    """, identity).fetchone()
    if row is None:
        return None
    *columns, image = row
    anchor = _anchor_from_columns(identity, columns)
    if type(image) is not bytes:
        raise StateMismatch("recovery catalog contains an invalid bundle")
    return anchor, image


def _advance_bundle(service, image, anchor):
    """Prove continuity by replaying the witnessed transitions from the catalog image."""
    with service._witness() as witness:
        witness.execute("BEGIN")
        try:
            head = service._head(witness)
            links = service._read_suffix(witness, head, anchor.revision, anchor.state_digest)
        finally:
            witness.execute("ROLLBACK")

    _verify_bundle_bytes(image, anchor)
    provider = ProviderAuthority(image, *service._identity)
    with provider._connect() as db, write_transaction(db):
        service._verify_image(db, anchor.revision, anchor.state_digest)
        service._replay_suffix(db, head, links)
        service._verify_image(db, *head)
        _verify_sqlite_integrity(db)
    if not links:
        return anchor
    return RecoveryAnchor(*service._identity, *head, _sha256(image), service.capacity)


@contextmanager
def _connect_recovery_store(path, description):
    uri = Path(path).resolve().as_uri() + "?mode=rw"
    try:
        db = sqlite3.connect(uri, uri=True, autocommit=True, timeout=5)
    except sqlite3.Error as error:
        raise AuthorityUnavailable(f"{description} unavailable") from error
    with closing(db):
        db.execute("PRAGMA synchronous=FULL")
        yield db


@dataclass(frozen=True, slots=True)
class RecoveryCatalog:
    path: Path

    def _connect(self):
        return _connect_recovery_store(self.path, "independent recovery catalog")

    def publish(self, service):
        """Install the bootstrap image or a verified successor in one catalog commit."""
        if Path(self.path).resolve() in (Path(service.authority.path).resolve(),
                                        Path(service.witness_path).resolve()):
            raise ValueError("the recovery catalog requires a separate database")
        with self._connect() as db:
            observed = _read(db, service._identity)
        with TemporaryDirectory() as work:
            image = Path(work) / "bundle.sqlite3"
            if observed is None:
                proposed = export_recovery_bundle(service, image)
            else:
                previous, content = observed
                image.write_bytes(content)
                proposed = _advance_bundle(service, image, previous)
            with self._connect() as db, write_transaction(db):
                if _read(db, service._identity) != observed:
                    raise StateMismatch("catalog advanced during publication, retry from its current head")
                if observed is not None and proposed == observed[0]:
                    return proposed
                db.execute("""
                    INSERT INTO recovery_heads VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(provider_id, store_id) DO UPDATE SET
                        revision=excluded.revision, state_digest=excluded.state_digest,
                        bundle_digest=excluded.bundle_digest, capacity=excluded.capacity, image=excluded.image
                """, (*service._identity, proposed.revision, proposed.state_digest,
                      proposed.bundle_digest, proposed.capacity, image.read_bytes()))
        return proposed

    def restore_latest(self, provider_id, store_id, destination):
        """Restore the current published point while excluding concurrent publication."""
        with self._connect() as db, write_transaction(db), TemporaryDirectory() as work:
            current = _read(db, (provider_id, store_id))
            if current is None:
                raise StateMismatch("recovery catalog has no head for this authority")
            anchor, content = current
            image = Path(work) / "bundle.sqlite3"
            image.write_bytes(content)
            return restore_recovery_bundle(image, anchor, destination)
