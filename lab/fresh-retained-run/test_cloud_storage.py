import unittest

from cloud_storage import RUN, TAGS, verify_volume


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
    def test_accepts_only_expected_owned_encrypted_volume_geometry(self):
        intent = {"availability_zone": "us-west-2a"}
        verify_volume(volume(), intent, "vol-aaaaaaaaaaaaaaaaa")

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
