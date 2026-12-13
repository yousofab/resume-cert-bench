"""Reproduce the read, space, and fault tradeoffs of dyadic checkpoints."""
import argparse
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run_automatic_recovery import current_pin, setup
from run_authority_redo_chain import local_state
from run_incremental_checkpoint import object_path, publish
from resumecert import dyadic_checkpoint, incremental_checkpoint
from resumecert.provider_authority import AuthorityUnavailable


POLICIES = {
    "stage_27": incremental_checkpoint.IncrementalCheckpointArchive,
    "stage_28": dyadic_checkpoint.DyadicCheckpointArchive,
}
SIZES = (15, 31, 63, 127, 128, 255, 256)
FAULTS = {
    "all_local_metadata_rolled_back": (7, 11, 11),
    "complementary_active_copies": (7, 11, 11),
    "earlier_publication_pin_missing": (7, None, 11),
    "both_copies_of_active_non_head_object_missing": (7, None, None),
    "all_objects_outside_current_frontier_missing": (9, 13, 13),
}


def start(root, policy):
    fixture = setup(root, "automatic_pin", archive_type=POLICIES[policy])
    service = fixture.restore()
    _, pin = current_pin(fixture)
    return fixture, service, {2: pin}


def active_objects(root, pin):
    payload = object_path(root, pin).read_bytes()
    manifest = dyadic_checkpoint._read_manifest(payload)
    if manifest is not None:
        return [pin, *(digest for _, digest in manifest)]
    objects = [pin]
    while (suffix := incremental_checkpoint._read_suffix(payload)) is not None:
        objects.append(suffix[0])
        payload = object_path(root, suffix[0]).read_bytes()
    return objects


def growth(policy):
    with TemporaryDirectory() as work:
        fixture, service, pins = start(Path(work), policy)
        first, second = fixture.replicas
        out = []
        for number in range(3, max(SIZES) + 1):
            revision = publish(fixture, service, number, pins)
            if number in SIZES:
                active = active_objects(first, pins[number])
                lengths = {p.name: p.stat().st_size for p in first.glob("*.checkpoint.json")}
                assert lengths == {p.name: p.stat().st_size for p in second.glob("*.checkpoint.json")}
                if policy == "stage_28":
                    expected = number.bit_count() + 1 if number.bit_count() > 1 else 1
                    assert len(active) == expected
                out.append({"publications": number, "revision": revision,
                            "retained_bytes_per_archive": sum(lengths.values()),
                            "retained_objects_per_archive": len(lengths),
                            "active_objects": len(active),
                            "active_bytes": sum(lengths[object_path(first, pin).name] for pin in active)})
        return out


def fault(root, policy, case, publications, expected):
    fixture, service, pins = start(root, policy)
    archive = fixture.archive
    old_journal, old_receipt = root / "earlier-journal.sqlite3", root / "earlier-receipt.sqlite3"
    for number in range(3, publications + 1):
        publish(fixture, service, number, pins)
        if number == 4:
            shutil.copyfile(archive.journals[0], old_journal)
            shutil.copyfile(archive.watermarks[0], old_receipt)
    fixture.original = local_state(service)
    service.authority.path.unlink()
    service.witness_path.unlink()
    for path in archive.journals:
        shutil.copyfile(old_journal, path)
    for path in archive.watermarks:
        shutil.copyfile(old_receipt, path)

    first, second = archive.replicas
    needed = active_objects(first, pins[publications])
    if case == "complementary_active_copies":
        object_path(first, needed[1]).write_bytes(b"damaged checkpoint")
        object_path(second, needed[2]).unlink()
    elif case in ("earlier_publication_pin_missing", "both_copies_of_active_non_head_object_missing"):
        remove = pins[5] if case == "earlier_publication_pin_missing" else needed[1]
        for replica in archive.replicas:
            object_path(replica, remove).unlink()
    elif case == "all_objects_outside_current_frontier_missing":
        for replica in archive.replicas:
            retained = {object_path(replica, pin) for pin in needed}
            for path in replica.glob("*.checkpoint.json"):
                if path not in retained:
                    path.unlink()

    destination = root / "after-block-fault"
    try:
        restored = archive.restore_latest(*service._identity, destination)
    except AuthorityUnavailable as error:
        assert expected is None and not destination.exists()
        return {"revision": None, "failure": str(error), "confirmations": []}
    assert restored.verify_current() == expected
    return {"revision": expected, "failure": None, "confirmations": fixture.confirm(restored)}


def result():
    measurements = {policy: growth(policy) for policy in POLICIES}
    faults = []
    for case, (count, *expected) in FAULTS.items():
        for policy, revision in zip(POLICIES, expected, strict=True):
            with TemporaryDirectory() as work:
                faults.append({"policy": policy, "case": case, "publications": count,
                               **fault(Path(work), policy, case, count, revision)})
    return {"schema": "resumecert-dyadic-recovery-checkpoints-v1", "growth": measurements, "faults": faults}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    output = json.dumps(result(), sort_keys=True, indent=2) + "\n"
    if args.check is None:
        print(output, end="")
    elif args.check.read_text() != output:
        parser.exit(1, "Dyadic recovery checkpoint results differ\n")
    else:
        print("Reproduced 14 storage measurements and 10 matched checkpoint fault runs")


if __name__ == "__main__":
    main()
