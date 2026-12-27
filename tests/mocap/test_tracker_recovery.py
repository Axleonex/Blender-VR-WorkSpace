import unittest
from bvr_workspatial.mocap.bindings import Binding,BindingProfile,REQUIRED_ROLES
from bvr_workspatial.mocap.device_registry import DeviceObservation,DeviceRegistry,Validity,CaptureState


def registry():
    result=DeviceRegistry(BindingProfile("p",tuple(Binding(role,role,role,True) for role in REQUIRED_ROLES)))
    result.update(snapshot(),1)
    return result


def snapshot(session=1,missing=None,validity=Validity.VALID):
    return tuple(DeviceObservation(role,role,session,role,validity,True) for role in REQUIRED_ROLES if role != missing)


class RecoveryTests(unittest.TestCase):
    def test_missing_required_role_suspends_and_held_record_cannot_restart(self):
        r=registry()
        self.assertTrue(r.arm(calibration_binding_identity=r.binding_identity,calibration_valid=True,activation_pressed=True))
        r.update(snapshot(missing="waist"),1)
        self.assertEqual(r.capture_state,CaptureState.SUSPENDED)
        r.update(snapshot(),1)
        self.assertFalse(r.arm(calibration_binding_identity=r.binding_identity,calibration_valid=True,activation_pressed=True))
        self.assertFalse(r.arm(calibration_binding_identity=r.binding_identity,calibration_valid=True,activation_pressed=False))
        self.assertTrue(r.arm(calibration_binding_identity=r.binding_identity,calibration_valid=True,activation_pressed=True))

    def test_stationary_snapshot_does_not_diagnose_loss(self):
        r=registry()
        r.arm(calibration_binding_identity=r.binding_identity,calibration_valid=True,activation_pressed=True)
        identity=r.binding_identity
        for _ in range(20): r.update(snapshot(),1)
        self.assertEqual(r.capture_state,CaptureState.ARMED)
        self.assertEqual(identity,r.binding_identity)

    def test_unknown_validity_suspends_strict_capture(self):
        r=registry()
        r.arm(calibration_binding_identity=r.binding_identity,calibration_valid=True,activation_pressed=True)
        r.update(snapshot(validity=Validity.UNKNOWN),1)
        self.assertEqual(r.capture_state,CaptureState.SUSPENDED)
        self.assertIsNotNone(r.validity_limit)

    def test_manual_unknown_mode_explicit_not_loss_detection_guarantee(self):
        r=registry()
        r.update(snapshot(validity=Validity.UNKNOWN),1)
        self.assertTrue(r.arm(calibration_binding_identity=r.binding_identity,calibration_valid=True,activation_pressed=True,allow_manual_unknown=True))
        r.update(snapshot(validity=Validity.UNKNOWN),1)
        self.assertEqual(r.capture_state,CaptureState.ARMED)
        self.assertIsNotNone(r.validity_limit)

    def test_session_change_invalidates_even_stable_roles(self):
        r=registry()
        r.arm(calibration_binding_identity=r.binding_identity,calibration_valid=True,activation_pressed=True)
        identity=r.binding_identity
        r.update(snapshot(session=2),2)
        self.assertNotEqual(identity,r.binding_identity)
        self.assertEqual(r.capture_state,CaptureState.SUSPENDED)
        self.assertFalse(r.arm(calibration_binding_identity=r.binding_identity,calibration_valid=True,activation_pressed=True))

    def test_invalid_calibration_never_arms(self):
        r=registry()
        self.assertFalse(r.arm(calibration_binding_identity=r.binding_identity,calibration_valid=False,activation_pressed=True))
        self.assertEqual(r.capture_state,CaptureState.IDLE)

    def test_profile_change_invalidates_old_calibration_authority(self):
        r=registry()
        old=r.binding_identity
        r.set_profile(BindingProfile("different",r.profile.bindings))
        self.assertNotEqual(old,r.binding_identity)
        self.assertFalse(r.can_arm())


    def test_reassignment_requires_matching_calibration_identity(self):
        r=registry()
        old=r.binding_identity
        r.update(snapshot(missing="waist"),1)
        r.update(snapshot(),1)
        r.arm(calibration_binding_identity=old,calibration_valid=True,activation_pressed=False)
        self.assertFalse(r.arm(calibration_binding_identity=old,calibration_valid=True,activation_pressed=True))
        r.arm(calibration_binding_identity=r.binding_identity,calibration_valid=True,activation_pressed=False)
        self.assertTrue(r.arm(calibration_binding_identity=r.binding_identity,calibration_valid=True,activation_pressed=True))

    def test_detected_lost_role_suspends_without_inventing_unknown_loss(self):
        r=registry()
        r.arm(calibration_binding_identity=r.binding_identity,calibration_valid=True,activation_pressed=True)
        r.update(snapshot(validity=Validity.LOST),1)
        self.assertEqual(r.capture_state,CaptureState.SUSPENDED)
        self.assertFalse(r.can_arm(allow_manual_unknown=True))

    def test_mixed_session_snapshot_revokes_prior_authority(self):
        r=registry()
        r.arm(calibration_binding_identity=r.binding_identity,calibration_valid=True,activation_pressed=True)
        with self.assertRaises(ValueError): r.update(snapshot(session=2),1)
        self.assertFalse(r.can_arm())
        self.assertEqual(r.capture_state,CaptureState.SUSPENDED)
