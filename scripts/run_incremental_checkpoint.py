"""Reproduce the storage and failure tradeoffs of incremental recovery checkpoints."""
import argparse
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run_automatic_recovery import current_pin, setup
from run_authority_redo_chain import local_state
from resumecert import automatic_recovery, incremental_checkpoint, recovery_floor
from resumecert import revocable_delivery
from resumecert.effect_delivery import Notice
from resumecert.provider_authority import AuthorityUnavailable


POLICIES = {
    "full_every_publication": automatic_recovery.AutomaticCheckpointArchive,
    "geometric_full_with_suffixes": incremental_checkpoint.IncrementalCheckpointArchive,
}
SIZES = (8, 16, 32, 64, 127, 128)
FAULTS = {
    "all_local_metadata_rolled_back": (7, 11, 11),
    "needed_copies_split_between_archives": (7, 11, 11),
    "required_intermediate_object_lost": (7, 11, None),
    "objects_before_new_full_checkpoint_lost": (9, 13, 13),
    "pinned_object_lost": (7, None, None),
}


def start(root, policy):
    fixture = setup(root, "automatic_pin", archive_type=POLICIES[policy])
    service = fixture.restore()
    _, pin = current_pin(fixture)
    return fixture, service, {2: pin}


def publish(fixture, service, number, pins):
    notice = Notice(f"incremental-checkpoint-fixture:{number}", "inert registration")
    with service._session(("register", notice, None)) as (db, _):
        revocable_delivery._register_in_transaction(db, notice)
    anchor = fixture.archive.publish(service)
    revision, pins[number] = current_pin(fixture)
    assert revision == anchor.revision == number + 4
    return revision


def object_path(root, pin):
    return automatic_recovery._checkpoint_path(root, pin)


def footprint(fixture, pin):
    roots = fixture.replicas
    inventory = {p.name: p.read_bytes() for p in roots[0].glob("*.checkpoint.json")}
    assert inventory == {p.name: p.read_bytes() for p in roots[1].glob("*.checkpoint.json")}
    formats = [json.loads(payload)["format"] for payload in inventory.values()]
    active_objects = 1
    suffix = incremental_checkpoint._read_suffix(object_path(roots[0], pin).read_bytes())
    while suffix is not None:
        active_objects += 1
        suffix = incremental_checkpoint._read_suffix(object_path(roots[0], suffix[0]).read_bytes())
    return {"bytes_per_archive": sum(map(len, inventory.values())),
            "full_objects": formats.count(recovery_floor._FORMAT),
            "suffix_objects": formats.count(incremental_checkpoint._DELTA_FORMAT),
            "active_objects": active_objects}


def growth(policy):
    with TemporaryDirectory() as work:
        fixture, service, pins = start(Path(work), policy)
        measurements = []
        for number in range(3, max(SIZES) + 1):
            revision = publish(fixture, service, number, pins)
            if number in SIZES:
                measurements.append({"publications": number, "revision": revision,
                                     **footprint(fixture, pins[number])})
        return measurements


def fault(root, policy, scenario, publications, expected):
    fixture, service, pins = start(root, policy)
    archive = fixture.archive
    for number in range(3, publications + 1):
        revision = publish(fixture, service, number, pins)
        if number == 4:
            shutil.copyfile(archive.journals[0], root / "earlier-journal.sqlite3")
            shutil.copyfile(archive.watermarks[0], root / "earlier-receipt.sqlite3")
    assert revision == publications + 4
    fixture.original = local_state(service)
    service.authority.path.unlink()
    service.witness_path.unlink()
    for path in archive.journals:
        shutil.copyfile(root / "earlier-journal.sqlite3", path)
    for path in archive.watermarks:
        shutil.copyfile(root / "earlier-receipt.sqlite3", path)

    first, second = archive.replicas
    if scenario == "needed_copies_split_between_archives":
        object_path(first, pins[5]).write_bytes(b"damaged checkpoint")
        object_path(second, pins[6]).unlink()
    elif scenario in ("required_intermediate_object_lost", "pinned_object_lost"):
        remove = 5 if scenario == "required_intermediate_object_lost" else publications
        for replica in archive.replicas:
            object_path(replica, pins[remove]).unlink()
    elif scenario == "objects_before_new_full_checkpoint_lost":
        for replica in archive.replicas:
            retained = {object_path(replica, pins[8]), object_path(replica, pins[9])}
            for path in replica.glob("*.checkpoint.json"):
                if path not in retained:
                    path.unlink()

    destination = root / "after-storage-fault"
    try:
        restored = archive.restore_latest(*service._identity, destination)
    except AuthorityUnavailable as error:
        assert expected is None and not destination.exists()
        return {"revision": None, "failure": str(error), "confirmations": []}
    assert restored.verify_current() == expected
    return {"revision": expected, "failure": None, "confirmations": fixture.confirm(restored)}


def result():
    measured = {policy: growth(policy) for policy in POLICIES}
    rows = []
    for scenario, (count, *expected) in FAULTS.items():
        for policy, revision in zip(POLICIES, expected, strict=True):
            with TemporaryDirectory() as work:
                rows.append({"policy": policy, "case": scenario, "publications": count,
                             **fault(Path(work), policy, scenario, count, revision)})
    return {"schema": "resumecert-incremental-recovery-checkpoints-v1", "growth": measured, "faults": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    output = json.dumps(result(), sort_keys=True, indent=2) + "\n"
    if args.check is None:
        print(output, end="")
    elif args.check.read_text() != output:
        parser.exit(1, "Incremental recovery checkpoint results differ\n")
    else:
        print("Reproduced 12 storage measurements and 10 matched checkpoint fault runs")


if __name__ == "__main__":
    main()
