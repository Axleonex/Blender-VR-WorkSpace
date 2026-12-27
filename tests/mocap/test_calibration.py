import math
import unittest
from bvr_workspatial.coordinates import Pose,compose
from bvr_workspatial.mocap.calibration import Calibration,CalibrationIdentity,neutral_attachment_offset


IDENTITY=CalibrationIdentity("binding","origin","rig")


def calibration(**kwargs):
    values=dict(identity=IDENTITY,tracking_to_scene=Pose(),rig_to_scene=Pose(),
                scene_units_per_meter=1.0,rig_scale=(1.0,1.0,1.0))
    values.update(kwargs)
    return Calibration(**values)


class CalibrationTests(unittest.TestCase):
    def assertPoseClose(self,pose,position,rotation=None):
        for actual,expected in zip(pose.position,position): self.assertAlmostEqual(actual,expected)
        if rotation:
            self.assertAlmostEqual(abs(sum(a*b for a,b in zip(pose.rotation,rotation))),1.0)

    def test_metric_conversion_once_and_object_scale_once(self):
        c=calibration(tracking_to_scene=Pose((10,0,0)),rig_to_scene=Pose((4,0,0)),
                      scene_units_per_meter=2,rig_scale=(2,2,2),
                      attachment_offsets=(("left_hand",Pose((0.5,0,0))),))
        self.assertPoseClose(c.target_in_rig("left_hand",Pose((1,0,0)),identity=IDENTITY),(4.5,0,0))

    def test_known_rotation_and_handedness(self):
        z=math.sqrt(0.5)
        c=calibration(tracking_to_scene=Pose((0,0,0),(z,0,0,z)),attachment_offsets=(("head",Pose()),))
        self.assertPoseClose(c.target_in_rig("head",Pose((1,0,0)),identity=IDENTITY),(0,1,0),(z,0,0,z))

    def test_neutral_offset_contains_translation_and_rotation(self):
        tracker=Pose((1,0,0),(0,0,0,1))
        desired=Pose((1,1,0))
        offset=neutral_attachment_offset(tracker,desired)
        actual=compose(tracker,offset)
        self.assertPoseClose(actual,desired.position,desired.rotation)

    def test_recenter_binding_rig_changes_rejected(self):
        c=calibration()
        for key in ("binding_identity","origin_identity","rig_identity"):
            values=dict(binding_identity="binding",origin_identity="origin",rig_identity="rig")
            values[key]="changed"
            with self.assertRaises(ValueError):
                c.target_in_rig("waist",Pose(),identity=CalibrationIdentity(**values))

    def test_nonuniform_mirrored_zero_and_nonfinite_rejected(self):
        for scale in ((1,2,1),(-1,1,1),(0,0,0),(float("nan"),1,1)):
            with self.assertRaises(ValueError): calibration(rig_scale=scale)
        for units in (0,-1,float("inf")):
            with self.assertRaises(ValueError): calibration(scene_units_per_meter=units)

    def test_viewer_scale_is_not_calibration_parameter(self):
        with self.assertRaises(TypeError): calibration(viewer_scale=10)

    def test_roundtrip_version_dimensions_and_offsets(self):
        c=calibration(attachment_offsets=(("head",Pose((0,0,0.1))),),
                      performer_dimensions_m=(("height",1.8),("leg_length",0.9)))
        restored=Calibration.from_json(c.to_json())
        self.assertEqual(c.fingerprint,restored.fingerprint)
        self.assertPoseClose(restored.target_in_rig("head",Pose(),identity=IDENTITY),(0,0,0.1))

    def test_invalid_axes_dimensions_and_roles_rejected(self):
        for values in ({"up":(0,0,0)},{"forward":(0,0,1)},
                       {"performer_dimensions_m":(("height",-1),)},
                       {"attachment_offsets":(("unknown",Pose()),)},
                       {"attachment_offsets":(("head",Pose()),("head",Pose()))}):
            with self.assertRaises(ValueError): calibration(**values)


    def test_full_body_calibration_requires_explicit_six_point_offsets(self):
        from bvr_workspatial.mocap.bindings import REQUIRED_ROLES
        with self.assertRaises(ValueError): calibration().assert_complete_attachments()
        calibration(attachment_offsets=tuple((role,Pose()) for role in REQUIRED_ROLES)).assert_complete_attachments()


    def test_published_calibration_detaches_mutable_rows(self):
        offsets=[["head",Pose((0,0,1))]]
        dimensions=[["height",1.8]]
        c=calibration(attachment_offsets=offsets,performer_dimensions_m=dimensions)
        old=c.fingerprint
        target=c.target_in_rig("head",Pose(),identity=IDENTITY)
        offsets[0][1]=Pose((0,0,99))
        dimensions[0][1]=9.9
        self.assertEqual(old,c.fingerprint)
        self.assertEqual(target,c.target_in_rig("head",Pose(),identity=IDENTITY))

    def test_requested_role_needs_its_explicit_offset(self):
        c=calibration(attachment_offsets=(("head",Pose()),))
        with self.assertRaises(ValueError):
            c.target_in_rig("waist",Pose(),identity=IDENTITY)

    def test_calibration_rejects_mutable_wrong_type_rows(self):
        for values in (
                {"identity":["binding","origin","rig"]},
                {"tracking_to_scene":[0,0,0]},
                {"rig_to_scene":[0,0,0]},
                {"attachment_offsets":((["head"],Pose()),)},
                {"attachment_offsets":(("head",[0,0,0]),)},
                {"performer_dimensions_m":((["height"],1.8),)},
                {"performer_dimensions_m":(("height",[1.8]),)}):
            with self.subTest(values=values):
                with self.assertRaises(ValueError): calibration(**values)
