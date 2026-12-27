import unittest
from dataclasses import replace
from fractions import Fraction
from uuid import uuid4
from bvr_workspatial.capture import CaptureIdentity, Channel, ChannelKind, Observation, Pose, Take, Validity
from bvr_workspatial.capture.snapshot import PoseSnapshotter, SnapshotObservation, snapshot_take

IDENTITY = CaptureIdentity("s", 1, 1, "mock", "cal", "origin")
CHANNELS = (Channel("tracker", reference_frame="origin", calibration_id="cal"),
            Channel("bone", kind=ChannelKind.SOLVED, target_type="bone",
                    reference_frame="origin", calibration_id="cal", provenance="inferred"))
ROWS = tuple(SnapshotObservation(Observation(c.channel_id, 100,
                         Pose((0, 0, 0), (1, 0, 0, 0))), IDENTITY) for c in CHANNELS)


class SnapshotTests(unittest.TestCase):
    def test_review_pose_identity_raw_solved_and_roundtrip(self):
        reviewed = snapshot_take(CHANNELS, ROWS, IDENTITY, starting_frame=Fraction(5, 2))
        self.assertEqual(reviewed.stop_reason, "pose-snapshot-review")
        self.assertEqual(reviewed.starting_frame, Fraction(5, 2))
        self.assertEqual({c.kind for c in reviewed.channels}, {ChannelKind.RAW, ChannelKind.SOLVED})
        self.assertEqual(Take.from_json(reviewed.to_json()), reviewed)
        self.assertTrue(all(o.validity == Validity.UNKNOWN for o in reviewed.observations))

    def test_unique_take_tokens_and_dispatch_dedup(self):
        a = snapshot_take(CHANNELS, ROWS, IDENTITY)
        b = snapshot_take(CHANNELS, ROWS, IDENTITY)
        self.assertNotEqual(a.take_id, b.take_id)
        maker, command = PoseSnapshotter(), str(uuid4())
        one = maker.snapshot(command, CHANNELS, ROWS, IDENTITY)
        self.assertIs(maker.snapshot(command, CHANNELS, ROWS, IDENTITY), one)

    def test_complete_set_and_same_host_update_required(self):
        for rows in [(), ROWS[:1], ROWS+(ROWS[0],),
                     (ROWS[0], replace(ROWS[1], observation=replace(ROWS[1].observation,
                                                                  observation_time_ns=101)))]:
            with self.assertRaises(ValueError):
                snapshot_take(CHANNELS, rows, IDENTITY)

    def test_mixed_session_origin_and_invalid_rows_rejected(self):
        for rows in [
            (ROWS[0], replace(ROWS[1], identity=replace(IDENTITY, session_generation=2))),
            (ROWS[0], replace(ROWS[1], identity=replace(IDENTITY, origin_generation=2))),
            (ROWS[0], replace(ROWS[1], observation=replace(ROWS[1].observation, validity=Validity.INVALID))),
        ]:
            with self.assertRaises(ValueError):
                snapshot_take(CHANNELS, rows, IDENTITY)

    def test_hardware_timestamps_do_not_claim_simultaneity(self):
        rows = tuple(replace(row, observation=replace(row.observation, hardware_time_ns=index,
                     hardware_clock_id="device"+str(index))) for index,row in enumerate(ROWS))
        reviewed = snapshot_take(CHANNELS, rows, IDENTITY)
        self.assertIn(("temporal_alignment","one-host-update;hardware-simultaneity-unverified"), reviewed.filters)

    def test_snapshot_metadata_admission(self):
        with self.assertRaises(ValueError):
            snapshot_take(CHANNELS, ROWS, IDENTITY, max_channels=1)
        with self.assertRaises(ValueError):
            snapshot_take(CHANNELS, ROWS, IDENTITY, max_payload_bytes=10)

    def test_snapshot_capacity_and_stale_duplicate_identity(self):
        maker, command = PoseSnapshotter(max_commands=1), str(uuid4())
        maker.snapshot(command, CHANNELS, ROWS, IDENTITY)
        with self.assertRaises(ValueError):
            maker.snapshot(str(uuid4()), CHANNELS, ROWS, IDENTITY)
        with self.assertRaises(ValueError):
            maker.snapshot(command, CHANNELS, ROWS, replace(IDENTITY, session_generation=2))


    def test_instance_expires_on_identity_change_before_command_lookup(self):
        maker, old_command = PoseSnapshotter(), str(uuid4())
        maker.snapshot(old_command, CHANNELS, ROWS, IDENTITY)
        changed = replace(IDENTITY, session_generation=IDENTITY.session_generation+1)
        changed_rows = tuple(replace(row, identity=changed) for row in ROWS)
        with self.assertRaises(ValueError):
            maker.snapshot(str(uuid4()), CHANNELS, changed_rows, changed)
        with self.assertRaises(ValueError):
            maker.snapshot(old_command, CHANNELS, ROWS, IDENTITY)
        fresh = PoseSnapshotter().snapshot(str(uuid4()), CHANNELS, changed_rows, changed)
        self.assertEqual(fresh.identity, changed)

    def test_snapshot_bounded_channel_and_observation_iterables(self):
        def guarded_endless(value, maximum_reads, count):
            while True:
                count[0] += 1
                if count[0] > maximum_reads:
                    raise AssertionError("iterator consumed past cap+1")
                yield value
        channel_count = [0]
        with self.assertRaises(ValueError):
            snapshot_take(guarded_endless(CHANNELS[0], 2, channel_count),
                          ROWS, IDENTITY, max_channels=1)
        self.assertEqual(channel_count[0], 2)
        observation_count = [0]
        with self.assertRaises(ValueError):
            snapshot_take(CHANNELS, guarded_endless(ROWS[0], 3, observation_count),
                          IDENTITY, max_channels=2)
        self.assertEqual(observation_count[0], 3)

    def test_duplicate_dispatch_bounded_before_consuming_iterables(self):
        maker, command = PoseSnapshotter(), str(uuid4())
        maker.snapshot(command, CHANNELS, ROWS, IDENTITY, max_channels=2)
        count = [0]
        def endless():
            while True:
                count[0] += 1
                if count[0] > 3:
                    raise AssertionError("duplicate consumed past cap+1")
                yield ROWS[0]
        with self.assertRaises(ValueError):
            maker.snapshot(command, CHANNELS, endless(), IDENTITY, max_channels=2)
        self.assertEqual(count[0], 3)


if __name__ == "__main__":
    unittest.main()
