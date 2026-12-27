import unittest
from dataclasses import replace
from uuid import uuid4
from bvr_workspatial.capture import (
    CaptureIdentity, Channel, ChannelKind, FrameRate, Gap, Observation, Pose, Take,
)
from bvr_workspatial.capture.passes import PassCompatibility, merge_reference_pass

IDENTITY = CaptureIdentity("s", 1, 1, "mock", "cal", "origin")
COMPATIBILITY = PassCompatibility("rig", "rest", "mapping", "solver")
CHANNELS = (Channel("head", reference_frame="origin", calibration_id="cal"),
            Channel("hand", reference_frame="origin", calibration_id="cal"))


def take(start, value):
    return Take(str(uuid4()), IDENTITY, CHANNELS, start, FrameRate(2), observations=(
        Observation("head", start, Pose((0, 0, 0), (1, 0, 0, 0))),
        Observation("hand", start, Pose((value, 0, 0), (1, 0, 0, 0))),
        Observation("head", start+1_000_000_000, Pose((0, 0, 0), (1, 0, 0, 0))),
        Observation("hand", start+1_000_000_000, Pose((value+1, 0, 0), (1, 0, 0, 0)))))


def merge(primary, replacement, selected=("hand",), **kwargs):
    defaults = dict(reference_compatibility=COMPATIBILITY, replacement_compatibility=COMPATIBILITY)
    defaults.update(kwargs)
    return merge_reference_pass(primary, replacement, selected, **defaults)


class PassTests(unittest.TestCase):
    def test_preserves_unselected_keys_and_original_raw_timestamps(self):
        primary, replacement = take(100, 1), take(200, 10)
        before = primary.to_json(), replacement.to_json()
        result = merge(primary, replacement)
        self.assertIs(result.reference_take, primary)
        self.assertIs(result.replacement_take, replacement)
        self.assertEqual((primary.to_json(), replacement.to_json()), before)
        self.assertEqual([k.pose.position[0] for k in result.keys if k.channel_id=="hand"], [10, 10.5, 11])
        self.assertEqual([k.pose.position[0] for k in result.keys if k.channel_id=="head"], [0, 0, 0])
        self.assertEqual([k.observation_time_ns for k in result.keys if k.channel_id=="hand"][0], 200)
        self.assertEqual(result.keys[0].frame, 1)

    def test_identity_and_rational_frame_mismatches(self):
        primary, replacement = take(0, 1), take(0, 10)
        for field, value in [("session_generation", 2), ("origin_generation", 2),
                             ("calibration_id", "different"), ("reference_frame", "different"),
                             ("runtime_identity", "different"), ("source_revision", "different")]:
            identity = replace(replacement.identity, **{field:value})
            channels = tuple(replace(c, reference_frame=identity.reference_frame,
                                     calibration_id=identity.calibration_id) for c in replacement.channels)
            changed = replace(replacement, identity=identity, channels=channels)
            with self.assertRaises(ValueError):
                merge(primary, changed)
        for changed in [replace(replacement, frame_rate=FrameRate(24)),
                        replace(replacement, starting_frame=2)]:
            with self.assertRaises(ValueError):
                merge(primary, changed)

    def test_rest_pose_rig_mapping_solver_mismatches(self):
        for field in ("rig_id", "rest_pose_id", "role_mapping_id", "solver_profile_id"):
            with self.assertRaises(ValueError):
                merge(take(0, 1), take(0, 10),
                      replacement_compatibility=replace(COMPATIBILITY, **{field:"different"}))

    def test_rejects_unavailable_empty_and_duplicate_selections(self):
        for selected in [(), ("absent",), ("hand", "hand")]:
            with self.assertRaises(ValueError):
                merge(take(0, 1), take(0, 10), selected)

    def test_rejects_channel_kind_and_filter_mismatch(self):
        replacement = take(0, 10)
        changed_channels = (replacement.channels[0], replace(replacement.channels[1], kind=ChannelKind.SOLVED))
        with self.assertRaises(ValueError):
            merge(take(0, 1), replace(replacement, channels=changed_channels))
        with self.assertRaises(ValueError):
            merge(take(0, 1), replace(replacement, filters=(("smooth","enabled"),)))

    def test_selected_gap_and_output_cap_preserved(self):
        replacement = replace(take(0, 10), gaps=(Gap(400_000_000,600_000_000,"loss",("hand",)),))
        result = merge(take(0, 1), replacement)
        self.assertEqual([k.segment_index for k in result.keys if k.channel_id=="hand"], [0,1])
        self.assertEqual(len([k for k in result.keys if k.channel_id=="head"]), 3)
        with self.assertRaises(ValueError):
            merge(take(0,1), take(0,10), max_output_samples=2)


if __name__ == "__main__":
    unittest.main()
