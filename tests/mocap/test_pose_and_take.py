import unittest
from unittest.mock import patch
from uuid import uuid4
from bvr_workspatial.coordinates import Pose
from bvr_workspatial.puppetry.rig_adapter import reference_contract
from bvr_workspatial.mocap.bindings import Binding,BindingProfile,REQUIRED_ROLES
from bvr_workspatial.mocap.calibration import Calibration,CalibrationIdentity
from bvr_workspatial.mocap.device_registry import DeviceRegistry,DeviceObservation,Validity
from bvr_workspatial.capture.schema import CaptureIdentity,ChannelKind
from bvr_workspatial.capture.recorder import CaptureLimits,RecorderState
from bvr_workspatial.tools.live_mocap import LiveMocapSession


def fixture(validity=Validity.VALID,allow_unknown=False,limits=None):
    contract=reference_contract()
    registry=DeviceRegistry(BindingProfile("p",tuple(Binding(r,r,r,True) for r in REQUIRED_ROLES)))
    obs=tuple(DeviceObservation(r,r,1,r,validity,True) for r in REQUIRED_ROLES)
    registry.update(obs,1)
    calibration=Calibration(CalibrationIdentity(registry.binding_identity,"origin",contract.fingerprint),
                            Pose(),Pose(),1,(1,1,1),tuple((r,Pose()) for r in REQUIRED_ROLES))
    identity=CaptureIdentity(contract.fingerprint,1,0,"runtime",calibration.fingerprint,"origin")
    session=LiveMocapSession(contract,registry,calibration,identity,allow_manual_unknown=allow_unknown,limits=limits)
    poses={r:contract.by_name[b].rest_pose for r,b in contract.role_bones}
    return session,poses,obs


class PoseAndTakeTests(unittest.TestCase):
    def setUp(self):
        # Capture contract checks use an explicit deterministic solver clock.
        clock=patch("bvr_workspatial.mocap.live_solver.perf_counter_ns",return_value=0)
        clock.start();self.addCleanup(clock.stop)

    def test_snap_pose_has_raw_and_basis_and_is_deduplicated(self):
        session,poses,obs=fixture();session.update(poses,obs,100)
        command=str(uuid4());take=session.snap_pose(command)
        self.assertEqual(take,session.snap_pose(command))
        self.assertEqual(len(take.observations),22)
        self.assertEqual(session.recorder.state,RecorderState.REVIEW)
        self.assertEqual(sum(c.kind is ChannelKind.RAW for c in take.channels),6)
        self.assertEqual(sum(c.kind is ChannelKind.SOLVED for c in take.channels),16)
        self.assertEqual(take,session.review)
    def test_continuous_take_retains_source_metadata_and_editable_basis(self):
        session,poses,obs=fixture();session.update(poses,obs,100)
        session.release_activation();session.arm();session.start(150)
        session.update(poses,obs,200);session.update(poses,obs,300)
        take=session.stop()
        self.assertEqual(len(take.observations),44)
        self.assertIn("calibration",dict(take.filters))
        self.assertIn("bone:root",session.publication_mapping)
        self.assertEqual(take,session.stop())
    def test_missing_role_ends_segment_and_reconnect_cannot_restart(self):
        session,poses,obs=fixture();session.update(poses,obs,100)
        session.release_activation();session.arm();session.start(150);session.update(poses,obs,200)
        reduced=dict(poses);reduced.pop("waist")
        with self.assertRaises(ValueError):session.update(reduced,obs[:-3]+obs[-2:],300)
        self.assertEqual(session.recorder.state,RecorderState.REVIEW)
        self.assertEqual(len(session.review.observations),22)
        self.assertTrue(session.review.gaps)
        with self.assertRaises(ValueError):session.update(poses,obs,400)
        with self.assertRaises(ValueError):session.start(500)
    def test_unknown_validity_requires_explicit_manual_mode(self):
        session,poses,obs=fixture(Validity.UNKNOWN)
        with self.assertRaises(ValueError):session.update(poses,obs,100)
        session,poses,obs=fixture(Validity.UNKNOWN,True)
        session.update(poses,obs,100);session.release_activation();session.arm();session.start(150)
        session.update(poses,obs,200);take=session.stop()
        self.assertTrue(all(o.validity.value=="unknown" for o in take.observations))
    def test_capacity_never_retains_partial_solver_frame(self):
        limits=CaptureLimits(23,1_000_000_000,4*1024*1024)
        session,poses,obs=fixture(limits=limits);session.update(poses,obs,100)
        session.release_activation();session.arm();session.start(150)
        session.update(poses,obs,200);session.update(poses,obs,300)
        self.assertEqual(session.recorder.state,RecorderState.REVIEW)
        self.assertEqual(len(session.review.observations),22)
    def test_duplicate_update_does_not_append_old_measurements(self):
        session,poses,obs=fixture();session.update(poses,obs,100)
        with self.assertRaises(ValueError):session.update(poses,obs,100)
        self.assertTrue(session.suspended)
    def test_source_change_suspends_before_capture(self):
        session,poses,obs=fixture();session.source_current=lambda:"changed"
        with self.assertRaises(ValueError):session.update(poses,obs,100)
        self.assertIsNone(session.last_frame)


    def test_stale_timestamp_while_recording_still_revokes_authority(self):
        session,poses,obs=fixture();session.update(poses,obs,100)
        session.release_activation();session.arm();session.start(150);session.update(poses,obs,200)
        with self.assertRaises(ValueError):session.update(poses,obs,50)
        self.assertTrue(session.suspended)
        self.assertEqual(session.recorder.state,RecorderState.REVIEW)
        self.assertEqual(len(session.review.observations),22)
