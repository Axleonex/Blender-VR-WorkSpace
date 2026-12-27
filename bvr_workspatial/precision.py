"""Explicit finite scene-unit precision with bounded caller-selected steps."""
from dataclasses import dataclass
from math import isfinite, sin, cos
from .coordinates import Pose, quaternion_multiply

def meters_to_scene(value, scene_units_per_meter):
    if not isfinite(value) or not isfinite(scene_units_per_meter) or scene_units_per_meter <= 0:
        raise ValueError("Invalid metric value/unit conversion")
    result = value*scene_units_per_meter
    if not isfinite(result):
        raise ValueError("Converted value overflow")
    return result

def scalar_entry(value, unit, scene_units_per_meter, minimum, maximum):
    conversions = {"m":1.0,"cm":0.01,"mm":0.001}
    if unit not in conversions or not all(isfinite(x) for x in (minimum,maximum)) or minimum > maximum:
        raise ValueError("Unsupported unit/range")
    result = meters_to_scene(float(value)*conversions[unit],scene_units_per_meter)
    if not minimum <= result <= maximum:
        raise ValueError("Value outside admitted range")
    return result

@dataclass(frozen=True)
class StepSelection:
    steps: tuple
    index: int = 0

    def __post_init__(self):
        values = tuple(float(x) for x in self.steps)
        if not values or len(values)>16 or not all(isfinite(x) and x>0 for x in values):
            raise ValueError("Provide 1-16 positive finite step sizes")
        if not isinstance(self.index,int) or not 0 <= self.index < len(values):
            raise ValueError("Invalid selected step")
        object.__setattr__(self,"steps",values)

    @property
    def value(self):
        return self.steps[self.index]

def translation_nudge(pose, axis, direction, step):
    if axis not in (0,1,2) or direction not in (-1,1) or not isfinite(step) or step <= 0:
        raise ValueError("Invalid nudge")
    p = list(pose.position)
    p[axis] += direction*step
    return Pose(tuple(p),pose.rotation)

def rotation_nudge(pose, axis, direction, radians, frame="world"):
    if axis not in (0,1,2) or direction not in (-1,1) or not isfinite(radians) or radians <= 0 or frame not in ("world","local"):
        raise ValueError("Invalid rotation nudge/frame")
    xyz = [0.0]*3
    xyz[axis] = sin(direction*radians/2)
    q = (cos(radians/2),)+tuple(xyz)
    r = quaternion_multiply(q,pose.rotation) if frame=="world" else quaternion_multiply(pose.rotation,q)
    return Pose(pose.position,r)

class NudgeRepeater:
    """Explicit caller intervals. Release clears repeat; no implicit timer."""
    def __init__(self, delay, interval):
        if not all(isfinite(x) and x>0 for x in (delay,interval)):
            raise ValueError("Positive repeat intervals required")
        self.delay,self.interval = delay,interval
        self.next_time = None
        self.last_time = None

    def press(self, now):
        self._clock(now)
        if self.next_time is not None:
            return False
        self.next_time = now+self.delay
        return True

    def poll(self, now):
        self._clock(now)
        if self.next_time is None or now < self.next_time:
            return False
        # At most one command per poll; never backlog a stalled clock.
        self.next_time = now+self.interval
        return True

    def release(self):
        self.next_time = None

    def _clock(self, now):
        if not isfinite(now) or (self.last_time is not None and now<self.last_time):
            raise ValueError("Finite monotonic clock required")
        self.last_time = now
