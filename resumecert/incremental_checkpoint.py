"""Archive checkpoint suffixes between geometrically spaced full checkpoints."""
from hashlib import sha256
import json
import re

from .automatic_recovery import AutomaticCheckpointArchive, _read_checkpoint, _store_checkpoint
from .recovery_floor import _FORMAT, _canonical_json, _checkpoint_rows, _load_checkpoint
from .witnessed_authority import StateMismatch


_DELTA_FORMAT = "resumecert-recovery-checkpoint-suffix/v1"


def _read_suffix(payload):
    try:
        data = json.loads(payload)
    except ValueError as error:
        raise StateMismatch("invalid archived checkpoint object") from error
    if not isinstance(data, dict):
        raise StateMismatch("invalid archived checkpoint object")
    if data.get("format") != _DELTA_FORMAT:
        return None
    parent, rows = data.get("parent"), data.get("entries")
    if (set(data) != {"format", "parent", "entries"}
            or type(parent) is not str or re.fullmatch(r"[a-f0-9]{64}", parent) is None
            or not isinstance(rows, list) or not rows or _canonical_json(data) != payload):
        raise StateMismatch("invalid archived checkpoint suffix")
    return parent, rows


def _materialize_checkpoint(replicas, tip, *, payload=None, read_checkpoint=None):
    """Resolve each hash independently, starting at the pin and ending at a full checkpoint."""
    read_checkpoint = _read_checkpoint if read_checkpoint is None else read_checkpoint
    digest, suffixes = tip, []
    if payload is None:
        payload = read_checkpoint(replicas, digest)
    while True:
        suffix = _read_suffix(payload)
        if suffix is None:
            break
        digest, rows = suffix
        suffixes.append(rows)
        payload = read_checkpoint(replicas, digest)
    if not suffixes:
        return payload
    rows = _checkpoint_rows(_load_checkpoint(payload, digest))
    for suffix in reversed(suffixes):
        rows.extend(suffix)
    return _canonical_json({"format": _FORMAT, "entries": rows})


class IncrementalCheckpointArchive(AutomaticCheckpointArchive):
    """Keep the automatic publication pin while storing only new rows between full checkpoints."""

    __slots__ = ()

    def _pinned_archive(self, pin):
        payload = _materialize_checkpoint(self.replicas, pin)
        return self._protected(payload, sha256(payload).hexdigest())

    def _persist_publication_checkpoint(self, prior_pin, prior_history, history, payload, digest):
        previous, current = len(prior_history), len(history)
        if prior_history != history[:previous]:
            raise StateMismatch("published checkpoint does not extend the independent pin")
        if previous.bit_length() != current.bit_length():
            return super()._persist_publication_checkpoint(prior_pin, prior_history, history, payload, digest)

        # A new suffix depends on this chain. Require an intact path in every archive.
        for root in self.replicas:
            _materialize_checkpoint((root,), prior_pin)
        if previous == current:
            return prior_pin
        payload = _canonical_json({"format": _DELTA_FORMAT, "parent": prior_pin,
                                   "entries": _checkpoint_rows(history[previous:])})
        pin = sha256(payload).hexdigest()
        _store_checkpoint(self.replicas, payload, pin)
        return pin
