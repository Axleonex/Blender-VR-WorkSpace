"""Provisional pure rigid transforms. Scene units and viewer scale are separate."""
from dataclasses import dataclass
from math import isfinite, sqrt

def finite_vector(value, length=3):
    value = tuple(float(x) for x in value)
    if len(value) != length or not all(isfinite(x) for x in value):
        raise ValueError("Expected a finite vector of length %d" % length)
    return value

def normalize_quaternion(value):
    q = finite_vector(value, 4)
    scale = max(abs(x) for x in q)
    if scale == 0:
        raise ValueError("Zero quaternion")
    scaled = tuple(x/scale for x in q)
    n = sqrt(sum(x*x for x in scaled))
    return tuple(x/n for x in scaled)

@dataclass(frozen=True)
class Pose:
    position: tuple = (0.0, 0.0, 0.0)
    rotation: tuple = (1.0, 0.0, 0.0, 0.0)

    def __post_init__(self):
        object.__setattr__(self, "position", finite_vector(self.position))
        object.__setattr__(self, "rotation", normalize_quaternion(self.rotation))

def quaternion_multiply(a, b):
    w,x,y,z = a
    v,i,j,k = b
    return (w*v-x*i-y*j-z*k, w*i+x*v+y*k-z*j,
            w*j-x*k+y*v+z*i, w*k+x*j-y*i+z*v)

def rotate_vector(rotation, vector):
    q = normalize_quaternion(rotation)
    v = finite_vector(vector)
    conjugate = (q[0], -q[1], -q[2], -q[3])
    return quaternion_multiply(quaternion_multiply(q, (0.0,)+v), conjugate)[1:]

def transform_point(pose, point):
    v = rotate_vector(pose.rotation, point)
    return tuple(a+b for a,b in zip(pose.position, v))

def compose(parent, child):
    return Pose(transform_point(parent, child.position),
                quaternion_multiply(parent.rotation, child.rotation))

def inverse(pose):
    q = pose.rotation
    r = (q[0], -q[1], -q[2], -q[3])
    return Pose(rotate_vector(r, tuple(-x for x in pose.position)), r)

@dataclass(frozen=True)
class Calibration:
    tracking_to_scene: Pose = Pose()
    scene_units_per_meter: float = 1.0
    tool_offset: Pose = Pose()
    origin_id: str = "unverified"

    def __post_init__(self):
        if not isinstance(self.tracking_to_scene,Pose) or not isinstance(self.tool_offset,Pose):
            raise TypeError("Immutable calibration poses required")
        if not isinstance(self.origin_id,str) or not self.origin_id:
            raise ValueError("Immutable origin identity required")
        if not isfinite(self.scene_units_per_meter) or self.scene_units_per_meter <= 0:
            raise ValueError("Scene unit conversion must be positive and finite")

    def map_pose(self, tracked_pose):
        # The tracking/tool translation is metric; convert exactly once.
        metric = compose(tracked_pose, self.tool_offset)
        scene = Pose(tuple(x*self.scene_units_per_meter for x in metric.position),
                     metric.rotation)
        return compose(self.tracking_to_scene, scene)

def physical_size_in_scene(meters, viewer_scale, scene_units_per_meter):
    values = (meters, viewer_scale, scene_units_per_meter)
    if not all(isfinite(x) and x > 0 for x in values):
        raise ValueError("Physical size, viewer scale and unit conversion must be positive")
    return meters * viewer_scale * scene_units_per_meter
