"""Verify interrupted receipt commits, read repair, and missing domains."""
from contextlib import closing
from dataclasses import replace
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from resumecert import authority_checkpoint as checkpoint, authority_redo_chain as chain
from resumecert import recovery_archive as archive, recovery_watermarks as redundant
from resumecert import revocable_delivery as delivery, witnessed_authority as witnessed
from resumecert.archive_transfer import connect
from resumecert.effect_delivery import Notice
from resumecert.provider_authority import ProviderAuthority, create_authority


class RedundantRecoveryWatermarksTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.authority = ProviderAuthority(self.root / "provider.sqlite3", "primary", "fixture")
        self.witness = self.root / "witness.sqlite3"
        self.stores = tuple(self.root / f"{letter}.sqlite3" for letter in ("a", "b", "c"))
        self.replicas = (self.root / "primary-copy", self.root / "mirror-copy")
        for path in self.replicas:
            path.mkdir()
        with closing(connect(self.authority.path)) as db:
            create_authority(db, "primary", "fixture")
        with closing(connect(self.witness)) as db:
            witnessed.create_witness(db)
            chain.create_redo_chain(db)
            checkpoint.create_checkpoint_store(db)
            checkpoint.create_fallback_checkpoint_store(db)
        for path in self.stores:
            with closing(connect(path)) as db:
                archive.create_recovery_watermark(db)
        witnessed.enroll_fresh(self.authority, self.witness)
        self.service = checkpoint.OverlappingCheckpointAuthority(self.authority, self.witness, 4)
        self.archive = redundant.RedundantRecoveryArchive(self.stores, self.replicas)

    def register(self, number):
        notice = Notice(f"operation:{number}", "inert fixture")
        with self.service._session(("register", notice, None)) as (db, _):
            delivery._register_in_transaction(db, notice)

    def revisions(self):
        result = []
        for path in self.stores:
            with closing(connect(path)) as db:
                result.append(archive._read_anchor(db, ("primary", "fixture")).revision)
        return result

    def restore(self, name):
        return self.archive.restore_latest("primary", "fixture", self.root / name)

    def test_each_of_three_individual_rollbacks_recovers_and_repairs(self):
        self.register(1)
        self.archive.publish(self.service)
        prior = self.root / "previous"
        shutil.copyfile(self.stores[0], prior)
        self.register(2)
        self.archive.publish(self.service)
        for index, path in enumerate(self.stores):
            with self.subTest(watermark=path.name):
                shutil.copyfile(prior, path)
                self.assertEqual(self.restore(f"out-{index}").verify_current(), 2)
                self.assertEqual(self.revisions(), [2, 2, 2])

    def test_degraded_recovery_and_strict_publication(self):
        self.register(1)
        self.archive.publish(self.service)
        self.register(2)
        self.stores[0].unlink()
        with self.assertRaisesRegex(witnessed.StateMismatch, "requires 3"):
            self.archive.publish(self.service)
        self.assertEqual(self.restore("degraded").verify_current(), 1)
        self.stores[1].unlink()
        with self.assertRaisesRegex(witnessed.StateMismatch, "requires 2"):
            self.restore("unavailable")
        self.assertFalse((self.root / "unavailable").exists())

    def test_process_exit_after_one_commit_is_completed_by_read_repair(self):
        self.register(1)
        self.archive.publish(self.service)
        prior = self.root / "previous"
        shutil.copyfile(self.stores[0], prior)
        self.register(2)
        script = """
import os
from contextlib import contextmanager
from pathlib import Path
import sys
from resumecert import recovery_watermarks as redundant
from resumecert.authority_checkpoint import OverlappingCheckpointAuthority
from resumecert.provider_authority import ProviderAuthority

provider, witness, a, b, c, primary, mirror = map(Path, sys.argv[1:])
open_store = redundant._connect_recovery_store

def before_commit(statement):
    if statement == "COMMIT":
        os._exit(79)

@contextmanager
def instrumented(path, description):
    with open_store(path, description) as db:
        if path == b:
            db.set_trace_callback(before_commit)
        yield db

redundant._connect_recovery_store = instrumented
service = OverlappingCheckpointAuthority(ProviderAuthority(provider, "primary", "fixture"), witness, 4)
redundant.RedundantRecoveryArchive((a, b, c), (primary, mirror)).publish(service)
"""
        paths = (self.authority.path, self.witness, *self.stores, *self.replicas)
        child = subprocess.run(
            [sys.executable, "-c", script, *map(str, paths)],
            cwd=Path(__file__).resolve().parents[1], check=False, timeout=15,
        )
        self.assertEqual(child.returncode, 79)
        self.assertEqual(self.revisions(), [1, 1, 2])
        self.assertEqual(self.restore("repaired").verify_current(), 2)
        self.assertEqual(self.revisions(), [2, 2, 2])
        shutil.copyfile(prior, self.stores[2])
        self.assertEqual(self.restore("second-restore").verify_current(), 2)
        self.assertEqual(self.revisions(), [2, 2, 2])

    def test_conflicting_equal_revision_refuses_even_with_two_matching_heads(self):
        self.register(1)
        pin = self.archive.publish(self.service)
        last = self.stores[-1]
        last.unlink()
        with closing(connect(last)) as db:
            archive.create_recovery_watermark(db)
            archive._write_anchor(db, replace(pin, state_digest="0" * 64))
        with self.assertRaisesRegex(witnessed.StateMismatch, "same revision"):
            self.restore("conflicting")
        self.assertFalse((self.root / "conflicting").exists())

    def test_hardlinked_watermarks_are_not_counted_as_independent(self):
        self.register(1)
        self.archive.publish(self.service)
        self.stores[1].unlink()
        os.link(self.stores[0], self.stores[1])
        with self.assertRaisesRegex(ValueError, "distinct files"):
            self.restore("aliased")
        self.assertFalse((self.root / "aliased").exists())
