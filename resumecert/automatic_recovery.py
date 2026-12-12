"""Acknowledge publication only after its portable checkpoint is pinned."""
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from .archive_transfer import write_transaction
from .journal_quorum import ReplicatedJournalRecoveryArchive
from .recovery_archive import _install_verified_object, _verify_live_paths
from .recovery_bundle import _sha256
from .recovery_catalog import _connect_recovery_store
from .recovery_floor import (
    CheckpointedJournalRecoveryArchive, _load_checkpoint, export_recovery_checkpoint,
)
from .witnessed_authority import StateMismatch


def create_publication_pin_store(db):
    """Provision a separately retained register with one head per authority."""
    db.executescript("""
        CREATE TABLE publication_pins (
            provider_id TEXT NOT NULL, store_id TEXT NOT NULL,
            revision INTEGER NOT NULL CHECK (revision > 0),
            digest TEXT NOT NULL CHECK (length(digest) = 64),
            PRIMARY KEY (provider_id, store_id)
        ) WITHOUT ROWID;
        CREATE TRIGGER publication_pin_forward_only BEFORE UPDATE ON publication_pins
        WHEN NEW.provider_id != OLD.provider_id OR NEW.store_id != OLD.store_id
             OR NEW.revision <= OLD.revision
        BEGIN SELECT RAISE(ABORT, 'publication pin must advance'); END;
        CREATE TRIGGER publication_pin_no_replace BEFORE INSERT ON publication_pins
        WHEN EXISTS (
            SELECT 1 FROM publication_pins WHERE provider_id=NEW.provider_id AND store_id=NEW.store_id
        )
        BEGIN SELECT RAISE(ABORT, 'publication pin is already enrolled'); END;
        CREATE TRIGGER publication_pin_retained BEFORE DELETE ON publication_pins
        BEGIN SELECT RAISE(ABORT, 'publication pin is retained'); END;
    """)


def _read_pin(db, identity):
    row = db.execute("""
        SELECT revision, digest FROM publication_pins WHERE provider_id=? AND store_id=?
    """, identity).fetchone()
    if row is not None and (type(row[0]) is not int or row[0] < 1
                            or type(row[1]) is not str or re.fullmatch(r"[a-f0-9]{64}", row[1]) is None):
        raise StateMismatch("independent publication pin is invalid")
    return row


def _replace_pin(db, identity, expected, proposed):
    """Compare and swap inside a short independent write transaction."""
    if _read_pin(db, identity) != expected:
        raise StateMismatch("independent publication pin changed, retry from the current checkpoint")
    if expected is None:
        db.execute("INSERT INTO publication_pins VALUES (?, ?, ?, ?)", (*identity, *proposed))
    elif proposed != expected:
        db.execute("""
            UPDATE publication_pins SET revision=?, digest=? WHERE provider_id=? AND store_id=?
        """, (*proposed, *identity))


def _checkpoint_path(root, digest):
    return root / f"{digest}.checkpoint.json"


def _store_checkpoint(replicas, payload, digest):
    def verify(path):
        if _sha256(path) != digest:
            raise StateMismatch("checkpoint replica does not match the publication pin")

    with TemporaryDirectory() as work:
        source = Path(work) / "checkpoint.json"
        source.write_bytes(payload)
        for root in replicas:
            _install_verified_object(root, source, _checkpoint_path(root, digest), verify)


def _read_checkpoint(replicas, digest):
    for root in replicas:
        try:
            payload = _checkpoint_path(root, digest).read_bytes()
        except OSError:
            continue
        if sha256(payload).hexdigest() == digest:
            return payload
    raise StateMismatch("no checkpoint replica matches the independent publication pin")


@dataclass(frozen=True, slots=True)
class AutomaticCheckpointArchive(ReplicatedJournalRecoveryArchive):
    """Keep publication acknowledgements at or below an independent durable pin."""

    pin_store: Path

    def __post_init__(self):
        ReplicatedJournalRecoveryArchive.__post_init__(self)
        pin = Path(self.pin_store).resolve()
        if pin in (*self.watermarks, *self.journals) or any(pin.is_relative_to(r) for r in self.replicas):
            raise ValueError("the publication pin requires a separate path")
        object.__setattr__(self, "pin_store", pin)

    def _connect_pin(self):
        if self.pin_store.exists() and any(
            path.exists() and self.pin_store.samefile(path) for path in (*self.watermarks, *self.journals)
        ):
            raise ValueError("the publication pin must be a distinct file")
        return _connect_recovery_store(self.pin_store, "independent publication pin store")

    def _protected(self, payload, pin):
        return CheckpointedJournalRecoveryArchive(self.watermarks, self.replicas, self.journals,
                                                  payload, pin)

    def _pinned_archive(self, pin):
        return self._protected(_read_checkpoint(self.replicas, pin), pin)

    def _persist_publication_checkpoint(self, prior_pin, prior_history, history, payload, digest):
        _store_checkpoint(self.replicas, payload, digest)
        return digest

    def _read_protected(self, identity):
        with self._connect_pin() as db:
            head = _read_pin(db, identity)
        if head is None:
            raise StateMismatch("independent publication pin requires trusted enrollment")
        revision, pin = head
        archive = self._pinned_archive(pin)
        anchor, _ = archive._floor[-1]
        if anchor.revision != revision or (anchor.provider_id, anchor.store_id) != identity:
            raise StateMismatch("checkpoint does not match the publication pin identity and revision")
        return head, archive

    def enroll(self, provider_id, store_id, checkpoint, trusted_pin):
        """Enroll the currently verified stage 25 checkpoint using its separate pin."""
        identity = provider_id, store_id
        archive = self._protected(checkpoint, trusted_pin)
        anchor, _ = archive._floor[-1]
        with self._connect_pin() as db:
            expected = _read_pin(db, identity)
        proposed = anchor.revision, trusted_pin
        if expected is not None and expected != proposed:
            raise StateMismatch("publication pin is already enrolled with a different checkpoint")
        if export_recovery_checkpoint(archive, *identity) != (checkpoint, trusted_pin):
            raise StateMismatch("trusted enrollment requires the current checkpoint")
        _store_checkpoint(self.replicas, checkpoint, trusted_pin)
        with self._connect_pin() as db, write_transaction(db):
            _replace_pin(db, identity, expected, proposed)
        return anchor

    def publish(self, service):
        """Publish the images and checkpoint replicas before committing the independent pin."""
        _verify_live_paths(service, (*self.watermarks, *self.journals, self.pin_store), self.replicas)
        identity = service._identity
        expected, archive = self._read_protected(identity)
        anchor = archive.publish(service)
        payload, digest = export_recovery_checkpoint(archive, *identity)
        history = _load_checkpoint(payload, digest)
        if history[-1][0] != anchor:
            raise StateMismatch("journals advanced during checkpoint export, retry publication")
        pin = self._persist_publication_checkpoint(expected[1], archive._floor, history, payload, digest)
        with self._connect_pin() as db, write_transaction(db):
            _replace_pin(db, identity, expected, (anchor.revision, pin))
        return anchor

    def restore_latest(self, provider_id, store_id, destination):
        """Restore the verified history at or above the independently pinned checkpoint."""
        _, archive = self._read_protected((provider_id, store_id))
        return archive.restore_latest(provider_id, store_id, destination)
