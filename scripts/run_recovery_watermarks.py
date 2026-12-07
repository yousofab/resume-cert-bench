"""Compare single and redundant receipt stores with the same two image replicas."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run_authority_redo_chain import local_state
from run_recovery_archive import Fixture
from resumecert import recovery_archive as archive, recovery_watermarks as redundant
from resumecert.archive_transfer import connect
from resumecert.provider_authority import AuthorityUnavailable

POLICIES = ("single_watermark", "redundant_watermarks")
EXPECTED = {
    "healthy": (6, 6),
    "first_rolled_back": (3, 6),
    "first_missing": (None, 6),
    "first_empty": (None, 6),
    "two_missing": (None, None),
    "first_rolled_back_and_primary_image_corrupt": (3, 6),
    "latest_image_missing_from_both": (None, None),
}


def provision_archive(first, replicas):
    stores = (first, first.with_name("watermark-2.sqlite3"), first.with_name("watermark-3.sqlite3"))
    for path in stores:
        with closing(connect(path)) as db:
            archive.create_recovery_watermark(db)
    return redundant.RedundantRecoveryArchive(stores, replicas)


def scenario_fixture(root, policy):
    factory = provision_archive if policy == "redundant_watermarks" else None
    fixture = Fixture(root, "anchored_two_copies", open_archive=factory)
    return fixture


def configured_stores(fixture):
    if isinstance(fixture.archive, redundant.RedundantRecoveryArchive):
        return fixture.archive.watermarks
    return (fixture.index,)


def observations(fixture):
    revisions = []
    for path in configured_stores(fixture):
        if not path.exists():
            revisions.append(None)
            continue
        with closing(connect(path)) as db:
            pin = archive._read_anchor(db, fixture.service._identity)
        revisions.append(pin.revision if pin else None)
    return revisions


def inject(fixture, scenario):
    if scenario.startswith("first_rolled_back"):
        shutil.copyfile(fixture.old, fixture.index)
    elif scenario in ("first_missing", "first_empty", "two_missing"):
        for path in configured_stores(fixture)[:2 if scenario == "two_missing" else 1]:
            path.unlink()
        if scenario == "first_empty":
            with closing(connect(fixture.index)) as db:
                archive.create_recovery_watermark(db)
    if scenario == "first_rolled_back_and_primary_image_corrupt":
        archive._object_path(fixture.replicas[0], fixture.latest).write_bytes(b"synthetic damaged bytes")
    elif scenario == "latest_image_missing_from_both":
        for path in fixture.replicas:
            archive._object_path(path, fixture.latest).unlink()


def run_case(root, policy, scenario):
    fixture = scenario_fixture(root, policy)
    inject(fixture, scenario)
    before = observations(fixture)
    expected = EXPECTED[scenario][POLICIES.index(policy)]
    try:
        restored = fixture.restore()
    except AuthorityUnavailable as error:
        assert expected is None and not fixture.target.exists()
        state, failure, confirmations = None, str(error), []
    else:
        state = local_state(restored)
        assert restored.verify_current() == state["revision"] == expected
        failure = None
        confirmations = fixture.confirm(restored) if expected == 6 else []
    after = observations(fixture)
    if expected == 6:
        assert all(revision is None or revision == 6 for revision in after)
    return {"policy": policy, "scenario": scenario, "before": before, "after": after,
            "restored": state, "confirmations": confirmations, "failure": failure}


def result():
    runs = []
    for policy in POLICIES:
        for scenario in EXPECTED:
            with TemporaryDirectory() as work:
                runs.append(run_case(Path(work), policy, scenario))
    with TemporaryDirectory() as work:
        fixture = scenario_fixture(Path(work), "redundant_watermarks")
        stores = configured_stores(fixture)
        storage = {"watermark_files": len(stores),
                   "bytes_per_watermark_file": stores[0].stat().st_size,
                   "image_copies": len(fixture.replicas)}
        for path in stores:
            shutil.copyfile(fixture.old, path)
        stale = fixture.restore().verify_current()
        assert stale == 3
    return {"schema": "resumecert-redundant-recovery-watermarks-v1", "runs": runs, "storage": storage,
            "common_rollback_control": {"expected_current": 6, "restored": stale}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    output = json.dumps(result(), sort_keys=True, indent=2) + "\n"
    if args.check is None:
        print(output, end="")
    elif args.check.read_text() != output:
        parser.exit(1, "Redundant recovery watermark results differ\n")
    else:
        print(f"Reproduced {len(POLICIES) * len(EXPECTED)} matched runs and the common rollback control")


if __name__ == "__main__":
    main()
