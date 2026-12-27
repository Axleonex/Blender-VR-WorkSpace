"""Provisional rigid controller-to-camera preview mapping; no Blender API."""
from dataclasses import dataclass
from math import isfinite

from ..coordinates import Calibration, Pose, compose, inverse
from ..capture.schema import CaptureIdentity


def _viewer_scale(value):
    if not isfinite(value) or value <= 0:
        raise ValueError("viewer scale must be positive and finite")


@dataclass(frozen=True)
class CameraMapping:
    identity: CaptureIdentity
    calibration: Calibration
    controller_to_camera_scene: Pose  # offset expressed in scene units

    def __post_init__(self):
        if not isinstance(self.identity, CaptureIdentity) or not isinstance(self.calibration, Calibration):
            raise ValueError("typed capture identity and coordinate calibration required")
        if not isinstance(self.controller_to_camera_scene, Pose):
            raise ValueError("scene-unit offset Pose required")
        if self.calibration.origin_id != self.identity.reference_frame:
            raise ValueError("calibration origin does not match declared scene reference")

    def preview_pose(self, controller_pose, current_identity, *, viewer_scale=1.0):
        _viewer_scale(viewer_scale)
        if current_identity != self.identity:
            raise ValueError("camera mapping identity changed; recalibrate")
        if not isinstance(controller_pose, Pose):
            raise ValueError("metric controller coordinate Pose required")
        # Viewer scale only affects presentation; recorded scene transforms
        # depend on metric tracking and one explicit unit conversion.
        scene_controller = self.calibration.map_pose(controller_pose)
        return compose(scene_controller, self.controller_to_camera_scene)


def calibrate_camera_mapping(controller_pose, camera_scene_pose, calibration, identity, *,
                             viewer_scale=1.0):
    _viewer_scale(viewer_scale)
    if not isinstance(controller_pose, Pose) or not isinstance(camera_scene_pose, Pose):
        raise ValueError("coordinate Poses required")
    if not isinstance(calibration, Calibration) or not isinstance(identity, CaptureIdentity):
        raise ValueError("typed calibration and identity required")
    scene_controller = calibration.map_pose(controller_pose)
    offset = compose(inverse(scene_controller), camera_scene_pose)
    return CameraMapping(identity, calibration, offset)
