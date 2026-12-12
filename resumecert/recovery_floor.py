"""Use a separately retained checkpoint as the minimum accepted journal history."""
from dataclasses import asdict, dataclass, field
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from .journal_quorum import ReplicatedJournalRecoveryArchive, _verified_history
from .recovery_archive import _copy_current
from .recovery_bundle import RecoveryAnchor
from .recovery_journal import _entry_digest, _verify_local_receipts
from .witnessed_authority import StateMismatch


_FORMAT = "resumecert-portable-recovery-checkpoint/v1"


def _checkpoint_rows(history):
    return [{"anchor": asdict(anchor), "digest": digest} for anchor, digest in history]


def _canonical_json(data):
    return json.dumps(data, ensure_ascii=True, separators=(",", ":"), sort_keys=True).encode("ascii")


def _checkpoint_bytes(history):
    return _canonical_json({"format": _FORMAT, "entries": _checkpoint_rows(history)})


def _load_checkpoint(payload, trusted_pin):
    if (type(payload) is not bytes or type(trusted_pin) is not str
            or sha256(payload).hexdigest() != trusted_pin):
        raise StateMismatch("recovery checkpoint does not match the independent pin")
    try:
        rows = json.loads(payload)["entries"]
        history = tuple((RecoveryAnchor(**item["anchor"]), item["digest"]) for item in rows)
    except (KeyError, TypeError, ValueError) as error:
        raise StateMismatch("invalid recovery checkpoint format") from error
    if not history or _checkpoint_bytes(history) != payload:
        raise StateMismatch("invalid recovery checkpoint format")

    identity = history[0][0].provider_id, history[0][0].store_id
    parent, previous_revision = "", 0
    for anchor, digest in history:
        if ((anchor.provider_id, anchor.store_id) != identity or anchor.revision <= previous_revision
                or digest != _entry_digest(anchor, parent)):
            raise StateMismatch("recovery checkpoint has a broken receipt chain")
        parent, previous_revision = digest, anchor.revision
    return history


def export_recovery_checkpoint(archive, provider_id, store_id):
    """Return canonical checkpoint bytes and the digest to retain independently."""
    identity = provider_id, store_id
    with TemporaryDirectory() as work, archive._locked_heads(identity, 0) as heads:
        with archive._locked_journals(identity, 3) as observed:
            history = archive._select_history(identity, observed)
            if not history or any(entries != history for _, entries in observed):
                raise StateMismatch("checkpoint export requires a matching history in all three journals")
            anchor, _ = history[-1]
            _verify_local_receipts(heads, anchor)
            _copy_current(archive.replicas, anchor, Path(work) / "bundle.sqlite3")
            payload = _checkpoint_bytes(history)
    return payload, sha256(payload).hexdigest()


@dataclass(frozen=True, slots=True)
class CheckpointedJournalRecoveryArchive(ReplicatedJournalRecoveryArchive):
    """Require a separately pinned history in publication and recovery."""

    checkpoint: bytes = field(repr=False)
    trusted_pin: str
    _floor: tuple[tuple[RecoveryAnchor, str], ...] = field(init=False, repr=False)

    def __post_init__(self):
        ReplicatedJournalRecoveryArchive.__post_init__(self)
        object.__setattr__(self, "_floor", _load_checkpoint(self.checkpoint, self.trusted_pin))

    def _select_history(self, identity, observed):
        anchor, _ = self._floor[-1]
        if (anchor.provider_id, anchor.store_id) != identity:
            raise StateMismatch("recovery checkpoint belongs to a different authority")
        return _verified_history(observed, self._floor)
