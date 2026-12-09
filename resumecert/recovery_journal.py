"""Commit recovery points outside the scope of local receipt rollback."""
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from .archive_transfer import write_transaction
from .recovery_archive import _copy_current, _prepare_publication, _verify_live_paths
from .recovery_bundle import RecoveryAnchor, restore_recovery_bundle
from .recovery_catalog import _anchor_from_columns, _connect_recovery_store
from .recovery_watermarks import RedundantRecoveryArchive, _copy_anchor
from .witnessed_authority import StateMismatch


def create_recovery_journal(db):
    """Provision a receipt-only database outside the local rollback domain."""
    db.executescript("""
        CREATE TABLE recovery_history (
            provider_id TEXT NOT NULL, store_id TEXT NOT NULL, revision INTEGER NOT NULL,
            state_digest TEXT NOT NULL, bundle_digest TEXT NOT NULL, capacity INTEGER NOT NULL,
            parent_digest TEXT NOT NULL, entry_digest TEXT NOT NULL,
            PRIMARY KEY (provider_id, store_id, revision)
        ) WITHOUT ROWID;
        CREATE TRIGGER recovery_history_no_update BEFORE UPDATE ON recovery_history
        BEGIN SELECT RAISE(ABORT, 'recovery journal is append-only'); END;
        CREATE TRIGGER recovery_history_no_delete BEFORE DELETE ON recovery_history
        BEGIN SELECT RAISE(ABORT, 'recovery journal is append-only'); END;
        CREATE TRIGGER recovery_history_forward_only BEFORE INSERT ON recovery_history
        WHEN EXISTS (
            SELECT 1 FROM recovery_history WHERE provider_id=NEW.provider_id
                AND store_id=NEW.store_id AND revision>=NEW.revision
        )
        BEGIN SELECT RAISE(ABORT, 'recovery journal revision must advance'); END;
    """)


def _entry_digest(anchor, parent):
    payload = json.dumps(["resumecert-recovery-journal-v1", parent, asdict(anchor)],
                         sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return sha256(payload.encode("ascii")).hexdigest()


def _read_entries(db, identity):
    parent = ""
    for row in db.execute("""
        SELECT revision, state_digest, bundle_digest, capacity, parent_digest, entry_digest
        FROM recovery_history WHERE provider_id=? AND store_id=? ORDER BY revision
    """, identity):
        *columns, predecessor, digest = row
        anchor = _anchor_from_columns(identity, columns)
        if predecessor != parent or digest != _entry_digest(anchor, parent):
            raise StateMismatch("independent recovery journal has a broken receipt chain")
        parent = digest
        yield anchor, digest


def _read_tip(db, identity):
    tip = None, ""
    for entry in _read_entries(db, identity):
        tip = entry
    return tip


def _append_entry(db, anchor, parent):
    db.execute("INSERT INTO recovery_history VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
               (anchor.provider_id, anchor.store_id, anchor.revision, anchor.state_digest,
                anchor.bundle_digest, anchor.capacity, parent, _entry_digest(anchor, parent)))


def _verify_local_receipts(heads, trusted):
    for _, local in heads:
        if local is None:
            continue
        if trusted is None:
            raise StateMismatch("existing receipts require a separately trusted bootstrap anchor")
        if local.revision > trusted.revision or (local.revision == trusted.revision and local != trusted):
            raise StateMismatch("local receipt conflicts with the independent recovery journal")


@dataclass(frozen=True, slots=True)
class JournaledRecoveryArchive(RedundantRecoveryArchive):
    """Use the durable journal tip for recovery even when the local stores are lost."""

    journal: Path

    def __post_init__(self):
        RedundantRecoveryArchive.__post_init__(self)
        journal = Path(self.journal).resolve()
        if journal in self.watermarks or any(journal.is_relative_to(root) for root in self.replicas):
            raise ValueError("the recovery journal requires a separate path")
        object.__setattr__(self, "journal", journal)

    def _open_journal(self):
        if self.journal.exists() and any(
            path.exists() and self.journal.samefile(path) for path in self.watermarks
        ):
            raise ValueError("the recovery journal must be a distinct file")
        return _connect_recovery_store(self.journal, "independent recovery journal")

    def publish(self, service, *, bootstrap_anchor=None):
        """Commit the image's receipt to the independent journal before local repair."""
        _verify_live_paths(service, (*self.watermarks, self.journal), self.replicas)
        identity = service._identity
        with self._locked_heads(identity, 3) as heads, TemporaryDirectory() as work:
            image = Path(work) / "bundle.sqlite3"
            with self._open_journal() as db, write_transaction(db):
                current, parent = _read_tip(db, identity)
                if bootstrap_anchor is not None:
                    if not isinstance(bootstrap_anchor, RecoveryAnchor) or (
                        bootstrap_anchor.provider_id, bootstrap_anchor.store_id
                    ) != identity:
                        raise ValueError("bootstrap anchor must match the service identity")
                    if current is not None and current != bootstrap_anchor:
                        raise StateMismatch("bootstrap anchor conflicts with the initialized journal")
                observed = current or bootstrap_anchor
                _verify_local_receipts(heads, observed)
                proposed = _prepare_publication(service, self.replicas, image, observed)
                if proposed != current:
                    _append_entry(db, proposed, parent)
            _copy_anchor(heads, proposed)
        return proposed

    def restore_latest(self, provider_id, store_id, destination):
        """Verify and restore the journal tip and repair all reachable local receipts."""
        identity = provider_id, store_id
        with TemporaryDirectory() as work:
            image = Path(work) / "bundle.sqlite3"
            with self._locked_heads(identity, 0) as heads:
                with self._open_journal() as db, write_transaction(db):
                    anchor, _ = _read_tip(db, identity)
                    if anchor is None:
                        raise StateMismatch("independent recovery journal has no head for this authority")
                    _verify_local_receipts(heads, anchor)
                    _copy_current(self.replicas, anchor, image)
                _copy_anchor(heads, anchor)
            return restore_recovery_bundle(image, anchor, destination)
