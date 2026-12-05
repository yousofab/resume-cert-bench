"""Compare live-witness recovery and recovery pinned outside the lost files."""
import argparse
from contextlib import closing
from dataclasses import asdict
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run_authority_redo_chain import local_state
from run_provider_authority import KEYS, STREAM, prepare
from resumecert import authority_checkpoint as checkpoint, authority_redo_chain as chain
from resumecert import recovery_bundle as archive
from resumecert import revocable_delivery as delivery, terminal_evidence as evidence
from resumecert import witnessed_authority as witnessed
from resumecert.archive_transfer import connect
from resumecert.provider_authority import AuthorityUnavailable, ProviderAuthority

POLICIES = ("live_witness", "independently_pinned_bundle")
SCENARIOS = ("healthy", "both_live_files_missing", "joint_rollback", "shared_redo_missing",
             "stale_bundle_substitution", "corrupted_bundle")


class Fixture:
    def __init__(self, root):
        self.witness = root / "witness.sqlite3"
        self.source = root / "source.sqlite3"
        self.guard = root / "guard.sqlite3"
        self.target = root / "restored"
        self.bundle_dir = root / "archive"
        self.bundle_dir.mkdir()
        self.pin_dir = root / "pin"
        self.pin_dir.mkdir()
        with closing(connect(self.witness)) as db:
            witnessed.create_witness(db)
            chain.create_redo_chain(db)
            checkpoint.create_checkpoint_store(db)
            checkpoint.create_fallback_checkpoint_store(db)

        def enroll(authority):
            witnessed.enroll_fresh(authority, self.witness)
            return checkpoint.OverlappingCheckpointAuthority(authority, self.witness, 4)

        services, first = prepare(root, "retained_authority", authority_factory=enroll)
        self.service = services["primary"]
        self.provider = self.service.authority.path
        with closing(connect(self.source)) as source, closing(connect(self.guard)) as guard:
            self.service.apply(first)
            first_proof = self.service.issue(first, KEYS["primary"], terminal=True)
            self.record(3)
            for path in (self.provider, self.witness):
                with closing(connect(path)) as db, closing(connect(path.with_suffix(".before"))) as before:
                    db.backup(before)
            second = self.service.reserve(source, guard, 2, STREAM)
            self.service.apply(second)
            second_proof = self.service.issue(second, KEYS["primary"], terminal=True)
        self.dispatches = (first, second)
        self.proofs = (first_proof, second_proof)
        self.head = local_state(self.service)
        assert self.head["revision"] == 6
        self.record(6)

    def record(self, revision):
        anchor = archive.export_recovery_bundle(self.service, self.bundle(revision))
        assert anchor.revision == revision
        self.pin(revision).write_text(json.dumps(asdict(anchor), sort_keys=True, separators=(",", ":")))

    def bundle(self, revision):
        return self.bundle_dir / f"capture-{revision}.sqlite3"

    def pin(self, revision):
        return self.pin_dir / f"anchor-{revision}.json"

    def inject(self, scenario):
        if scenario == "joint_rollback":
            for path in (self.provider, self.witness):
                shutil.copyfile(path.with_suffix(".before"), path)
        elif scenario == "shared_redo_missing":
            self.provider.unlink()
            with closing(connect(self.witness)) as db:
                db.execute("DELETE FROM authority_redo_chain WHERE revision=6")
        elif scenario != "healthy":
            self.provider.unlink()
            self.witness.unlink()
        if scenario == "corrupted_bundle":
            latest = self.bundle(6)
            data = latest.read_bytes()
            latest.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))

    def recover(self, policy, *, bundle_revision=6, anchor_revision=6):
        if policy == "live_witness":
            path = self.target.with_suffix(".sqlite3")
            self.service.rebuild_into(path)
            return checkpoint.OverlappingCheckpointAuthority(
                ProviderAuthority(path, *self.service._identity), self.witness, 4)
        pin = archive.RecoveryAnchor(**json.loads(self.pin(anchor_revision).read_text()))
        return archive.restore_recovery_bundle(self.bundle(bundle_revision), pin, self.target)

    def confirm(self, candidate):
        assert local_state(candidate) == self.head and candidate.verify_current() == 6
        confirmations = []
        with closing(connect(self.source)) as source, closing(connect(self.guard)) as guard:
            for request, (dispatch, expected) in enumerate(zip(self.dispatches, self.proofs), 1):
                proof = candidate.issue(dispatch, KEYS["primary"], terminal=True)
                assert proof == expected
                confirmations.append(evidence.accept(source, guard, request, proof, KEYS))
                try:
                    candidate.apply(dispatch)
                except delivery.DispatchDenied:
                    pass
                else:
                    raise AssertionError("an old dispatch could create an effect")
        assert confirmations == ["confirmed", "confirmed"]
        return confirmations


def run_case(root, policy, scenario):
    fixture = Fixture(root)
    fixture.inject(scenario)
    package_revision = 3 if scenario == "stale_bundle_substitution" else 6
    try:
        candidate = fixture.recover(policy, bundle_revision=package_revision)
    except AuthorityUnavailable as error:
        assert not fixture.target.exists() and not fixture.target.with_suffix(".sqlite3").exists()
        return {"policy": policy, "scenario": scenario, "published_revision": None,
                "source_confirmations": [], "verified_state": None, "failure": str(error)}
    revision = candidate.verify_current()
    if revision != fixture.head["revision"]:
        assert (policy, scenario, revision) == ("live_witness", "joint_rollback", 3)
        confirmations = []
    else:
        confirmations = fixture.confirm(candidate)
    return {"policy": policy, "scenario": scenario, "published_revision": revision,
            "source_confirmations": confirmations, "verified_state": local_state(candidate), "failure": None}


def result():
    runs = []
    for policy in POLICIES:
        for scenario in SCENARIOS:
            with TemporaryDirectory() as work:
                row = run_case(Path(work), policy, scenario)
                expected = (
                    6 if policy == "live_witness" and scenario == "healthy" else
                    3 if policy == "live_witness" and scenario == "joint_rollback" else
                    6 if policy == "independently_pinned_bundle" and scenario in SCENARIOS[:4] else None
                )
                assert row["published_revision"] == expected
                runs.append(row)
    with TemporaryDirectory() as work:
        independent = Fixture(Path(work))
        sizes = {"bundle_bytes": independent.bundle(6).stat().st_size,
                 "anchor_bytes": independent.pin(6).stat().st_size}
        independent.inject("both_live_files_missing")
        earlier = independent.recover("independently_pinned_bundle", bundle_revision=3, anchor_revision=3)
        # A stale trust root can vouch for a stale image. Keep this explicit.
        observed = earlier.verify_current()
        assert observed == 3
        control = {"earlier_anchor": 3, "expected_latest": 6, "published_revision": observed}
    return {"schema": "resumecert-pinned-recovery-bundle-v1", "runs": runs, "sizes": sizes,
            "stale_anchor_control": control}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    data = result()
    output = json.dumps(data, sort_keys=True, indent=2) + "\n"
    if args.check is None:
        print(output, end="")
    elif args.check.read_text() != output:
        parser.exit(1, "Pinned recovery bundle results differ\n")
    else:
        print(f"Reproduced {len(data['runs'])} matched runs and the stale-anchor control")


if __name__ == "__main__":
    main()
