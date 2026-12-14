"""Publish verified recovery images to replicas under an independent watermark."""
from dataclasses import dataclass
from itertools import combinations
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from .archive_transfer import write_transaction
from .recovery_bundle import _verify_bundle_bytes, export_recovery_bundle, restore_recovery_bundle
from .recovery_catalog import _advance_bundle, _anchor_from_columns, _connect_recovery_store
from .witnessed_authority import StateMismatch


def create_recovery_watermark(db):
    """Provision the separate, metadata-only recovery database."""
    db.executescript("""
        CREATE TABLE recovery_watermarks (
            provider_id TEXT NOT NULL, store_id TEXT NOT NULL, revision INTEGER NOT NULL,
            state_digest TEXT NOT NULL, bundle_digest TEXT NOT NULL, capacity INTEGER NOT NULL,
            PRIMARY KEY (provider_id, store_id)
        ) WITHOUT ROWID;
        CREATE TRIGGER recovery_watermark_forward_only BEFORE UPDATE ON recovery_watermarks
        WHEN NEW.provider_id != OLD.provider_id OR NEW.store_id != OLD.store_id
             OR NEW.revision <= OLD.revision
        BEGIN SELECT RAISE(ABORT, 'recovery watermark must advance'); END;
        CREATE TRIGGER recovery_watermark_retained BEFORE DELETE ON recovery_watermarks
        BEGIN SELECT RAISE(ABORT, 'recovery watermark is retained'); END;
    """)


def _read_anchor(db, identity):
    row = db.execute("""
        SELECT revision, state_digest, bundle_digest, capacity
        FROM recovery_watermarks WHERE provider_id=? AND store_id=?
    """, identity).fetchone()
    return None if row is None else _anchor_from_columns(identity, row)


def _write_anchor(db, anchor):
    db.execute("""
        INSERT INTO recovery_watermarks VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(provider_id, store_id) DO UPDATE SET
            revision=excluded.revision, state_digest=excluded.state_digest,
            bundle_digest=excluded.bundle_digest, capacity=excluded.capacity
    """, (anchor.provider_id, anchor.store_id, anchor.revision, anchor.state_digest,
          anchor.bundle_digest, anchor.capacity))


def _object_path(root, anchor):
    return root / f"{anchor.bundle_digest}.sqlite3"


def _sync_directory(path):
    directory = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def _install_verified_object(root, source, target, verify):
    """Create a verified object and synchronize its bytes and directory entry."""
    with TemporaryDirectory(dir=root) as work:
        draft = Path(work) / "object"
        shutil.copyfile(source, draft)
        draft.chmod(0o600)
        verify(draft)
        with draft.open("rb") as file:
            os.fsync(file.fileno())
        try:
            os.link(draft, target)
        except FileExistsError:
            verify(target)
            with target.open("rb") as file:
                os.fsync(file.fileno())
        _sync_directory(root)


def _install_replica(root, image, anchor):
    """Create by content hash, verify any existing copy, and sync before publication."""
    _install_verified_object(root, image, _object_path(root, anchor),
                             lambda path: _verify_bundle_bytes(path, anchor))


def _resolve_replicas(watermarks, replicas):
    replicas = tuple(Path(root).resolve() for root in replicas)
    if not replicas or any(path.is_relative_to(root) for path in watermarks for root in replicas):
        raise ValueError("the watermark and nonempty replica set require separate paths")
    if any(a.is_relative_to(b) or b.is_relative_to(a) for a, b in combinations(replicas, 2)):
        raise ValueError("replica directories must be distinct and non-nested")
    return replicas


def _verify_live_paths(service, watermarks, replicas):
    live = (Path(service.authority.path).resolve(), Path(service.witness_path).resolve())
    if any(path in live for path in watermarks) or any(p.is_relative_to(root) for p in live for root in replicas):
        raise ValueError("live data paths must be separate from recovery storage")


def _copy_current(replicas, anchor, image):
    for root in replicas:
        try:
            shutil.copyfile(_object_path(root, anchor), image)
            _verify_bundle_bytes(image, anchor)
        except (OSError, StateMismatch):
            continue
        return
    raise StateMismatch("no archive replica matches the independent watermark")


def _prepare_publication(service, replicas, image, observed):
    if observed is None:
        proposed = export_recovery_bundle(service, image)
    else:
        _copy_current(replicas, observed, image)
        proposed = _advance_bundle(service, image, observed)
    for root in replicas:
        _install_replica(root, image, proposed)
    return proposed


@dataclass(frozen=True, slots=True)
class ReplicatedRecoveryArchive:
    watermark: Path
    replicas: tuple[Path, ...]

    def __post_init__(self):
        watermark = Path(self.watermark).resolve()
        object.__setattr__(self, "watermark", watermark)
        object.__setattr__(self, "replicas", _resolve_replicas((watermark,), self.replicas))

    def _connect(self):
        return _connect_recovery_store(self.watermark, "independent recovery watermark")

    def publish(self, service):
        """Verify history, persist every configured replica, then advance the watermark."""
        _verify_live_paths(service, (self.watermark,), self.replicas)
        with self._connect() as db:
            observed = _read_anchor(db, service._identity)
        with TemporaryDirectory() as work:
            image = Path(work) / "bundle.sqlite3"
            proposed = _prepare_publication(service, self.replicas, image, observed)
            with self._connect() as db, write_transaction(db):
                if _read_anchor(db, service._identity) != observed:
                    raise StateMismatch("watermark advanced during publication, retry from its current head")
                if proposed == observed:
                    return proposed
                _write_anchor(db, proposed)
        return proposed

    def restore_latest(self, provider_id, store_id, destination):
        """Restore only the point named by the independent watermark."""
        with self._connect() as db, write_transaction(db), TemporaryDirectory() as work:
            anchor = _read_anchor(db, (provider_id, store_id))
            if anchor is None:
                raise StateMismatch("recovery watermark has no head for this authority")
            image = Path(work) / "bundle.sqlite3"
            _copy_current(self.replicas, anchor, image)
            return restore_recovery_bundle(image, anchor, destination)
