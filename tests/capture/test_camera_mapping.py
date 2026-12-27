import math
import unittest
from dataclasses import replace
from bvr_workspatial.coordinates import Calibration, Pose
from bvr_workspatial.capture import CaptureIdentity
from bvr_workspatial.tools.camera_record import calibrate_camera_mapping

IDENTITY = CaptureIdentity("camera-source",1,1,"mock","cal","origin")


class CameraMappingTests(unittest.TestCase):
    def test_calibration_reconstructs_camera_and_preserves_source(self):
        controller = Pose((1,0,0))
        camera = Pose((3,2,0))
        calibration = Calibration(origin_id="origin")
        mapping = calibrate_camera_mapping(controller,camera,calibration,IDENTITY)
        self.assertEqual(mapping.preview_pose(controller,IDENTITY),camera)
        preview = mapping.preview_pose(Pose((2,0,0)),IDENTITY)
        self.assertEqual(preview.position,(4,2,0))
        self.assertEqual(camera.position,(3,2,0))

    def test_metric_conversion_once_and_viewer_scale_invariance(self):
        calibration = Calibration(scene_units_per_meter=100,origin_id="origin")
        mapping = calibrate_camera_mapping(Pose((1,0,0)),Pose((150,0,0)),calibration,IDENTITY)
        small = mapping.preview_pose(Pose((2,0,0)),IDENTITY,viewer_scale=.1)
        large = mapping.preview_pose(Pose((2,0,0)),IDENTITY,viewer_scale=10)
        self.assertEqual(small,large)
        self.assertEqual(small.position,(250,0,0))

    def test_rotation_offset_and_nonidentity_scene_frame(self):
        half = math.sqrt(.5)
        calibration = Calibration(tracking_to_scene=Pose((10,0,0)),origin_id="origin")
        mapping = calibrate_camera_mapping(Pose(),Pose((11,0,0)),calibration,IDENTITY)
        preview = mapping.preview_pose(Pose(rotation=(half,0,0,half)),IDENTITY)
        self.assertAlmostEqual(preview.position[0],10)
        self.assertAlmostEqual(preview.position[1],1)
        self.assertAlmostEqual(preview.rotation[0],half)

    def test_identity_origin_and_viewer_scale_validation(self):
        mapping = calibrate_camera_mapping(Pose(),Pose(),Calibration(origin_id="origin"),IDENTITY)
        for identity in [replace(IDENTITY,session_generation=2),replace(IDENTITY,origin_generation=2),
                         replace(IDENTITY,source_revision="changed")]:
            with self.assertRaises(ValueError):
                mapping.preview_pose(Pose(),identity)
        with self.assertRaises(ValueError):
            calibrate_camera_mapping(Pose(),Pose(),Calibration(origin_id="wrong"),IDENTITY)
        for scale in [0,-1,float("nan"),float("inf")]:
            with self.assertRaises(ValueError):
                mapping.preview_pose(Pose(),IDENTITY,viewer_scale=scale)


if __name__ == "__main__":
    unittest.main()
