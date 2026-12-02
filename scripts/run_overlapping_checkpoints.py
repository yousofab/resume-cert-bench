"""Compare single, uncoordinated double, and overlapping checkpoint retention."""
import argparse
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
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


class TwoAtOriginalCadence(checkpoint.OverlappingCheckpointAuthority):
    """Storage-matched control that keeps the original seal cadence."""

    @property
    def _seal_interval(self):
        return self.capacity


POLICIES = {
    "single_checkpoint": checkpoint.CheckpointedAuthority,
    "two_at_original_cadence": TwoAtOriginalCadence,
    "two_with_overlap": checkpoint.OverlappingCheckpointAuthority,
}
SCENARIOS = (
    "healthy",
    "latest_missing",
    "latest_bitflip",
    "latest_logically_wrong",
    "both_damaged",
    "shared_redo_missing",
    "older_prefix_missing_with_good_latest",
    "older_prefix_missing_with_bad_latest",
)
HEALTHY_LATEST = ("healthy", "older_prefix_missing_with_good_latest")
LATEST_UNUSABLE = ("latest_missing", "latest_bitflip", "latest_logically_wrong")


class Fixture:
    def __init__(self, root, policy):
        self.target = root / "recovered.sqlite3"
        self.witness = root / "witness.sqlite3"
        self.source = root / "source.sqlite3"
        self.guard = root / "guard.sqlite3"
        self.cls = POLICIES[policy]
        self.has_previous_slot = issubclass(self.cls, checkpoint.OverlappingCheckpointAuthority)
        with closing(connect(self.witness)) as db:
            witnessed.create_witness(db)
            chain.create_redo_chain(db)
            checkpoint.create_checkpoint_store(db)
            if self.has_previous_slot:
                checkpoint.create_fallback_checkpoint_store(db)

        def enroll(authority):
            witnessed.enroll_fresh(authority, self.witness)
            return self.cls(authority, self.witness, CAPACITY)

        services, first = prepare(root, "retained_authority", authority_factory=enroll)
        self.service = services["primary"]
        with closing(connect(self.source)) as source, closing(connect(self.guard)) as guard:
            self.service.apply(first)
            first_proof = self.service.issue(first, KEYS["primary"], terminal=True)
            second = self.service.reserve(source, guard, 2, STREAM)
            self.service.apply(second)
            second_proof = self.service.issue(second, KEYS["primary"], terminal=True)
        self.dispatches = (first, second)
        self.proofs = (first_proof, second_proof)
        self.head = local_state(self.service)
        assert self.head["revision"] == 6
        self.service.authority.path.unlink()

    def retained(self):
        with closing(connect(self.witness)) as db:
            rows = db.execute("""
                SELECT revision,length(image) FROM authority_checkpoints WHERE provider_id=? AND store_id=?
            """, self.service._identity).fetchall()
            if self.has_previous_slot:
                rows.extend(db.execute("""
                    SELECT revision,length(image) FROM authority_previous_checkpoints
                    WHERE provider_id=? AND store_id=?
                """, self.service._identity).fetchall())
            redo = [row[0] for row in db.execute("""
                SELECT revision FROM authority_redo_chain WHERE provider_id=? AND store_id=? ORDER BY revision
            """, self.service._identity)]
        return {"checkpoint_revisions": sorted(row[0] for row in rows),
                "checkpoint_bytes": sum(row[1] for row in rows), "redo_revisions": redo}

    def inject(self, scenario):
        with closing(connect(self.witness)) as db:
            if scenario == "latest_missing":
                db.execute("DELETE FROM authority_checkpoints")
            elif scenario in ("latest_bitflip", "both_damaged", "older_prefix_missing_with_bad_latest"):
                raw = db.execute("SELECT image FROM authority_checkpoints").fetchone()[0]
                broken = raw[:-1] + bytes([raw[-1] ^ 1])
                db.execute("UPDATE authority_checkpoints SET image=?", (broken,))
            elif scenario == "latest_logically_wrong":
                raw = db.execute("SELECT image FROM authority_checkpoints").fetchone()[0]
                scratch = self.target.with_name("altered.sqlite3")
                scratch.write_bytes(raw)
                with closing(connect(scratch)) as image:
                    image.execute("UPDATE handoff_effects SET payload='modified after sealing'")
                raw = scratch.read_bytes()
                db.execute("UPDATE authority_checkpoints SET image=?, image_digest=?",
                           (raw, sha256(raw).hexdigest()))
            if scenario == "both_damaged" and self.has_previous_slot:
                db.execute("UPDATE authority_previous_checkpoints SET image=x'00'")
            if scenario == "shared_redo_missing":
                db.execute("DELETE FROM authority_redo_chain WHERE revision=6")
            if scenario in ("older_prefix_missing_with_good_latest", "older_prefix_missing_with_bad_latest"):
                db.execute("DELETE FROM authority_redo_chain WHERE revision=4")

    def confirm(self):
        output = self.cls(ProviderAuthority(self.target, *self.service._identity), self.witness, CAPACITY)
        assert output.verify_current() == 6 and local_state(output) == self.head
        confirmations = []
        with closing(connect(self.source)) as source, closing(connect(self.guard)) as guard:
            for request, (dispatch, expected) in enumerate(zip(self.dispatches, self.proofs), 1):
                proof = output.issue(dispatch, KEYS["primary"], terminal=True)
                assert proof == expected
                confirmations.append(evidence.accept(source, guard, request, proof, KEYS))
                try:
                    output.apply(dispatch)
                except delivery.DispatchDenied:
                    pass
                else:
                    raise AssertionError("retired dispatch could create an effect")
        assert confirmations == ["confirmed", "confirmed"]
        return confirmations


def run_case(root, policy, scenario):
    fixture = Fixture(root, policy)
    retained = fixture.retained()
    expected = {"single_checkpoint": [5], "two_at_original_cadence": [1, 5], "two_with_overlap": [3, 5]}
    assert retained["checkpoint_revisions"] == expected[policy]
    assert retained["redo_revisions"] == [3, 4, 5, 6]
    fixture.inject(scenario)
    preferred = scenario in HEALTHY_LATEST
    fallback = policy == "two_with_overlap" and scenario in LATEST_UNUSABLE
    try:
        rebuilt = fixture.service.rebuild_into(fixture.target)
    except AuthorityUnavailable as error:
        assert not preferred and not fallback
        assert not fixture.target.exists()
        selected, replayed, confirmation, failure = None, 0, [], str(error)
    else:
        assert preferred or fallback
        assert rebuilt == (checkpoint.CheckpointRecovery(3, 6, 3) if fallback
                           else checkpoint.CheckpointRecovery(5, 6, 1))
        selected, replayed, confirmation, failure = rebuilt.checkpoint_revision, rebuilt.replayed, fixture.confirm(), None
    assert not fixture.service.authority.path.exists()
    return {"policy": policy, "scenario": scenario, "retained_before_fault": retained,
            "selected_checkpoint": selected, "replayed": replayed, "failure": failure,
            "source_confirmations": confirmation, "verified_state": fixture.head if confirmation else None}


def result():
    runs = []
    for policy in POLICIES:
        for scenario in SCENARIOS:
            with TemporaryDirectory() as directory:
                runs.append(run_case(Path(directory), policy, scenario))
    return {"schema": "resumecert-overlapping-checkpoints-v1", "redo_capacity": CAPACITY, "runs": runs}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    data = result()
    output = json.dumps(data, sort_keys=True, indent=2) + "\n"
    if args.check is None:
        print(output, end="")
    elif args.check.read_text() != output:
        parser.exit(1, "Overlapping checkpoint results differ\n")
    else:
        print(f"Reproduced {len(data['runs'])} overlapping checkpoint runs")


if __name__ == "__main__":
    main()
