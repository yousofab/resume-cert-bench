"""Use redundant trusted receipt stores for single-host offline recovery."""
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from .archive_transfer import write_transaction
from .provider_authority import AuthorityUnavailable
from .recovery_archive import (
    _copy_current, _prepare_publication, _read_anchor, _resolve_replicas,
    _verify_live_paths, _write_anchor,
)
from .recovery_bundle import restore_recovery_bundle
from .recovery_catalog import _connect_recovery_store
from .witnessed_authority import StateMismatch


def _highest_anchor(heads):
    by_revision = {}
    for _, anchor in heads:
        if anchor is not None and by_revision.setdefault(anchor.revision, anchor) != anchor:
            raise StateMismatch("recovery watermarks disagree at the same revision")
    return by_revision[max(by_revision)] if by_revision else None


def _copy_anchor(heads, proposed):
    for db, previous in heads:
        if previous != proposed:
            _write_anchor(db, proposed)


@dataclass(frozen=True, slots=True)
class RedundantRecoveryArchive:
    """Require three stores to publish and repair at least two on recovery."""

    watermarks: tuple[Path, Path, Path]
    replicas: tuple[Path, ...]

    def __post_init__(self):
        watermarks = tuple(sorted(Path(path).resolve() for path in self.watermarks))
        if len(watermarks) != 3 or len(set(watermarks)) != 3:
            raise ValueError("exactly three distinct recovery watermark files are required")
        object.__setattr__(self, "watermarks", watermarks)
        object.__setattr__(self, "replicas", _resolve_replicas(watermarks, self.replicas))

    @contextmanager
    def _locked_heads(self, identity, required):
        heads, files = [], set()
        with ExitStack() as locked:
            for path in self.watermarks:
                try:
                    stat = path.stat()
                    key = stat.st_dev, stat.st_ino
                    if key in files:
                        raise ValueError("recovery watermarks must refer to distinct files")
                    files.add(key)
                    with ExitStack() as attempt:
                        db = attempt.enter_context(_connect_recovery_store(path, "recovery watermark"))
                        attempt.enter_context(write_transaction(db))
                        anchor = _read_anchor(db, identity)
                        locked.enter_context(attempt.pop_all())
                        heads.append((db, anchor))
                except (OSError, sqlite3.Error, AuthorityUnavailable):
                    continue
            if len(heads) < required:
                raise StateMismatch(f"operation requires {required} readable recovery watermarks")
            yield heads

    def publish(self, service):
        """Validate from the highest known receipt and persist every copy before committing."""
        _verify_live_paths(service, self.watermarks, self.replicas)
        with self._locked_heads(service._identity, 3) as heads, TemporaryDirectory() as work:
            image = Path(work) / "bundle.sqlite3"
            proposed = _prepare_publication(service, self.replicas, image, _highest_anchor(heads))
            _copy_anchor(heads, proposed)
        return proposed

    def restore_latest(self, provider_id, store_id, destination):
        """Repair the highest verified receipt across the reachable set before returning it."""
        with TemporaryDirectory() as work:
            image = Path(work) / "bundle.sqlite3"
            with self._locked_heads((provider_id, store_id), 2) as heads:
                anchor = _highest_anchor(heads)
                if anchor is None:
                    raise StateMismatch("recovery watermarks have no head for this authority")
                _copy_current(self.replicas, anchor, image)
                _copy_anchor(heads, anchor)
            return restore_recovery_bundle(image, anchor, destination)
