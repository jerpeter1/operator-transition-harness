import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cloud_storage
from cloud_storage import (RUN, TAGS, tags_for_run, validate_attachment_device,
                           validate_attachment_slot, validate_run, verify_volume)


def volume(**overrides):
    result = {
        "VolumeId": "vol-0123456789abcdef0",
        "Encrypted": True,
        "Size": 200,
        "VolumeType": "gp3",
        "AvailabilityZone": "us-west-2a",
        "SnapshotId": "",
        "MultiAttachEnabled": False,
        "Tags": [{"Key": key, "Value": value} for key, value in TAGS.items()],
    }
    result.update(overrides)
    return result


class CloudVolumeValidationTest(unittest.TestCase):
    def make_private_state(self, root, run, device, mappings):
        project = root / "project"
        state = project / "lab" / "private" / run
        state.mkdir(parents=True)
        binding = {"instance_id": "i-0123456789abcdef0", "instance_type": "r7i.2xlarge",
                   "availability_zone": "us-west-2a", "root_device_name": "/dev/sda1",
                   "block_devices": [{"DeviceName": "/dev/sda1",
                                       "Ebs": {"VolumeId": "vol-root"}}]}
        (state / "host-binding.json").write_text(json.dumps(binding))
        instance = {"InstanceType": "r7i.2xlarge", "State": {"Name": "stopped"},
                    "Placement": {"AvailabilityZone": "us-west-2a"},
                    "RootDeviceName": "/dev/sda1", "BlockDeviceMappings": mappings}
        return project, state, binding, instance

    def test_main_refuses_conflicting_occupied_slot_before_create_or_attach(self):
        with tempfile.TemporaryDirectory() as directory:
            run = "lvms-slot-test"
            root_mapping = {"DeviceName": "/dev/sda1", "Ebs": {"VolumeId": "vol-root"}}
            occupied = {"DeviceName": "/dev/sdh", "Ebs": {"VolumeId": "vol-unrelated"}}
            project, state, binding, instance = self.make_private_state(
                Path(directory), run, "/dev/sdh", [root_mapping, occupied])
            calls = []

            def fake_aws(args, state_arg, *, dry_run=False):
                calls.append((args, dry_run))
                return {"Reservations": [{"Instances": [instance]}]}

            with patch.object(cloud_storage, "aws", side_effect=fake_aws):
                with self.assertRaisesRegex(ValueError, "already occupied"):
                    cloud_storage.main(["--state-dir", str(state), "--project-root", str(project),
                                        "--run", run, "--attachment-device", "/dev/sdh"])
            self.assertEqual([call[0][0] for call in calls], ["describe-instances"])
            self.assertFalse((state / "storage-intent.json").exists())

    def test_main_resumes_existing_owned_attachment_on_the_exact_slot(self):
        with tempfile.TemporaryDirectory() as directory:
            run = "lvms-resume-test"
            volume_id = "vol-0123456789abcdef0"
            device = "/dev/sdh"
            mappings = [{"DeviceName": "/dev/sda1", "Ebs": {"VolumeId": "vol-root"}},
                        {"DeviceName": device, "Ebs": {"VolumeId": volume_id}}]
            project, state, binding, instance = self.make_private_state(Path(directory), run, device, mappings)
            tags = tags_for_run(run)
            owned_volume = volume(State="in-use", Tags=[{"Key": key, "Value": value}
                                                         for key, value in tags.items()],
                                  Attachments=[{"InstanceId": binding["instance_id"], "Device": device,
                                                "State": "attached"}])
            (state / "volume-created.json").write_text(json.dumps(owned_volume))
            calls = []

            def fake_aws(args, state_arg, *, dry_run=False):
                calls.append((args, dry_run))
                operation = args[0]
                if operation == "describe-instances":
                    return {"Reservations": [{"Instances": [instance]}]}
                if operation == "create-volume":
                    if dry_run:
                        return {"authorized": True, "mutation": False}
                    raise AssertionError("owned create receipt should suppress a new create")
                if operation == "describe-volumes":
                    return {"Volumes": [owned_volume]}
                raise AssertionError(f"Unexpected mocked operation: {operation}")

            with patch.object(cloud_storage, "aws", side_effect=fake_aws):
                cloud_storage.main(["--state-dir", str(state), "--project-root", str(project),
                                    "--run", run, "--attachment-device", device, "--provision"])
            operations = [args[0] for args, _ in calls]
            self.assertEqual(operations.count("create-volume"), 1)  # permission dry-run only
            self.assertNotIn("attach-volume", operations)
            self.assertTrue(any(op == "create-volume" and dry for op, dry in
                                [(args[0], dry_run) for args, dry_run in calls]))
            self.assertTrue((state / "volume-binding.json").exists())

    def test_run_identity_is_dns_safe_and_tags_are_derived_without_changing_defaults(self):
        self.assertEqual(validate_run(RUN), RUN)
        self.assertEqual(validate_run("lvms-01.20261116"), "lvms-01.20261116")
        custom = tags_for_run("lvms-01-20261116")
        self.assertEqual(custom["Run"], "lvms-01-20261116")
        self.assertEqual(custom["Name"], "lvms-01-20261116")
        self.assertEqual(custom["Purpose"], TAGS["Purpose"])
        self.assertEqual(TAGS["Run"], RUN)
        for bad in ("", "../lvms", "lvms/run", "Upper", "bad_name", ".bad", "bad.", "a..b",
                    "a" * 64, "a." + "b" * 64):
            with self.subTest(run=bad), self.assertRaisesRegex(ValueError, "DNS-safe"):
                validate_run(bad)

    def test_attachment_device_is_scoped_to_safe_guest_slots_and_never_root(self):
        self.assertEqual(validate_attachment_device("/dev/sdf"), "/dev/sdf")
        self.assertEqual(validate_attachment_device("/dev/sdz"), "/dev/sdz")
        for bad in ("/dev/sde", "/dev/sdaa", "/dev/../../sdf", "sdf", ""):
            with self.subTest(device=bad), self.assertRaisesRegex(ValueError, "one of /dev/sdf"):
                validate_attachment_device(bad)
        with self.assertRaisesRegex(ValueError, "original root"):
            validate_attachment_device("/dev/sdf", "/dev/sdf")

    def test_occupied_attachment_slots_are_refused_except_idempotent_owned_volume(self):
        mapping = [{"DeviceName": "/dev/sdg", "Ebs": {"VolumeId": "vol-other"}}]
        with self.assertRaisesRegex(ValueError, "already occupied"):
            validate_attachment_slot("/dev/sdg", "/dev/sda1", mapping)
        with self.assertRaisesRegex(ValueError, "already occupied"):
            validate_attachment_slot("/dev/sdg", "/dev/sda1", mapping, "vol-target")
        self.assertEqual(validate_attachment_slot("/dev/sdg", "/dev/sda1",
                                                 [{"DeviceName": "/dev/sdg",
                                                   "Ebs": {"VolumeId": "vol-target"}}],
                                                 "vol-target"), "/dev/sdg")

    def test_accepts_only_expected_owned_encrypted_volume_geometry(self):
        intent = {"availability_zone": "us-west-2a"}
        verify_volume(volume(), intent, "vol-aaaaaaaaaaaaaaaaa")
        custom_tags = tags_for_run("lvms-01-20261116")
        custom_volume = volume(Tags=[{"Key": key, "Value": value}
                                     for key, value in custom_tags.items()])
        verify_volume(custom_volume, intent, "vol-aaaaaaaaaaaaaaaaa", custom_tags)

    def test_rejects_root_volume_and_geometry_or_encryption_mismatch(self):
        intent = {"availability_zone": "us-west-2a"}
        cases = [
            (volume(VolumeId="vol-aaaaaaaaaaaaaaaaa"), "Target must differ"),
            (volume(Encrypted=False), "geometry/encryption mismatch"),
            (volume(Size=199), "geometry/encryption mismatch"),
            (volume(VolumeType="io2"), "geometry/encryption mismatch"),
            (volume(AvailabilityZone="us-west-2b"), "zone mismatch"),
            (volume(SnapshotId="snap-0123456789abcdef0"), "snapshot or multi-attach"),
            (volume(MultiAttachEnabled=True), "snapshot or multi-attach"),
        ]
        for candidate, message in cases:
            with self.subTest(candidate=candidate), self.assertRaisesRegex(ValueError, message):
                verify_volume(candidate, intent, "vol-aaaaaaaaaaaaaaaaa")

    def test_rejects_mismatched_or_incomplete_ownership_tags(self):
        intent = {"availability_zone": "us-west-2a"}
        altered = volume(Tags=[{"Key": key, "Value": value} for key, value in TAGS.items()
                              if key != "Purpose"])
        with self.assertRaisesRegex(ValueError, "ownership tags mismatch"):
            verify_volume(altered, intent, "vol-aaaaaaaaaaaaaaaaa")
        altered = volume(Tags=[{"Key": key, "Value": (RUN + "-other" if key == "Run" else value)}
                              for key, value in TAGS.items()])
        with self.assertRaisesRegex(ValueError, "ownership tags mismatch"):
            verify_volume(altered, intent, "vol-aaaaaaaaaaaaaaaaa")


if __name__ == "__main__":
    unittest.main()
