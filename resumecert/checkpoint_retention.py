"""Maintain checkpoint objects in an explicitly bound archive domain."""
from contextlib import ExitStack, contextmanager
import ctypes
from dataclasses import dataclass
import fcntl
from hashlib import sha256
import os
from pathlib import Path
import re
import stat
from tempfile import TemporaryDirectory

from .archive_transfer import write_transaction
from .automatic_recovery import _checkpoint_path, _read_checkpoint, _read_pin
from .dyadic_checkpoint import DyadicCheckpointArchive, _materialize_blocks
from .journal_quorum import _verified_history
from .recovery_archive import _copy_current, _object_path, _sync_directory
from .recovery_bundle import _sha256
from .recovery_floor import _canonical_json, _load_checkpoint
from .recovery_journal import _verify_local_receipts
from .witnessed_authority import StateMismatch


_GATE = ".resumecert-checkpoint-retention"
_OBJECT = re.compile(r"([a-f0-9]{64})\.checkpoint\.json")


@dataclass(frozen=True, slots=True)
class CheckpointCollection:
    """The logical file bytes and paths eligible at the locked pin snapshot."""

    pins: int
    live_objects: int
    candidates: tuple[Path, ...]
    reclaimable_bytes: int
    removed: int


@dataclass(frozen=True, slots=True)
class CheckpointCopyDefect:
    path: Path
    digest: str
    reason: str


@dataclass(frozen=True, slots=True)
class CheckpointScrub:
    pins: int
    live_objects: int
    defects: tuple[CheckpointCopyDefect, ...]
    repaired: int
    repaired_bytes: int


@dataclass(frozen=True, slots=True)
class CheckpointReplicaRebuild:
    replica: Path
    pins: int
    checkpoint_objects: int
    recovery_images: int
    checkpoint_bytes: int
    image_bytes: int


def _inspect_copy(path, digest):
    try:
        metadata = path.lstat()
    except FileNotFoundError:
        return "missing", None
    if not stat.S_ISREG(metadata.st_mode):
        raise StateMismatch("checkpoint replica path is not a regular file")
    payload = path.read_bytes()
    if sha256(payload).hexdigest() != digest:
        return "corrupt", None
    return None, payload


def _repair_copy(path, payload, digest):
    with TemporaryDirectory(dir=path.parent) as work:
        draft = Path(work) / "repair"
        with draft.open("wb") as file:
            os.fchmod(file.fileno(), 0o600)
            file.write(payload)
            file.flush()
            os.fsync(file.fileno())
        if _sha256(draft) != digest:
            raise StateMismatch("staged checkpoint repair does not match the publication pin")
        os.replace(draft, path)
        _sync_directory(path.parent)


def _install_archive_directory(staged, destination):
    """Publish a complete sibling directory without replacing any existing path."""
    at_fdcwd, rename_noreplace = -100, 1
    try:
        renameat2 = ctypes.CDLL(None, use_errno=True).renameat2
    except AttributeError as error:
        raise OSError("checkpoint replica rebuild requires Linux renameat2") from error
    renameat2.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int,
                          ctypes.c_char_p, ctypes.c_uint)
    renameat2.restype = ctypes.c_int
    if renameat2(at_fdcwd, os.fsencode(staged), at_fdcwd, os.fsencode(destination),
                 rename_noreplace) != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), destination)
    _sync_directory(destination.parent)


class RetainedCheckpointArchive(DyadicCheckpointArchive):
    """Coordinate checkpoint publication, restore and collection on one host."""

    __slots__ = ()

    def _retention_scope(self):
        return _canonical_json({"format": "resumecert-checkpoint-retention/v1",
                                "pin_store": str(self.pin_store),
                                "replicas": [str(path) for path in sorted(self.replicas)]})

    @contextmanager
    def _retention_gate(self, *, exclusive=False, bind=False, allow_missing=False, rebuilding=None):
        scope = self._retention_scope()
        flags = os.O_RDWR | os.O_NOFOLLOW
        if bind:
            flags |= os.O_CREAT
        with ExitStack() as stack:
            empty = []
            acquired = 0
            for root in sorted(self.replicas):
                if root == rebuilding:
                    continue
                try:
                    file = stack.enter_context(os.fdopen(os.open(root / _GATE, flags, 0o600), "r+b"))
                except FileNotFoundError as error:
                    if allow_missing:
                        continue
                    raise StateMismatch("checkpoint retention domain is not bound") from error
                metadata = os.fstat(file.fileno())
                if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
                    raise StateMismatch("invalid checkpoint retention gate")
                fcntl.flock(file.fileno(), fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
                acquired += 1
                existing = file.read()
                if not existing and bind:
                    empty.append((root, file))
                elif existing != scope:
                    raise StateMismatch("checkpoint retention gate belongs to a different or incomplete domain")
            if not acquired:
                raise StateMismatch("checkpoint retention domain is not bound")
            for root, file in empty:
                file.write(scope)
                file.flush()
                os.fsync(file.fileno())
                _sync_directory(root)
            yield

    def bind_checkpoint_retention(self):
        """Bind the replicas to their exclusive pin store during coordinated migration."""
        with self._connect_pin() as db:
            db.execute("SELECT provider_id FROM publication_pins LIMIT 1").fetchone()
        with self._retention_gate(exclusive=True, bind=True):
            pass

    def enroll(self, provider_id, store_id, checkpoint, trusted_pin):
        with self._retention_gate():
            return super().enroll(provider_id, store_id, checkpoint, trusted_pin)

    def publish(self, service):
        with self._retention_gate():
            return super().publish(service)

    def restore_latest(self, provider_id, store_id, destination):
        with self._retention_gate(allow_missing=True):
            return super().restore_latest(provider_id, store_id, destination)

    def _trace_current_checkpoints(self, db, read_checkpoint, visit_history=None):
        identities = db.execute("""
            SELECT provider_id, store_id FROM publication_pins ORDER BY provider_id, store_id
        """).fetchall()
        if not identities:
            raise StateMismatch("checkpoint maintenance requires at least one trusted pin")
        live = set()

        def mark(replicas, digest):
            payload = read_checkpoint(replicas, digest)
            live.add(digest)
            return payload

        for identity in identities:
            revision, digest = _read_pin(db, identity)
            payload = _materialize_blocks(self.replicas, digest, read_checkpoint=mark)
            history = _load_checkpoint(payload, sha256(payload).hexdigest())
            anchor, _ = history[-1]
            if anchor.revision != revision or (anchor.provider_id, anchor.store_id) != identity:
                raise StateMismatch("checkpoint does not match the publication pin identity and revision")
            if visit_history is not None:
                visit_history(identity, history)
        return len(identities), live

    def collect_checkpoints(self, *, dry_run=True):
        """Collect only objects unreachable from every current pin in the bound domain."""
        if type(dry_run) is not bool:
            raise TypeError("dry_run must be a boolean")
        with self._retention_gate(exclusive=True):
            with self._connect_pin() as db, write_transaction(db):
                pins, live = self._trace_current_checkpoints(db, _read_checkpoint)
                candidates, reclaimable = [], 0
                for root in sorted(self.replicas):
                    for path in sorted(root.iterdir()):
                        match = _OBJECT.fullmatch(path.name)
                        if match is None or match[1] in live:
                            continue
                        metadata = path.lstat()
                        if stat.S_ISREG(metadata.st_mode):
                            candidates.append(path)
                            reclaimable += metadata.st_size

                if not dry_run:
                    for path in candidates:
                        path.unlink()
                    for root in sorted({path.parent for path in candidates}):
                        _sync_directory(root)
                return CheckpointCollection(pins, len(live), tuple(candidates),
                                           reclaimable, 0 if dry_run else len(candidates))

    def scrub_checkpoints(self, *, dry_run=True):
        """Check all current checkpoint replicas and optionally repair verified defects."""
        if type(dry_run) is not bool:
            raise TypeError("dry_run must be a boolean")
        defects, inspected = [], {}

        def inspect(replicas, digest):
            if digest in inspected:
                source = inspected[digest]
                return _read_checkpoint(replicas, digest) if source is None else source

            source, bad = None, []
            for root in sorted(replicas):
                path = _checkpoint_path(root, digest)
                reason, payload = _inspect_copy(path, digest)
                if reason is None:
                    source = payload
                else:
                    bad.append(CheckpointCopyDefect(path, digest, reason))
            if source is None:
                raise StateMismatch(f"no verified checkpoint replica available for {digest}")
            inspected[digest] = source if bad else None
            defects.extend(bad)
            return source

        with self._retention_gate(exclusive=True):
            with self._connect_pin() as db, write_transaction(db):
                pins, live = self._trace_current_checkpoints(db, inspect)
                repaired_bytes = 0
                if not dry_run:
                    for defect in defects:
                        payload = inspected[defect.digest]
                        _repair_copy(defect.path, payload, defect.digest)
                        repaired_bytes += len(payload)
                return CheckpointScrub(pins, len(live), tuple(defects),
                                       0 if dry_run else len(defects), repaired_bytes)

    def rebuild_checkpoint_replica(self, replica):
        """Recreate one absent configured root from the verified recovery window."""
        target = Path(os.path.abspath(replica))
        if target not in self.replicas or len(self.replicas) < 2:
            raise ValueError("checkpoint rebuild requires a configured replica with surviving peers")
        survivors = tuple(root for root in self.replicas if root != target)
        with self._retention_gate(exclusive=True, rebuilding=target):
            if os.path.lexists(target):
                raise StateMismatch("checkpoint replica rebuild requires an absent destination")
            with self._connect_pin() as db, write_transaction(db):
                return self._rebuild_replica(db, target, survivors)

    def _rebuild_replica(self, db, target, survivors):
        with TemporaryDirectory(prefix=".resumecert-rebuild-", dir=target.parent) as work:
            staged = Path(work)
            checkpoints, images = {}, {}

            def checkpoint_from_survivors(_replicas, digest):
                path = _checkpoint_path(staged, digest)
                if digest in checkpoints:
                    return _read_checkpoint((staged,), digest)
                payload = _read_checkpoint(survivors, digest)
                _repair_copy(path, payload, digest)
                checkpoints[digest] = len(payload)
                return payload

            def stage_recovery_images(identity, pinned):
                with self._locked_heads(identity, 0) as heads, self._locked_journals(identity, 2) as journals:
                    history = _verified_history(journals, pinned)
                    _verify_local_receipts(heads, history[-1][0])
                for anchor, _ in history[len(pinned) - 1:]:
                    digest = anchor.bundle_digest
                    if digest in images:
                        continue
                    path = _object_path(staged, anchor)
                    _copy_current(survivors, anchor, path)
                    with path.open("rb") as file:
                        os.fchmod(file.fileno(), 0o600)
                        os.fsync(file.fileno())
                    images[digest] = path.stat().st_size

            pins, live = self._trace_current_checkpoints(db, checkpoint_from_survivors,
                                                         stage_recovery_images)
            with (staged / _GATE).open("xb") as file:
                os.fchmod(file.fileno(), 0o600)
                file.write(self._retention_scope())
                file.flush()
                os.fsync(file.fileno())
            _sync_directory(staged)
            _install_archive_directory(staged, target)
        return CheckpointReplicaRebuild(target, pins, len(live), len(images),
                                        sum(checkpoints.values()), sum(images.values()))
