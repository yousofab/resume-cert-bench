"""Rebuild a provider and its witness from a separately pinned recovery image."""
from contextlib import closing
from dataclasses import dataclass
from hashlib import file_digest
import os
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory

from .archive_transfer import connect, write_transaction
from .authority_checkpoint import (
    OverlappingCheckpointAuthority, create_checkpoint_store, create_fallback_checkpoint_store,
)
from .authority_redo_chain import create_redo_chain
from .provider_authority import ProviderAuthority
from .witnessed_authority import StateMismatch, _commitment, create_witness


@dataclass(frozen=True, slots=True)
class RecoveryAnchor:
    """Trusted receipt retained separately from the image and the live files."""

    provider_id: str
    store_id: str
    revision: int
    state_digest: str
    bundle_digest: str
    capacity: int
    version: int = 1

    def __post_init__(self):
        if type(self.version) is not int or self.version != 1:
            raise ValueError("unsupported recovery anchor version")
        if any(type(value) is not str or not value.strip() for value in (self.provider_id, self.store_id)):
            raise ValueError("recovery anchor requires a provider and store identity")
        if type(self.revision) is not int or not 1 <= self.revision <= 2**63 - 1:
            raise ValueError("invalid anchored revision")
        if type(self.capacity) is not int or not 1 <= self.capacity <= 2**63 - 1:
            raise ValueError("invalid anchored redo capacity")
        for value in (self.state_digest, self.bundle_digest):
            if type(value) is not str or re.fullmatch(r"[a-f0-9]{64}", value) is None:
                raise ValueError("invalid anchored digest")


def _sha256(path):
    with path.open("rb") as file:
        return file_digest(file, "sha256").hexdigest()


def _verify_bundle_bytes(image, anchor):
    if _sha256(image) != anchor.bundle_digest:
        raise StateMismatch("bundle bytes do not match the independent anchor")


def _verify_sqlite_integrity(db):
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise StateMismatch("bundle failed SQLite integrity check")


def export_recovery_bundle(service, destination):
    """Export a self-contained image of the observed witness head to a new file."""
    destination = Path(destination).absolute()
    with TemporaryDirectory(dir=destination.parent) as work:
        image = Path(work) / "bundle.sqlite3"
        recovery = service.rebuild_into(image)
        provider = ProviderAuthority(image, *service._identity)
        with provider._connect() as db:
            content = _commitment(db)
        anchor = RecoveryAnchor(*service._identity, recovery.revision, content, _sha256(image),
                                service.capacity)
        os.link(image, destination)
    return anchor


def _recovery_service(directory, anchor):
    provider = ProviderAuthority(directory / "provider.sqlite3", anchor.provider_id, anchor.store_id)
    return OverlappingCheckpointAuthority(provider, directory / "witness.sqlite3", anchor.capacity)


def restore_recovery_bundle(bundle, anchor, destination):
    """Publish a verified, usable provider and witness pair at a fresh directory."""
    if not isinstance(anchor, RecoveryAnchor):
        raise TypeError("restore requires a separately trusted RecoveryAnchor")
    destination = Path(destination).absolute()
    with TemporaryDirectory(dir=destination.parent) as work:
        candidate = Path(work) / "ready"
        candidate.mkdir(mode=0o700)
        service = _recovery_service(candidate, anchor)
        image = service.authority.path
        shutil.copyfile(bundle, image)
        image.chmod(0o600)
        _verify_bundle_bytes(image, anchor)
        with service.authority._connect() as db:
            service._verify_image(db, anchor.revision, anchor.state_digest)
            _verify_sqlite_integrity(db)

        with closing(connect(service.witness_path)) as witness:
            create_witness(witness)
            create_redo_chain(witness)
            create_checkpoint_store(witness)
            create_fallback_checkpoint_store(witness)
            with write_transaction(witness):
                witness.execute("INSERT INTO authority_heads VALUES (?, ?, ?, ?)",
                                (*service._identity, anchor.revision, anchor.state_digest))
                service._store_checkpoint(witness, anchor.revision, anchor.state_digest, image.read_bytes())
        service.witness_path.chmod(0o600)
        service.verify_current()
        with image.open("rb") as file:
            os.fsync(file.fileno())

        # Claim a fresh name, then replace only our own empty reservation.
        # Both ready files become visible in the same directory rename.
        destination.mkdir(mode=0o700)
        try:
            os.replace(candidate, destination)
        except OSError:
            destination.rmdir()
            raise
    return _recovery_service(destination, anchor)
