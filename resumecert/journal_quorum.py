"""Recover a verified publication history from three fixed journal copies."""
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from .archive_transfer import write_transaction
from .provider_authority import AuthorityUnavailable
from .recovery_archive import _copy_current, _prepare_publication, _verify_live_paths
from .recovery_bundle import restore_recovery_bundle
from .recovery_catalog import _connect_recovery_store
from .recovery_journal import _append_entry, _entry_digest, _read_entries, _verify_local_receipts
from .recovery_watermarks import RedundantRecoveryArchive, _copy_anchor
from .witnessed_authority import StateMismatch


def _file_id(path):
    stat = path.stat()
    return stat.st_dev, stat.st_ino


def _verified_history(observed, trusted=()):
    histories = [history for _, history in observed]
    histories.append(trusted)
    longest = max(histories, key=len)
    if any(history != longest[:len(history)] for history in histories):
        raise StateMismatch("recovery journal histories diverge")
    return longest


def _write_history(observed, history):
    for db, previous in observed:
        parent = previous[-1][1] if previous else ""
        for anchor, digest in history[len(previous):]:
            _append_entry(db, anchor, parent)
            parent = digest


@dataclass(frozen=True, slots=True)
class ReplicatedJournalRecoveryArchive(RedundantRecoveryArchive):
    """Require three journals for publication and two for verified recovery."""

    journals: tuple[Path, Path, Path]

    def __post_init__(self):
        RedundantRecoveryArchive.__post_init__(self)
        journals = tuple(sorted(Path(path).resolve() for path in self.journals))
        if len(journals) != 3 or len(set(journals)) != 3:
            raise ValueError("exactly three distinct recovery journal files are required")
        if any(path in self.watermarks or any(path.is_relative_to(root) for root in self.replicas)
               for path in journals):
            raise ValueError("recovery journals require paths separate from receipts and archives")
        object.__setattr__(self, "journals", journals)

    @contextmanager
    def _locked_journals(self, identity, required):
        observed, files = [], set()
        for path in self.watermarks:
            try:
                files.add(_file_id(path))
            except OSError:
                continue
        with ExitStack() as locked:
            for path in self.journals:
                try:
                    file_id = _file_id(path)
                    if file_id in files:
                        raise ValueError("recovery journals must refer to distinct files")
                    files.add(file_id)
                    with ExitStack() as attempt:
                        db = attempt.enter_context(_connect_recovery_store(path, "recovery journal"))
                        attempt.enter_context(write_transaction(db))
                        history = tuple(_read_entries(db, identity))
                        locked.enter_context(attempt.pop_all())
                        observed.append((db, history))
                except (OSError, sqlite3.Error, AuthorityUnavailable):
                    continue
            if len(observed) < required:
                raise StateMismatch(f"operation requires {required} valid recovery journals")
            yield observed

    def _select_history(self, identity, observed):
        return _verified_history(observed)

    def publish(self, service):
        """Check all journal histories and commit verified images before updating receipts."""
        _verify_live_paths(service, (*self.watermarks, *self.journals), self.replicas)
        identity = service._identity
        with self._locked_heads(identity, 3) as heads, TemporaryDirectory() as work:
            image = Path(work) / "bundle.sqlite3"
            with self._locked_journals(identity, 3) as observed:
                history = self._select_history(identity, observed)
                current, parent = history[-1] if history else (None, "")
                _verify_local_receipts(heads, current)
                proposed = _prepare_publication(service, self.replicas, image, current)
                if proposed != current:
                    history += ((proposed, _entry_digest(proposed, parent)),)
                _write_history(observed, history)
            _copy_anchor(heads, proposed)
        return proposed

    def restore_latest(self, provider_id, store_id, destination):
        """Restore the longest compatible history and repair its reachable prefixes."""
        identity = provider_id, store_id
        with TemporaryDirectory() as work:
            image = Path(work) / "bundle.sqlite3"
            with self._locked_heads(identity, 0) as heads:
                with self._locked_journals(identity, 2) as observed:
                    history = self._select_history(identity, observed)
                    if not history:
                        raise StateMismatch("recovery journals have no head for this authority")
                    anchor, _ = history[-1]
                    _verify_local_receipts(heads, anchor)
                    _copy_current(self.replicas, anchor, image)
                    _write_history(observed, history)
                _copy_anchor(heads, anchor)
            return restore_recovery_bundle(image, anchor, destination)
