"""Bounded analytic six-point solve with explicit measured/inferred provenance."""
from dataclasses import dataclass
import math
from time import perf_counter_ns
from ..coordinates import Pose,compose,inverse,rotate_vector,transform_point
from ..puppetry.rig_adapter import RigContract,direction_quaternion
from .bindings import REQUIRED_ROLES


def add(a,b):return tuple(x+y for x,y in zip(a,b))
def sub(a,b):return tuple(x-y for x,y in zip(a,b))
def mul(a,s):return tuple(x*s for x in a)
def dot(a,b):return sum(x*y for x,y in zip(a,b))
def cross(a,b):return (a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0])
def length(a):return math.sqrt(dot(a,a))
def unit(a,fallback=(0,0,1)):
    n=length(a)
    return mul(a,1/n) if n>1e-10 else fallback


def two_bone(root,target,a,b,pole):
    """Fixed lengths, deterministic pole plane; unreachable target is clamped."""
    delta=sub(target,root);distance=length(delta)
    axis=unit(delta)
    minimum=abs(a-b)+1e-6;maximum=a+b-1e-6
    reach=max(minimum,min(maximum,distance))
    endpoint=add(root,mul(axis,reach))
    pole_plane=sub(pole,mul(axis,dot(pole,axis)))
    if length(pole_plane)<1e-8:
        fallback=(1,0,0) if abs(axis[0])<.8 else (0,1,0)
        pole_plane=sub(fallback,mul(axis,dot(fallback,axis)))
    bend=unit(pole_plane)
    along=(a*a-b*b+reach*reach)/(2*reach)
    height=math.sqrt(max(0,a*a-along*along))
    joint=add(root,add(mul(axis,along),mul(bend,height)))
    return joint,endpoint,abs(reach-distance)>1e-5


@dataclass(frozen=True)
class SolverSettings:
    max_solve_ns: int = 10_000_000
    foot_floor: float | None = None

    def __post_init__(self):
        if type(self.max_solve_ns) is not int or self.max_solve_ns<=0:
            raise ValueError("Positive explicit solve budget required")
        if self.foot_floor is not None and not math.isfinite(self.foot_floor):
            raise ValueError("Finite declared rig-space foot floor required")


@dataclass(frozen=True)
class SolvedFrame:
    rig_fingerprint: str
    binding_identity: str
    calibration_id: str
    observation_ns: int
    armature_poses: tuple
    basis_poses: tuple
    classifications: tuple
    reach_clamped: tuple
    solve_ns: int

    def __post_init__(self):
        for field in ("armature_poses","basis_poses","classifications"):
            object.__setattr__(self,field,tuple(tuple(row) for row in getattr(self,field)))
        object.__setattr__(self,"reach_clamped",tuple(self.reach_clamped))


class SixPointSolver:
    def __init__(self,contract,settings=SolverSettings()):
        if type(contract) is not RigContract or type(settings) is not SolverSettings:
            raise ValueError("Admitted immutable rig contract and settings required")
        if set(dict(contract.role_bones)) != set(REQUIRED_ROLES):
            raise ValueError("Exactly the six-point rig role map is required")
        self.contract=contract;self.settings=settings
        self.last_frame=None

    def solve(self,role_poses,*,binding_identity,calibration_id,observation_ns):
        started=perf_counter_ns()
        if type(observation_ns) is not int or observation_ns<0 or not binding_identity or not calibration_id:
            raise ValueError("Observed host time and current identities required")
        poses=dict(role_poses)
        if set(poses)!=set(REQUIRED_ROLES) or any(type(p) is not Pose for p in poses.values()):
            raise ValueError("Complete typed calibrated six-point update required")
        if self.last_frame is not None:
            if observation_ns<=self.last_frame.observation_ns:
                raise ValueError("Duplicate or nonmonotonic solver update")
            if binding_identity!=self.last_frame.binding_identity or calibration_id!=self.last_frame.calibration_id:
                raise ValueError("Solver identity changed; create a fresh calibrated solver")
        bones=self.contract.by_name
        root=poses["waist"];head=poses["head"]
        delta=compose(root,inverse(bones["root"].rest_pose))
        output={"root":root,"head":head}
        labels={"root":"measured-target","head":"measured-target"}
        # Chest/neck are inferred between tracked pelvis and head, with root orientation.
        root_head=root.position
        line=sub(head.position,root_head)
        if length(line)<.15:raise ValueError("Head/pelvis separation is outside the admitted rig envelope")
        spine_head=add(root_head,mul(line,.1/.61))
        chest_head=add(root_head,mul(line,.30/.61))
        output["spine"]=Pose(spine_head,direction_quaternion(sub(chest_head,spine_head)))
        output["chest"]=Pose(chest_head,direction_quaternion(sub(head.position,chest_head)))
        labels.update(spine="inferred-spine",chest="inferred-spine")
        clamped=[]
        for side in ("left","right"):
            upper=side+"_upper_arm";fore=side+"_forearm";hand=side+"_hand"
            shoulder=transform_point(delta,bones[upper].head)
            # Move shoulder along with the inferred chest, retaining root yaw.
            rest_chest=transform_point(delta,bones["chest"].head)
            shoulder=add(shoulder,sub(chest_head,rest_chest))
            pole=rotate_vector(delta.rotation,(0,-1,-.25))
            elbow,endpoint,limited=two_bone(shoulder,poses[hand].position,
                                           bones[upper].length,bones[fore].length,pole)
            output[upper]=Pose(shoulder,direction_quaternion(sub(elbow,shoulder)))
            output[fore]=Pose(elbow,direction_quaternion(sub(endpoint,elbow)))
            output[hand]=Pose(endpoint,poses[hand].rotation)
            labels[upper]="inferred-IK";labels[fore]="inferred-IK"
            labels[hand]="inferred-reach-clamp" if limited else "measured-target"
            if limited:clamped.append(hand)
            thigh=side+"_thigh";shin=side+"_shin";foot=side+"_foot"
            hip=transform_point(delta,bones[thigh].head)
            target=poses[foot].position
            floored=False
            if self.settings.foot_floor is not None and target[2]<self.settings.foot_floor:
                target=(target[0],target[1],self.settings.foot_floor);floored=True
            knee,ankle,limited=two_bone(hip,target,bones[thigh].length,bones[shin].length,
                                      rotate_vector(delta.rotation,(0,1,0)))
            output[thigh]=Pose(hip,direction_quaternion(sub(knee,hip)))
            output[shin]=Pose(knee,direction_quaternion(sub(ankle,knee)))
            output[foot]=Pose(ankle,poses[foot].rotation)
            labels[thigh]="inferred-IK";labels[shin]="inferred-IK"
            labels[foot]="inferred-floor-or-reach-clamp" if limited or floored else "measured-target"
            if limited or floored:clamped.append(foot)
        armature=tuple((b.name,output[b.name]) for b in self.contract.bones)
        basis=self.contract.basis_poses(armature)
        cost=perf_counter_ns()-started
        if cost>self.settings.max_solve_ns:raise RuntimeError("Solver exceeded admitted elapsed budget; suspend capture")
        frame=SolvedFrame(self.contract.fingerprint,binding_identity,calibration_id,observation_ns,
            armature,basis,tuple((b.name,labels[b.name]) for b in self.contract.bones),
            tuple(clamped),cost)
        self.last_frame=frame
        return frame
