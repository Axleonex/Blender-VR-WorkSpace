import math
import unittest
from dataclasses import replace
from fractions import Fraction
from uuid import uuid4
from bvr_workspatial.capture import (
    CaptureIdentity, Channel, FrameRate, Gap, Observation, Pose, Take,
    Validity, resample_take,
)

IDENTITY = CaptureIdentity("s", 1, 1, "mock", "cal", "origin")
CHANNEL = Channel("camera", reference_frame="origin", calibration_id="cal")


def observation(time, x, rotation=(1, 0, 0, 0), validity=Validity.VALID):
    return Observation("camera", time, Pose((x, 0, 0), rotation), validity)


def take(rows, **kwargs):
    defaults = dict(take_id=str(uuid4()), identity=IDENTITY, channels=(CHANNEL,),
                    started_at_ns=0, frame_rate=FrameRate(2), observations=tuple(rows))
    defaults.update(kwargs)
    return Take(**defaults)


class ResampleTests(unittest.TestCase):
    def test_translation_irregular_samples_and_observed_provenance(self):
        original = take([observation(0, 0), observation(250_000_000, .25),
                         observation(1_000_000_000, 1)])
        keys = resample_take(original)
        self.assertEqual([k.pose.position[0] for k in keys], [0, .5, 1])
        self.assertEqual([k.provenance for k in keys], ["observed", "interpolated", "observed"])
        self.assertEqual(keys[1].bracket_times_ns, (250_000_000, 1_000_000_000))
        self.assertEqual(original.observations[1].pose.position[0], .25)

    def test_quaternion_shortest_path_and_sign_continuity(self):
        original = take([observation(0, 0), observation(1_000_000_000, 1, (-1, 0, 0, 0))])
        keys = resample_take(original)
        self.assertTrue(all(k.pose.rotation[0] > .99999 for k in keys))
        self.assertEqual(original.observations[-1].pose.rotation, (-1, 0, 0, 0))

    def test_quaternion_rotation_interpolation(self):
        keys = resample_take(take([observation(0, 0),
                                  observation(1_000_000_000, 1, (0, 0, 0, 1))]))
        self.assertAlmostEqual(keys[1].pose.rotation[0], math.sqrt(.5))
        self.assertAlmostEqual(keys[1].pose.rotation[3], math.sqrt(.5))

    def test_fractional_rate_exact_long_sequence_without_drift(self):
        original = take([observation(0, 0), observation(600_000_000_000, 600)],
                        frame_rate=FrameRate(30, Fraction(1001, 1000)))
        keys = resample_take(original)
        self.assertEqual(keys[1].observation_time_ns, Fraction(1001 * 1_000_000, 30))
        self.assertEqual(keys[-1].observation_time_ns, 600_000_000_000)
        self.assertEqual(keys[-1].frame, 1 + Fraction(600 * 30000, 1001))
        self.assertEqual(keys[-2].frame.denominator, 1)

    def test_exact_fractional_endpoint_and_optional_omission(self):
        original = take([observation(0, 0), observation(750_000_000, .75)])
        keys = resample_take(original)
        self.assertEqual([k.frame for k in keys], [1, 2, Fraction(5, 2)])
        self.assertEqual(resample_take(original, include_end=False)[-1].frame, 2)

    def test_gap_prevents_interpolation_and_retains_post_gap_endpoint(self):
        original = take([observation(0, 0), observation(1_000_000_000, 1)],
                        gaps=(Gap(400_000_000, 600_000_000, "loss", ("camera",)),))
        keys = resample_take(original)
        self.assertEqual([k.observation_time_ns for k in keys], [0, 1_000_000_000])
        self.assertEqual([k.segment_index for k in keys], [0, 1])

    def test_gap_crossing_even_when_output_time_is_outside_gap(self):
        original = take([observation(0, 0), observation(1_000_000_000, 1)],
                        gaps=(Gap(100_000_000, 200_000_000, "loss"),))
        self.assertEqual(len(resample_take(original)), 2)

    def test_invalid_skipped_unknown_remains_unknown(self):
        original = take([observation(0, 0, validity=Validity.UNKNOWN),
                         observation(1_000_000_000, 1, validity=Validity.UNKNOWN)])
        self.assertTrue(all(k.validity == Validity.UNKNOWN for k in resample_take(original)))
        invalid = take([observation(0, 0), observation(500_000_000, .5, validity=Validity.INVALID),
                        observation(1_000_000_000, 1)])
        self.assertEqual([k.frame for k in resample_take(invalid)], [1, 3])

    def test_empty_single_sample_and_no_extrapolation(self):
        self.assertEqual(resample_take(take([])), ())
        keys = resample_take(take([observation(250_000_000, .25)]))
        self.assertEqual(len(keys), 1)
        self.assertEqual(keys[0].observation_time_ns, 250_000_000)

    def test_output_cap_and_revalidated_chronology(self):
        original = take([observation(0, 0), observation(1_000_000_000, 1)])
        with self.assertRaises(ValueError):
            resample_take(original, max_output_samples=1)
        object.__setattr__(original, "observations", (observation(0, 0), observation(0, 1)))
        with self.assertRaises(ValueError):
            resample_take(original)

    def test_channel_gap_does_not_block_other_channel(self):
        other = replace(CHANNEL, channel_id="other")
        rows = [observation(0, 0), Observation("other", 0, Pose((0, 0, 0), (1, 0, 0, 0))),
                observation(1_000_000_000, 1),
                Observation("other", 1_000_000_000, Pose((1, 0, 0), (1, 0, 0, 0)))]
        original = take(rows, channels=(CHANNEL, other),
                        gaps=(Gap(400_000_000, 600_000_000, "loss", ("camera",)),))
        keys = resample_take(original)
        self.assertEqual(len([k for k in keys if k.channel_id == "camera"]), 2)
        self.assertEqual(len([k for k in keys if k.channel_id == "other"]), 3)

    def test_origin_and_starting_frame_exact(self):
        original = take([observation(100, 0), observation(500_000_100, .5)],
                        started_at_ns=100, starting_frame=Fraction(11, 2))
        keys = resample_take(original)
        self.assertEqual([k.frame for k in keys], [Fraction(11, 2), Fraction(13, 2)])


    def test_zero_length_boundary_on_grid_splits_at_observed_key(self):
        original = take([observation(0, 0), observation(1_000_000_000, 1),
                         observation(2_000_000_000, 2)],
                        frame_rate=FrameRate(1),
                        gaps=(Gap(1_000_000_000, 1_000_000_000, "recenter"),))
        keys = resample_take(original)
        self.assertEqual([k.segment_index for k in keys], [0, 1, 1])

    def test_zero_length_boundary_between_keys_prevents_interpolation(self):
        original = take([observation(0, 0), observation(2_000_000_000, 2)],
                        frame_rate=FrameRate(1),
                        gaps=(Gap(1_000_000_000, 1_000_000_000, "boundary"),))
        keys = resample_take(original)
        self.assertEqual([k.frame for k in keys], [1, 3])
        self.assertEqual([k.segment_index for k in keys], [0, 1])

    def test_extreme_finite_translation_midpoint_remains_finite(self):
        keys = resample_take(take([observation(0, 1e308),
                                  observation(1_000_000_000, -1e308)]))
        self.assertEqual(keys[1].pose.position[0], 0.0)
        self.assertTrue(all(math.isfinite(k.pose.position[0]) for k in keys))


if __name__ == "__main__":
    unittest.main()
