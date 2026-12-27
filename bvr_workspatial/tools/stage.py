"""Pure staging previews; never touches Blender source objects."""
from dataclasses import dataclass
from math import sqrt, isfinite
from ..coordinates import Pose, compose, inverse, finite_vector

def _dot(a,b):
    return sum(x*y for x,y in zip(a,b))

def _cross(a,b):
    return (a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0])

def _unit(a):
    n = sqrt(_dot(a,a))
    if n < 1e-10:
        raise ValueError("Degenerate aim direction or parallel up vector")
    return tuple(x/n for x in a)

def place(initial_pose, target_position):
    return Pose(finite_vector(target_position), initial_pose.rotation)

def aim(initial_pose, target_position, up=(0.0,1.0,0.0)):
    """Camera local -Z looks at target; local +Y follows projected up."""
    target = finite_vector(target_position)
    up = finite_vector(up)
    forward = _unit(tuple(b-a for a,b in zip(initial_pose.position,target)))
    right = _unit(_cross(forward, up))
    actual_up = _cross(right,forward)
    back = tuple(-x for x in forward)
    # Rotation matrix columns are world coordinates of local X, Y, Z.
    m = [[right[i],actual_up[i],back[i]] for i in range(3)]
    trace = m[0][0]+m[1][1]+m[2][2]
    if trace > 0:
        s = sqrt(trace+1.0)*2
        q = (s/4, (m[2][1]-m[1][2])/s, (m[0][2]-m[2][0])/s, (m[1][0]-m[0][1])/s)
    else:
        i = max(range(3), key=lambda j: m[j][j])
        j,k = (i+1)%3,(i+2)%3
        s = sqrt(1+m[i][i]-m[j][j]-m[k][k])*2
        xyz = [0.0]*3
        xyz[i] = s/4
        xyz[j] = (m[j][i]+m[i][j])/s
        xyz[k] = (m[k][i]+m[i][k])/s
        q = ((m[k][j]-m[j][k])/s,)+tuple(xyz)
    return Pose(initial_pose.position,q)

@dataclass(frozen=True)
class GrabReference:
    initial_pose: Pose
    hand_pose: Pose
    relative_offset: Pose
    gain: float = 1.0

    def __post_init__(self):
        if not isfinite(self.gain) or self.gain <= 0:
            raise ValueError("Manipulation gain must be positive and finite")

def capture_grab(initial_pose, hand_pose, gain=1.0):
    return GrabReference(initial_pose,hand_pose,compose(inverse(hand_pose),initial_pose),gain)

def free_grab(reference, hand_pose):
    raw = compose(hand_pose,reference.relative_offset)
    # Gain affects displacement from capture reference, never viewer scale.
    p = tuple(a+(b-a)*reference.gain for a,b in zip(reference.initial_pose.position,raw.position))
    return Pose(p,raw.rotation)
