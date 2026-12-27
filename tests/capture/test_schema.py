import json
import unittest
from dataclasses import FrozenInstanceError, replace
from fractions import Fraction
from uuid import uuid4
from bvr_workspatial.capture import (
    CaptureIdentity, Channel, ChannelKind, FrameRate, Gap, Observation,
    Pose, Take, Validity,
)

IDENTITY = CaptureIdentity("source-1", 1, 2, "mock-runtime", "cal-1", "origin-1")
CHANNEL = Channel("camera", reference_frame="origin-1", calibration_id="cal-1")
POSE = Pose((0, 0, 0), (1, 0, 0, 0))


def take(**kwargs):
    defaults = dict(take_id=str(uuid4()), identity=IDENTITY, channels=(CHANNEL,),
                    started_at_ns=100, observations=(Observation("camera", 100, POSE),))
    defaults.update(kwargs)
    return Take(**defaults)


class SchemaTests(unittest.TestCase):
    def test_full_roundtrip_preserves_metadata(self):
        channel = replace(CHANNEL, kind=ChannelKind.SOLVED, target_type="bone",
                          provenance="solver-fixture")
        original = take(
            channels=(channel,), frame_rate=FrameRate(30, Fraction(1001, 1000)),
            starting_frame=Fraction(11, 2),
            observations=(Observation("camera", 100, POSE, Validity.UNKNOWN, .5,
                                      "unexposed", 99_999, "device-clock"),),
            gaps=(Gap(101, 120, "loss", ("camera",)),),
            filters=(("smoothing", "disabled"),), wall_clock_description="descriptive-only",
        )
        self.assertEqual(Take.from_json(original.to_json()), original)
        self.assertEqual(original.frame_rate.frames_per_second, Fraction(30000, 1001))
        self.assertEqual(original.observations[0].hardware_time_ns, 99_999)

    def test_pose_and_containers_immutable(self):
        p = Pose([1, 2, 3], [1, 0, 0, 0])
        original = take(channels=[CHANNEL], observations=[Observation("camera", 100, p)])
        self.assertIsInstance(original.channels, tuple)
        with self.assertRaises(FrozenInstanceError):
            p.position = (0, 0, 0)
        with self.assertRaises(TypeError):
            original.observations[0].pose.position[0] = 3

    def test_pose_rejects_invalid_data(self):
        for position, rotation in [
            ((0, 0), (1, 0, 0, 0)), ((0, 0, 0), (0, 0, 0, 0)),
            ((float("nan"), 0, 0), (1, 0, 0, 0)),
            ((0, 0, 0), (float("inf"), 0, 0, 0)),
        ]:
            with self.assertRaises(ValueError):
                Pose(position, rotation)

    def test_fractional_rate_uses_decimal_float_input(self):
        self.assertEqual(FrameRate(30, 1.001).frames_per_second, Fraction(30000, 1001))
        for fps, base in [(0, 1), (24, 0), (True, 1), (24, float("nan"))]:
            with self.assertRaises(ValueError):
                FrameRate(fps, base)

    def test_hardware_clock_and_confidence_validation(self):
        with self.assertRaises(ValueError):
            Observation("camera", 100, POSE, hardware_time_ns=1)
        for confidence in [-1, 2, float("nan")]:
            with self.assertRaises(ValueError):
                Observation("camera", 100, POSE, confidence=confidence)
        self.assertEqual(Observation("camera", 100, POSE).validity, Validity.UNKNOWN)

    def test_rejects_duplicate_nonmonotonic_unknown_channels(self):
        for rows in [
            (Observation("camera", 100, POSE), Observation("camera", 100, POSE)),
            (Observation("camera", 110, POSE), Observation("camera", 109, POSE)),
            (Observation("unbound", 100, POSE),),
        ]:
            with self.assertRaises(ValueError):
                take(observations=rows)

    def test_multiple_channels_may_share_observation_timestamp(self):
        other = replace(CHANNEL, channel_id="tracker")
        result = take(channels=(CHANNEL, other), observations=(
            Observation("camera", 100, POSE), Observation("tracker", 100, POSE)))
        self.assertEqual(len(result.observations), 2)

    def test_identity_mismatch_and_unbound_gap_rejected(self):
        with self.assertRaises(ValueError):
            take(channels=(replace(CHANNEL, reference_frame="different"),))
        with self.assertRaises(ValueError):
            take(gaps=(Gap(101, None, "loss", ("unbound",)),))

    def test_version_uuid_and_json_bounds(self):
        with self.assertRaises(ValueError):
            take(schema_version=999)
        with self.assertRaises(ValueError):
            take(take_id="invalid")
        with self.assertRaises(ValueError):
            Take.from_json(take().to_json(), max_bytes=10)
        with self.assertRaises(ValueError):
            Take.from_json('{"value": NaN}')

    def test_rejects_global_reordering(self):
        other = replace(CHANNEL, channel_id="other")
        with self.assertRaises(ValueError):
            take(channels=(CHANNEL, other), observations=(
                Observation("camera", 102, POSE), Observation("other", 101, POSE)))


if __name__ == "__main__":
    unittest.main()
