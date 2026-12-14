"""Rebuild receipt history from a flat manifest of power-of-two blocks."""
from hashlib import sha256
import json
import re

from .automatic_recovery import _read_checkpoint, _store_checkpoint
from .incremental_checkpoint import IncrementalCheckpointArchive, _materialize_checkpoint
from .recovery_floor import _FORMAT, _canonical_json, _checkpoint_rows
from .witnessed_authority import StateMismatch


_MANIFEST_FORMAT = "resumecert-recovery-checkpoint-block-index/v1"
_BLOCK_FORMAT = "resumecert-recovery-checkpoint-block/v1"


def _read_manifest(payload):
    try:
        data = json.loads(payload)
    except ValueError as error:
        raise StateMismatch("invalid archived checkpoint object") from error
    if not isinstance(data, dict):
        raise StateMismatch("invalid archived checkpoint object")
    if data.get("format") != _MANIFEST_FORMAT:
        return None
    blocks = data.get("blocks")
    if (set(data) != {"format", "blocks"} or not isinstance(blocks, list)
            or len(blocks) < 2 or _canonical_json(data) != payload):
        raise StateMismatch("invalid checkpoint block manifest")
    result = []
    for ref in blocks:
        if not isinstance(ref, list) or len(ref) != 2:
            raise StateMismatch("invalid checkpoint block reference")
        count, digest = ref
        if (type(count) is not int or count < 1 or count & (count - 1)
                or (result and count >= result[-1][0])
                or type(digest) is not str or re.fullmatch(r"[a-f0-9]{64}", digest) is None):
            raise StateMismatch("invalid checkpoint block reference")
        result.append((count, digest))
    return tuple(result)


def _read_block(payload, count, block_format):
    try:
        data = json.loads(payload)
    except ValueError as error:
        raise StateMismatch("invalid checkpoint block") from error
    if (not isinstance(data, dict) or set(data) != {"format", "entries"}
            or data["format"] != block_format or not isinstance(data["entries"], list)
            or len(data["entries"]) != count or _canonical_json(data) != payload):
        raise StateMismatch("invalid checkpoint block")
    return data["entries"]


def _materialize_blocks(replicas, pin, *, read_checkpoint=None):
    read_checkpoint = _read_checkpoint if read_checkpoint is None else read_checkpoint
    payload = read_checkpoint(replicas, pin)
    blocks = _read_manifest(payload)
    if blocks is None:
        return _materialize_checkpoint(replicas, pin, payload=payload, read_checkpoint=read_checkpoint)
    rows = []
    for count, digest in blocks:
        block_format = _BLOCK_FORMAT if rows else _FORMAT
        rows.extend(_read_block(read_checkpoint(replicas, digest), count, block_format))
    return _canonical_json({"format": _FORMAT, "entries": rows})


def _dyadic_sizes(length):
    while length:
        size = 1 << (length.bit_length() - 1)
        yield size
        length -= size


class DyadicCheckpointArchive(IncrementalCheckpointArchive):
    """Keep the independent pin and reduce checkpoint reads with immutable blocks."""

    __slots__ = ()

    def _pinned_archive(self, pin):
        payload = _materialize_blocks(self.replicas, pin)
        return self._protected(payload, sha256(payload).hexdigest())

    def _persist_publication_checkpoint(self, prior_pin, prior_history, history, payload, digest):
        previous, current = len(prior_history), len(history)
        if prior_history != history[:previous]:
            raise StateMismatch("published checkpoint does not extend the independent pin")
        if previous == current:
            for root in self.replicas:
                _materialize_blocks((root,), prior_pin)
            return prior_pin
        if current.bit_count() == 1:
            _store_checkpoint(self.replicas, payload, digest)
            return digest

        old_refs = set(_read_manifest(_read_checkpoint(self.replicas, prior_pin)) or ())
        offset, refs = 0, []
        for count in _dyadic_sizes(current):
            block_format = _BLOCK_FORMAT if offset else _FORMAT
            block = _canonical_json({"format": block_format,
                                     "entries": _checkpoint_rows(history[offset:offset + count])})
            block_digest = sha256(block).hexdigest()
            ref = count, block_digest
            if ref in old_refs or block_digest == prior_pin:
                for root in self.replicas:
                    _read_checkpoint((root,), block_digest)
            else:
                _store_checkpoint(self.replicas, block, block_digest)
            refs.append(ref)
            offset += count
        manifest = _canonical_json({"format": _MANIFEST_FORMAT, "blocks": refs})
        pin = sha256(manifest).hexdigest()
        _store_checkpoint(self.replicas, manifest, pin)
        return pin
