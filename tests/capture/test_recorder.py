import unittest
from dataclasses import replace
from bvr_workspatial.capture import (
    CaptureIdentity, CaptureLimits, Channel, Observation, Pose, Recorder,
    RecorderState, StaleTakeToken,
)

IDENTITY = CaptureIdentity("source-1", 1, 2, "mock-runtime", "cal-1", "origin-1")
CHANNEL = Channel("camera", reference_frame="origin-1", calibration_id="cal-1")
POSE = Pose((0, 0, 0), (1, 0, 0, 0))


class RecorderTests(unittest.TestCase):
    def ready(self, limits=None):
        recorder = Recorder()
        token = recorder.arm((CHANNEL,), IDENTITY, limits or CaptureLimits(10, 1000, 100_000))
        recorder.start(token, 100, IDENTITY)
        return recorder, token

    def test_lifecycle_apply_and_stop_idempotent(self):
        recorder, token = self.ready()
        recorder.append(token, Observation("camera", 100, POSE), IDENTITY)
        reviewed = recorder.stop(token)
        self.assertEqual(recorder.state, RecorderState.REVIEW)
        self.assertIs(recorder.stop(token), reviewed)
        self.assertIs(recorder.mark_applied(token, "gateway-1"), reviewed)
        self.assertIs(recorder.mark_applied(token, "gateway-1"), reviewed)
        self.assertEqual(recorder.state, RecorderState.APPLIED)
        with self.assertRaises(ValueError):
            recorder.mark_applied(token, "gateway-2")

    def test_sample_cap_preserves_beginning_without_wrap(self):
        recorder, token = self.ready(CaptureLimits(2, 1000, 100_000))
        recorder.append(token, Observation("camera", 100, POSE), IDENTITY)
        recorder.append(token, Observation("camera", 200, POSE), IDENTITY)
        self.assertEqual(recorder.stop_reason, "sample-capacity")
        self.assertEqual([o.observation_time_ns for o in recorder.take.observations], [100, 200])
        self.assertEqual(recorder.remaining_samples, 0)
        with self.assertRaises(ValueError):
            recorder.append(token, Observation("camera", 300, POSE), IDENTITY)

    def test_duration_cap_does_not_append_overrun(self):
        recorder, token = self.ready(CaptureLimits(10, 50, 100_000))
        recorder.append(token, Observation("camera", 100, POSE), IDENTITY)
        self.assertFalse(recorder.append(token, Observation("camera", 151, POSE), IDENTITY))
        self.assertEqual(recorder.sample_count, 1)
        self.assertEqual(recorder.stop_reason, "duration-capacity")

    def test_exact_duration_endpoint_stops(self):
        recorder, token = self.ready(CaptureLimits(10, 50, 100_000))
        self.assertTrue(recorder.append(token, Observation("camera", 150, POSE), IDENTITY))
        self.assertEqual(recorder.state, RecorderState.REVIEW)

    def test_payload_cap_stops_without_overflow(self):
        recorder = Recorder()
        token = recorder.arm((CHANNEL,), IDENTITY, CaptureLimits(10, 1000, 34_200))
        recorder.start(token, 100, IDENTITY)
        for when in range(100, 110):
            if recorder.state != RecorderState.RECORDING:
                break
            recorder.append(token, Observation("camera", when, POSE), IDENTITY)
        self.assertEqual(recorder.stop_reason, "payload-capacity")
        self.assertLessEqual(recorder.payload_bytes, 34_200)
        self.assertLessEqual(len(recorder.take.to_json().encode("utf-8")), 34_200)

    def test_identity_changes_end_segment(self):
        for field, value in [
            ("session_generation", 9), ("origin_generation", 9),
            ("runtime_identity", "other"), ("source_revision", "changed"),
            ("calibration_id", "changed"),
        ]:
            recorder, token = self.ready()
            recorder.append(token, Observation("camera", 100, POSE), IDENTITY)
            self.assertFalse(recorder.append(token, Observation("camera", 101, POSE),
                                             replace(IDENTITY, **{field: value})))
            self.assertEqual(recorder.state, RecorderState.REVIEW)
            self.assertEqual(recorder.take.gaps[0].reason, "capture-identity-changed")

    def test_interruption_does_not_implicitly_restart(self):
        recorder, token = self.ready()
        recorder.append(token, Observation("camera", 100, POSE), IDENTITY)
        recorder.interrupt(token, 101, "observed-session-loss")
        self.assertEqual(recorder.state, RecorderState.REVIEW)
        with self.assertRaises(ValueError):
            recorder.start(token, 102, IDENTITY)
        self.assertEqual(recorder.take.gaps[0].end_time_ns, None)

    def test_discard_is_temporary_and_fresh_token_invalidates_old(self):
        recorder, old_token = self.ready()
        recorder.append(old_token, Observation("camera", 100, POSE), IDENTITY)
        first = recorder.discard(old_token)
        self.assertIs(recorder.discard(old_token), first)
        token = recorder.arm((CHANNEL,), IDENTITY, CaptureLimits(10, 1000, 100_000))
        self.assertNotEqual(token, old_token)
        with self.assertRaises(StaleTakeToken):
            recorder.stop(old_token)
        with self.assertRaises(StaleTakeToken):
            recorder.mark_applied(old_token, "stale")

    def test_armed_cancel_and_empty_apply(self):
        recorder = Recorder()
        token = recorder.arm((CHANNEL,), IDENTITY, CaptureLimits(10, 1000, 100_000))
        self.assertEqual(recorder.discard(token).observations, ())
        recorder, token = self.ready()
        recorder.stop(token)
        with self.assertRaises(ValueError):
            recorder.mark_applied(token, "gateway")

    def test_duplicate_sample_and_unknown_channel_rejected(self):
        recorder, token = self.ready()
        recorder.append(token, Observation("camera", 100, POSE), IDENTITY)
        for row in [Observation("camera", 100, POSE), Observation("camera", 99, POSE),
                    Observation("unbound", 101, POSE)]:
            with self.assertRaises(ValueError):
                recorder.append(token, row, IDENTITY)
        self.assertEqual(recorder.sample_count, 1)

    def test_admission_and_changed_armed_identity(self):
        recorder = Recorder()
        with self.assertRaises(ValueError):
            recorder.arm((CHANNEL,), IDENTITY, CaptureLimits(10, 1000, 100))
        with self.assertRaises(ValueError):
            recorder.arm((CHANNEL,), IDENTITY, CaptureLimits(10, 1000, 100_000,
                                                           max_storage_bytes=100))
        token = recorder.arm((CHANNEL,), IDENTITY, CaptureLimits(10, 1000, 100_000))
        with self.assertRaises(ValueError):
            recorder.start(token, 100, replace(IDENTITY, session_generation=2))
        self.assertEqual(recorder.state, RecorderState.ARMED)

    def test_apply_requires_receipt_and_discard_cannot_remove_applied(self):
        recorder, token = self.ready()
        recorder.append(token, Observation("camera", 100, POSE), IDENTITY)
        recorder.stop(token)
        with self.assertRaises(ValueError):
            recorder.mark_applied(token, "")
        recorder.mark_applied(token, "successful-gateway-receipt")
        with self.assertRaises(ValueError):
            recorder.discard(token)


    def test_channel_generator_consumed_only_to_admission_cap_plus_one(self):
        count = [0]
        def endless():
            while True:
                count[0] += 1
                if count[0] > 2:
                    raise AssertionError("iterator consumed past cap+1")
                yield CHANNEL
        recorder = Recorder()
        with self.assertRaises(ValueError):
            recorder.arm(endless(), IDENTITY,
                         CaptureLimits(10, 1000, 100_000, max_channels=1))
        self.assertEqual(count[0], 2)
        self.assertEqual(recorder.state, RecorderState.IDLE)


    def test_solver_provenance_filters_preserved(self):
        recorder = Recorder()
        filters = (("binding_profile", "x" * 5000), ("solver_profile", "sixpoint-analytic-v1"))
        token = recorder.arm((CHANNEL,), IDENTITY, CaptureLimits(10,1000,100_000), filters=filters)
        recorder.start(token,100,IDENTITY)
        recorder.append(token,Observation("camera",100,POSE),IDENTITY)
        self.assertEqual(recorder.stop(token).filters, filters)

    def test_atomic_twenty_two_channel_batches_and_exact_duration(self):
        channels = tuple(replace(CHANNEL,channel_id="c"+str(i)) for i in range(22))
        recorder = Recorder()
        token = recorder.arm(channels,IDENTITY,CaptureLimits(44,10,500_000))
        recorder.start(token,100,IDENTITY)
        first = tuple(Observation(c.channel_id,100,POSE) for c in channels)
        final = tuple(Observation(c.channel_id,110,POSE) for c in channels)
        self.assertTrue(recorder.append_batch(token,first,IDENTITY))
        self.assertTrue(recorder.append_batch(token,final,IDENTITY))
        self.assertEqual(recorder.state,RecorderState.REVIEW)
        self.assertEqual(len(recorder.take.observations),44)

    def test_batch_capacity_rejection_does_not_append_partial_frame(self):
        channels = tuple(replace(CHANNEL,channel_id="c"+str(i)) for i in range(22))
        recorder = Recorder()
        token = recorder.arm(channels,IDENTITY,CaptureLimits(30,100,500_000))
        recorder.start(token,100,IDENTITY)
        first = tuple(Observation(c.channel_id,100,POSE) for c in channels)
        second = tuple(Observation(c.channel_id,110,POSE) for c in channels)
        recorder.append_batch(token,first,IDENTITY)
        self.assertFalse(recorder.append_batch(token,second,IDENTITY))
        self.assertEqual(len(recorder.take.observations),22)
        self.assertEqual(recorder.take.gaps[0].reason,"sample-capacity")

    def test_batch_duration_and_payload_stop_are_atomic(self):
        from bvr_workspatial.capture.schema import observation_payload_bytes
        channels = tuple(replace(CHANNEL,channel_id="c"+str(i)) for i in range(22))
        first = tuple(Observation(c.channel_id,100,POSE) for c in channels)
        second = tuple(Observation(c.channel_id,111,POSE) for c in channels)
        probe = Recorder()
        probe.arm(channels,IDENTITY,CaptureLimits(44,100,500_000))
        first_cost = sum(observation_payload_bytes(row)+1 for row in first)
        payload_limit = probe.payload_bytes + first_cost + 10
        for limits in (CaptureLimits(44,10,500_000),CaptureLimits(44,100,payload_limit)):
            recorder = Recorder()
            token = recorder.arm(channels,IDENTITY,limits)
            recorder.start(token,100,IDENTITY)
            recorder.append_batch(token,first,IDENTITY)
            self.assertFalse(recorder.append_batch(token,second,IDENTITY))
            self.assertEqual(recorder.sample_count,22)

    def test_batch_missing_channels_rejected_before_any_append(self):
        channels=(CHANNEL,replace(CHANNEL,channel_id="other"))
        recorder=Recorder()
        token=recorder.arm(channels,IDENTITY,CaptureLimits(10,100,100_000))
        recorder.start(token,100,IDENTITY)
        with self.assertRaises(ValueError):
            recorder.append_batch(token,(Observation("camera",100,POSE),),IDENTITY)
        self.assertEqual(recorder.sample_count,0)


    def test_snapshot_adoption_review_apply_and_discard(self):
        from bvr_workspatial.capture.snapshot import SnapshotObservation, snapshot_take
        snap = snapshot_take((CHANNEL,),(SnapshotObservation(Observation("camera",100,POSE),IDENTITY),),IDENTITY)
        recorder=Recorder()
        self.assertEqual(recorder.adopt_snapshot(snap),snap.take_id)
        self.assertEqual(recorder.state,RecorderState.REVIEW)
        self.assertEqual(recorder.adopt_snapshot(snap),snap.take_id)
        self.assertIs(recorder.mark_applied(snap.take_id,"native-receipt"),snap)
        recorder=Recorder()
        recorder.adopt_snapshot(snap)
        discarded=recorder.discard(snap.take_id)
        self.assertEqual(discarded.filters,snap.filters)
        self.assertEqual(recorder.state,RecorderState.DISCARDED)

    def test_snapshot_adoption_rejects_continuous_and_busy_recording(self):
        recorder,token=self.ready()
        recorder.append(token,Observation("camera",100,POSE),IDENTITY)
        continuous=recorder.stop(token)
        with self.assertRaises(ValueError):
            Recorder().adopt_snapshot(continuous)
        from bvr_workspatial.capture.snapshot import SnapshotObservation,snapshot_take
        snap=snapshot_take((CHANNEL,),(SnapshotObservation(Observation("camera",100,POSE),IDENTITY),),IDENTITY)
        with self.assertRaises(ValueError):
            recorder.adopt_snapshot(snap)


    def test_selected_active_channel_pass_retains_all_metadata(self):
        channels=(CHANNEL,replace(CHANNEL,channel_id="other"))
        recorder=Recorder()
        token=recorder.arm(channels,IDENTITY,CaptureLimits(10,100,100_000),active_channel_ids=("camera",))
        recorder.start(token,100,IDENTITY)
        self.assertTrue(recorder.append_batch(token,(Observation("camera",100,POSE),),IDENTITY))
        with self.assertRaises(ValueError):
            recorder.append(token,Observation("other",101,POSE),IDENTITY)
        take=recorder.stop(token)
        self.assertEqual(take.channels,channels)
        self.assertEqual([row.channel_id for row in take.observations],["camera"])

    def test_active_channel_selection_admission(self):
        recorder=Recorder()
        for selected in ((),("missing",),("camera","camera")):
            with self.assertRaises(ValueError):
                recorder.arm((CHANNEL,),IDENTITY,CaptureLimits(10,100,100_000),active_channel_ids=selected)
        self.assertEqual(recorder.state,RecorderState.IDLE)


if __name__ == "__main__":
    unittest.main()
