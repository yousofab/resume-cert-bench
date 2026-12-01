"""Compare offline recovery with and without a witnessed provider checkpoint."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run_authority_redo_chain import local_state
from run_provider_authority import KEYS, STREAM, prepare
from resumecert import authority_checkpoint as checkpoint, authority_redo_chain as chain
from resumecert import revocable_delivery as delivery, terminal_evidence as evidence
from resumecert import witnessed_authority as witnessed
from resumecert.archive_transfer import connect
from resumecert.provider_authority import AuthorityUnavailable, ProviderAuthority

CAPACITY = 4
POLICIES = {"bounded_redo": chain.BoundedRedoAuthority, "checkpoint_and_redo": checkpoint.CheckpointedAuthority}
SCENARIOS = ("backup_lag_2", "backup_lag_5", "same_revision_divergence", "unreadable_file", "provider_absent")


class Fixture:
    def __init__(self, root, policy):
        self.witness = root / "witness.sqlite3"
        self.source = root / "source.sqlite3"
        self.guard = root / "guard.sqlite3"
        self.export = root / "recovered.sqlite3"
        self.cls = POLICIES[policy]
        with closing(connect(self.witness)) as db:
            witnessed.create_witness(db)
            chain.create_redo_chain(db)
            if self.cls is checkpoint.CheckpointedAuthority:
                checkpoint.create_checkpoint_store(db)

        def enroll(authority):
            witnessed.enroll_fresh(authority, self.witness)
            return self.cls(authority, self.witness, CAPACITY)

        services, first = prepare(root, "retained_authority", authority_factory=enroll)
        self.service = services["primary"]
        self.path = self.service.authority.path
        self.backup1 = self.save(root / "revision1.backup")
        with closing(connect(self.source)) as source, closing(connect(self.guard)) as guard:
            self.service.apply(first)
            first_proof = self.service.issue(first, KEYS["primary"], terminal=True)
            second = self.service.reserve(source, guard, 2, STREAM)
            self.backup4 = self.save(root / "revision4.backup")
            self.service.apply(second)
            second_proof = self.service.issue(second, KEYS["primary"], terminal=True)
        self.dispatches = (first, second)
        self.proofs = (first_proof, second_proof)
        self.head = local_state(self.service)
        assert self.head["revision"] == 6

    def save(self, path):
        with self.service.authority._connect() as db, closing(connect(path)) as copy:
            db.backup(copy)
        return path

    def damage(self, scenario):
        if scenario == "backup_lag_2":
            shutil.copyfile(self.backup4, self.path)
        elif scenario == "backup_lag_5":
            shutil.copyfile(self.backup1, self.path)
        elif scenario == "same_revision_divergence":
            with closing(connect(self.path)) as db:
                db.execute("UPDATE handoff_effects SET payload='divergent test row'")
        elif scenario == "unreadable_file":
            self.path.write_bytes(b"fixture with no SQLite pages")
        elif scenario == "provider_absent":
            self.path.unlink()
        else:
            raise ValueError(f"unknown scenario: {scenario}")

    def original(self):
        return self.path.read_bytes() if self.path.exists() else None

    def rebuilt_service(self):
        authority = ProviderAuthority(self.export, *self.service._identity)
        return self.cls(authority, self.witness, CAPACITY)

    def verify_end_to_end(self, service):
        assert local_state(service) == self.head
        assert service.verify_current() == self.head["revision"]
        outcomes = []
        with closing(connect(self.source)) as source, closing(connect(self.guard)) as guard:
            for request, (dispatch, expected) in enumerate(zip(self.dispatches, self.proofs), 1):
                proof = service.issue(dispatch, KEYS["primary"], terminal=True)
                assert proof == expected
                outcomes.append(evidence.accept(source, guard, request, proof, KEYS))
                try:
                    service.apply(dispatch)
                except delivery.DispatchDenied:
                    pass
                else:
                    raise AssertionError("retired dispatch was admitted")
        assert outcomes == ["confirmed", "confirmed"]
        return outcomes

    def retained(self):
        with closing(connect(self.witness)) as db:
            revisions = [row[0] for row in db.execute("""
                SELECT revision FROM authority_redo_chain WHERE provider_id=? AND store_id=? ORDER BY revision
            """, self.service._identity)]
            image = None
            if self.cls is checkpoint.CheckpointedAuthority:
                image = db.execute("""
                    SELECT revision, length(image) FROM authority_checkpoints WHERE provider_id=? AND store_id=?
                """, self.service._identity).fetchone()
        assert revisions == [3, 4, 5, 6]
        if image is not None:
            assert image[0] == 5
        return {"redo_revisions": revisions, "checkpoint_revision": image[0] if image else None,
                "checkpoint_bytes": image[1] if image else 0}

    def crash_during_publication(self, fault):
        # Both child exit points operate on an isolated synthetic destination.
        script = """
import os
from pathlib import Path
import sys
from unittest.mock import patch
from resumecert.authority_checkpoint import CheckpointedAuthority
from resumecert.provider_authority import ProviderAuthority

provider, witness, target, store, when = sys.argv[1:]
service = CheckpointedAuthority(ProviderAuthority(Path(provider), "primary", store), Path(witness), 4)
publish = os.link

def abrupt_exit(source, destination):
    if when == "exit_after_publish":
        publish(source, destination)
    os._exit(73)

with patch("resumecert.authority_checkpoint.os.link", abrupt_exit):
    service.rebuild_into(Path(target))
"""
        child = subprocess.run(
            [sys.executable, "-c", script, str(self.path), str(self.witness), str(self.export),
             self.service.authority.store_id, fault],
            cwd=Path(__file__).resolve().parents[1], check=False, timeout=15,
        )
        assert child.returncode == 73
        return child.returncode


def matched_case(root, policy, scenario):
    fixture = Fixture(root, policy)
    fixture.damage(scenario)
    original = fixture.original()
    if policy == "bounded_redo":
        try:
            repair = fixture.service.recover()
        except AuthorityUnavailable:
            assert scenario != "backup_lag_2"
            replayed, status, confirmations = 0, "quarantined", []
            assert fixture.original() == original
        else:
            assert scenario == "backup_lag_2" and repair.replayed == 2
            replayed, status = repair.replayed, "recovered_in_place"
            confirmations = fixture.verify_end_to_end(fixture.service)
    else:
        repair = fixture.service.rebuild_into(fixture.export)
        assert repair == checkpoint.CheckpointRecovery(5, 6, 1)
        replayed, status = repair.replayed, "rebuilt"
        confirmations = fixture.verify_end_to_end(fixture.rebuilt_service())
        assert fixture.original() == original
    return {"policy": policy, "scenario": scenario, "status": status, "replayed": replayed,
            "verified_state": fixture.head if confirmations else None,
            "original_preserved": fixture.original() == original, "retained": fixture.retained(),
            "exported": fixture.export.exists(), "source_confirmations": confirmations}


def fault_case(root, fault):
    fixture = Fixture(root, "checkpoint_and_redo")
    fixture.damage("provider_absent")
    exit_code, unblocked = None, False
    if fault in ("exit_before_publish", "exit_after_publish"):
        exit_code = fixture.crash_during_publication(fault)
        assert fixture.export.exists() == (fault == "exit_after_publish")
    else:
        with closing(connect(fixture.witness)) as db:
            if fault == "corrupt_checkpoint":
                saved = db.execute("SELECT image FROM authority_checkpoints").fetchone()[0]
                corrupted = bytearray(saved)
                corrupted[-1] ^= 1
                db.execute("UPDATE authority_checkpoints SET image=?", (bytes(corrupted),))
                expected = "checkpoint bytes differ from their witness digest"
            else:
                saved = db.execute("SELECT * FROM authority_redo_chain WHERE revision=6").fetchone()
                db.execute("DELETE FROM authority_redo_chain WHERE revision=6")
                expected = "redo chain is incomplete"
        try:
            fixture.service.rebuild_into(fixture.export)
        except witnessed.StateMismatch as error:
            assert str(error) == expected
        else:
            raise AssertionError("damaged recovery data was published")
        assert not fixture.export.exists()
        with closing(connect(fixture.witness)) as db:
            if fault == "corrupt_checkpoint":
                db.execute("UPDATE authority_checkpoints SET image=?", (saved,))
            else:
                db.execute("INSERT INTO authority_redo_chain VALUES (?, ?, ?, ?, ?, ?)", saved)
    published_at_first = fixture.export.exists()
    if not published_at_first:
        assert fixture.service.rebuild_into(fixture.export) == checkpoint.CheckpointRecovery(5, 6, 1)
        unblocked = True
    assert not fixture.path.exists()
    return {"fault": fault, "exit_code": exit_code, "published_initially": published_at_first,
            "rebuild_on_retry": unblocked, "state": local_state(fixture.rebuilt_service()),
            "source_confirmations": fixture.verify_end_to_end(fixture.rebuilt_service())}


def result():
    matched, faults = [], []
    for policy in POLICIES:
        for scenario in SCENARIOS:
            with TemporaryDirectory() as directory:
                matched.append(matched_case(Path(directory), policy, scenario))
    for fault in ("corrupt_checkpoint", "missing_redo_suffix", "exit_before_publish", "exit_after_publish"):
        with TemporaryDirectory() as directory:
            faults.append(fault_case(Path(directory), fault))
    return {"schema": "resumecert-authority-checkpoint-v1", "redo_capacity": CAPACITY,
            "matched_runs": matched, "fault_runs": faults}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    data = result()
    output = json.dumps(data, indent=2, sort_keys=True) + "\n"
    if args.check is None:
        print(output, end="")
    elif args.check.read_text() != output:
        parser.exit(1, "Witnessed checkpoint results differ")
    else:
        print(f"Reproduced {len(data['matched_runs'])} matched and {len(data['fault_runs'])} fault runs")


if __name__ == "__main__":
    main()
