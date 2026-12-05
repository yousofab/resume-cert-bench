"""Compare version ordering with exact recovery history at publication time."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run_authority_redo_chain import local_state
from run_provider_authority import KEYS, STREAM, prepare
from resumecert import authority_checkpoint as checkpoint, authority_redo_chain as chain
from resumecert import recovery_bundle as archive, recovery_catalog as catalog
from resumecert import revocable_delivery as delivery, terminal_evidence as evidence
from resumecert import witnessed_authority as witnessed
from resumecert.archive_transfer import connect
from resumecert.effect_delivery import Notice
from resumecert.provider_authority import AuthorityUnavailable

CAPACITY = 4
POLICIES = ("version_only", "verified_history")
SCENARIOS = {
    "same_head_retry": (6, 6),
    "next_state": (7, 7),
    "late_older_state": (6, 6),
    "equal_revision_fork": (6, 6),
    "higher_revision_fork": (7, 6),
    "history_pruned": (11, 6),
    "missing_history_record": (8, 6),
    "damaged_live_checkpoints": (6, 7),
}


class VersionOnly:
    """Compare by revision without checking the path from the previous image."""

    def __init__(self, path):
        self.path = path
        self.current = None
        self.count = 0

    def publish(self, service):
        self.count += 1
        candidate = self.path / f"capture-{self.count}.sqlite3"
        anchor = archive.export_recovery_bundle(service, candidate)
        if self.current is not None:
            current, _ = self.current
            if (anchor.revision, anchor.state_digest) == (current.revision, current.state_digest):
                return current
            if anchor.revision <= current.revision:
                raise witnessed.StateMismatch("catalog revision did not advance")
        self.current = anchor, candidate
        return anchor

    def restore_latest(self, provider_id, store_id, target):
        anchor, path = self.current
        assert (anchor.provider_id, anchor.store_id) == (provider_id, store_id)
        return archive.restore_recovery_bundle(path, anchor, target)


class Fixture:
    def __init__(self, root, policy):
        self.root = root
        self.witness = root / "witness.sqlite3"
        self.source = root / "source.sqlite3"
        self.guard = root / "guard.sqlite3"
        self.catalog_path = root / "independent.sqlite3"
        self.base_path = root / "earlier.sqlite3"
        with closing(connect(self.witness)) as db:
            witnessed.create_witness(db)
            chain.create_redo_chain(db)
            checkpoint.create_checkpoint_store(db)
            checkpoint.create_fallback_checkpoint_store(db)
        with closing(connect(self.catalog_path)) as db:
            catalog.create_recovery_catalog(db)
        self.catalog = (VersionOnly(root) if policy == "version_only"
                        else catalog.RecoveryCatalog(self.catalog_path))

        def enroll(authority):
            witnessed.enroll_fresh(authority, self.witness)
            return checkpoint.OverlappingCheckpointAuthority(authority, self.witness, CAPACITY)

        services, first = prepare(root, "retained_authority", authority_factory=enroll)
        self.service = services["primary"]
        with closing(connect(self.source)) as source, closing(connect(self.guard)) as guard:
            self.service.apply(first)
            first_proof = self.service.issue(first, KEYS["primary"], terminal=True)
            self.base = archive.export_recovery_bundle(self.service, self.base_path)
            assert self.catalog.publish(self.service).revision == 3
            if policy == "verified_history":
                with closing(connect(self.catalog_path)) as db, closing(connect(root / "catalog-old")) as old:
                    db.backup(old)
            second = self.service.reserve(source, guard, 2, STREAM)
            self.service.apply(second)
            second_proof = self.service.issue(second, KEYS["primary"], terminal=True)
        self.dispatches = (first, second)
        self.proofs = (first_proof, second_proof)
        assert self.catalog.publish(self.service).revision == 6
        self.start = local_state(self.service)

    def advance(self, service, through, key_prefix):
        for number in range(service.verify_current() + 1, through + 1):
            notice = Notice(f"{key_prefix}:{number}", f"Inert state {number}")
            with service._session(("register", notice, None)) as (db, _):
                delivery._register_in_transaction(db, notice)

    def candidate(self, scenario):
        if scenario in ("late_older_state", "equal_revision_fork", "higher_revision_fork"):
            other = archive.restore_recovery_bundle(self.base_path, self.base, self.root / "other")
            through = {"late_older_state": 3, "equal_revision_fork": 6, "higher_revision_fork": 7}[scenario]
            self.advance(other, through, "other")
            return other
        through = {"next_state": 7, "history_pruned": 11, "missing_history_record": 8,
                   "damaged_live_checkpoints": 7}.get(scenario, 6)
        self.advance(self.service, through, "main")
        if scenario == "missing_history_record":
            with closing(connect(self.witness)) as db:
                db.execute("DELETE FROM authority_redo_chain WHERE revision=7")
        if scenario == "damaged_live_checkpoints":
            with closing(connect(self.witness)) as db:
                db.execute("UPDATE authority_checkpoints SET image=x'00'")
                db.execute("UPDATE authority_previous_checkpoints SET image=x'00'")
        return self.service

    def restore(self):
        self.service.authority.path.unlink()
        self.witness.unlink()
        return self.catalog.restore_latest(*self.service._identity, self.root / "restored")

    def confirm(self, restored):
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
    candidate = fixture.candidate(scenario)
    original = local_state(fixture.service)
    try:
        submitted = fixture.catalog.publish(candidate)
    except AuthorityUnavailable as error:
        attempt, failure = "refused", str(error)
    else:
        attempt = "unchanged" if submitted.revision == 6 else "advanced"
        failure = None
    restored = fixture.restore()
    state = local_state(restored)
    expected = SCENARIOS[scenario][POLICIES.index(policy)]
    assert restored.verify_current() == state["revision"] == expected
    intended = state in (fixture.start, original)
    assert intended == ((policy, scenario) != ("version_only", "higher_revision_fork"))
    return {"policy": policy, "scenario": scenario, "attempt": attempt, "failure": failure,
            "restored": state, "on_original_history": intended,
            "source_confirmations": fixture.confirm(restored) if intended else []}


def result():
    runs = []
    for policy in POLICIES:
        for scenario in SCENARIOS:
            with TemporaryDirectory() as work:
                runs.append(run_case(Path(work), policy, scenario))
    with TemporaryDirectory() as work:
        root = Path(work)
        fixture = Fixture(root, "verified_history")
        fixture.service.authority.path.unlink()
        fixture.witness.unlink()
        stale_catalog = catalog.RecoveryCatalog(root / "catalog-old")
        restored = stale_catalog.restore_latest(*fixture.service._identity, root / "restored")
        assert restored.verify_current() == 3
    return {"schema": "resumecert-recovery-catalog-v1", "redo_capacity": CAPACITY, "runs": runs,
            "catalog_rollback_control": {"expected_current": 6, "catalog_revision": 3, "restored": 3}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    data = result()
    output = json.dumps(data, sort_keys=True, indent=2) + "\n"
    if args.check is None:
        print(output, end="")
    elif args.check.read_text() != output:
        parser.exit(1, "Recovery catalog results differ\n")
    else:
        print(f"Reproduced {len(data['runs'])} matched runs and the catalog rollback control")


if __name__ == "__main__":
    main()
