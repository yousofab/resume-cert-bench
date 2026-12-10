"""Replay matched storage losses against inline and independently anchored archives."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run_authority_redo_chain import local_state
from run_provider_authority import KEYS, STREAM, prepare
from resumecert import authority_checkpoint as checkpoint, authority_redo_chain as chain
from resumecert import recovery_archive as archive, recovery_catalog as catalog
from resumecert import revocable_delivery as delivery, terminal_evidence as evidence
from resumecert import witnessed_authority as witnessed
from resumecert.archive_transfer import connect
from resumecert.provider_authority import AuthorityUnavailable

POLICIES = ("inline_catalog", "anchored_one_copy", "anchored_two_copies")
EXPECTED = {
    "healthy": (6, 6, 6),
    "primary_missing": (None, None, 6),
    "primary_rolled_back": (3, None, 6),
    "primary_corrupt": (None, None, 6),
    "all_rolled_back": (3, None, None),
    "all_missing": (None, None, None),
    "freshness_unavailable": (None, None, None),
}


class Fixture:
    def __init__(self, root, policy, *, open_archive=None, after_first_publish=None):
        self.target = root / "ready"
        self.witness = root / "witness.sqlite3"
        self.source = root / "source.sqlite3"
        self.guard = root / "guard.sqlite3"
        self.index = root / "index.sqlite3"
        self.old = root / "index-old.sqlite3"
        self.inline = policy == POLICIES[0]
        self.replicas = tuple(root / name for name in ("primary-copy", "mirror-copy"))
        if self.inline:
            self.archive = catalog.RecoveryCatalog(self.index)
            with closing(connect(self.index)) as db:
                catalog.create_recovery_catalog(db)
        else:
            self.replicas = self.replicas[:POLICIES.index(policy)]
            for replica in self.replicas:
                replica.mkdir()
            if open_archive is None:
                self.archive = archive.ReplicatedRecoveryArchive(self.index, self.replicas)
                with closing(connect(self.index)) as db:
                    archive.create_recovery_watermark(db)
            else:
                self.archive = open_archive(self.index, self.replicas)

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
        with closing(connect(self.source)) as source, closing(connect(self.guard)) as guard:
            self.service.apply(first)
            first_proof = self.service.issue(first, KEYS["primary"], terminal=True)
            self.earlier = self.archive.publish(self.service)
            assert self.earlier.revision == 3
            with closing(connect(self.index)) as current, closing(connect(self.old)) as backup:
                current.backup(backup)
            if after_first_publish is not None:
                after_first_publish(self)
            second = self.service.reserve(source, guard, 2, STREAM)
            self.service.apply(second)
            second_proof = self.service.issue(second, KEYS["primary"], terminal=True)
        self.latest = self.archive.publish(self.service)
        assert self.latest.revision == 6
        self.original = local_state(self.service)
        self.dispatches = (first, second)
        self.proofs = (first_proof, second_proof)
        self.service.authority.path.unlink()
        self.witness.unlink()

    def damage_inline(self, scenario):
        if scenario in ("primary_missing", "all_missing", "freshness_unavailable"):
            self.index.unlink()
        elif scenario in ("primary_rolled_back", "all_rolled_back"):
            shutil.copyfile(self.old, self.index)
        elif scenario == "primary_corrupt":
            # Inject a damaged image without changing its trusted receipt.
            with closing(connect(self.index)) as db:
                db.execute("DROP TRIGGER recovery_head_forward_only")
                db.execute("UPDATE recovery_heads SET image=x'00'")

    def damage(self, scenario):
        if self.inline:
            self.damage_inline(scenario)
            return
        if scenario == "freshness_unavailable":
            self.index.unlink()
            return
        for number, replica in enumerate(self.replicas):
            current = archive._object_path(replica, self.latest)
            if scenario.startswith("all_") or (number == 0 and scenario.startswith("primary_")):
                if scenario.endswith("rolled_back"):
                    current.unlink()
                    assert archive._object_path(replica, self.earlier).is_file()
                elif scenario.endswith("missing"):
                    shutil.rmtree(replica)
                elif scenario.endswith("corrupt"):
                    data = current.read_bytes()
                    current.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))

    def restore(self):
        return self.archive.restore_latest(*self.service._identity, self.target)

    def confirm(self, restored):
        assert local_state(restored) == self.original
        confirmations = []
        with closing(connect(self.source)) as source, closing(connect(self.guard)) as guard:
            for request, (dispatch, expected) in enumerate(zip(self.dispatches, self.proofs), 1):
                proof = restored.issue(dispatch, KEYS["primary"], terminal=True)
                assert proof == expected
                confirmations.append(evidence.accept(source, guard, request, proof, KEYS))
                try:
                    restored.apply(dispatch)
                except delivery.DispatchDenied:
                    pass
                else:
                    raise AssertionError("an old dispatch could create an effect")
        assert confirmations == ["confirmed", "confirmed"]
        return confirmations


def run_case(root, policy, scenario):
    fixture = Fixture(root, policy)
    fixture.damage(scenario)
    expected = EXPECTED[scenario][POLICIES.index(policy)]
    try:
        restored = fixture.restore()
    except AuthorityUnavailable as error:
        assert expected is None and not fixture.target.exists()
        return {"policy": policy, "scenario": scenario, "restored": None,
                "confirmations": [], "failure": str(error)}
    state = local_state(restored)
    assert restored.verify_current() == state["revision"] == expected
    return {"policy": policy, "scenario": scenario, "restored": state,
            "confirmations": fixture.confirm(restored) if expected == 6 else [], "failure": None}


def result():
    runs = []
    for policy in POLICIES:
        for scenario in EXPECTED:
            with TemporaryDirectory() as work:
                runs.append(run_case(Path(work), policy, scenario))
    with TemporaryDirectory() as work:
        fixture = Fixture(Path(work), "anchored_two_copies")
        bundle_size = archive._object_path(fixture.replicas[0], fixture.latest).stat().st_size
        with closing(connect(fixture.index)) as db:
            ready_rows = db.execute("SELECT COUNT(*) FROM recovery_watermarks").fetchone()[0]
        shutil.copyfile(fixture.old, fixture.index)
        stale = fixture.restore().verify_current()
        assert stale == 3
    return {"schema": "resumecert-replicated-recovery-archive-v1", "runs": runs,
            "storage": {"one_image_bytes": bundle_size, "latest_copies": 2, "watermark_rows": ready_rows},
            "watermark_rollback_control": {"expected_current": 6, "restored": stale}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    output = json.dumps(result(), sort_keys=True, indent=2) + "\n"
    if args.check is None:
        print(output, end="")
    elif args.check.read_text() != output:
        parser.exit(1, "Replicated recovery archive results differ\n")
    else:
        print(f"Reproduced {len(POLICIES) * len(EXPECTED)} matched runs and the watermark rollback control")


if __name__ == "__main__":
    main()
