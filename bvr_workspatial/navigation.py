"""Bounded viewer navigation through Blender-owned navigation transforms.

Uses Blender XR's navigation pose model; creates no second session and never
writes scene objects. Input paths are adapted from Blender's bundled VR defaults.
"""
from dataclasses import dataclass
from math import cos, sin, pi, hypot, isfinite
from .coordinates import Pose, rotate_vector, quaternion_multiply, finite_vector

@dataclass(frozen=True)
class NavInput:
    left_x: float = 0
    left_y: float = 0
    right_x: float = 0
    right_y: float = 0
    grab_left: bool = False
    grab_right: bool = False
    menu_left: bool = False
    menu_right: bool = False
    cancel: bool = False

    def __post_init__(self):
        for name in ("left_x","left_y","right_x","right_y"):
            if not isfinite(getattr(self,name)) or abs(getattr(self,name)) > 1.01:
                raise ValueError("Finite normalized controller axes required")
        for name in ("grab_left","grab_right","menu_left","menu_right","cancel"):
            if type(getattr(self,name)) is not bool:
                raise ValueError("Boolean controller state required")

    @property
    def neutral(self):
        return (max(abs(self.left_x),abs(self.left_y),abs(self.right_x),abs(self.right_y)) < .25
                and not self.grab_left and not self.grab_right)

@dataclass(frozen=True)
class NavResult:
    pose: Pose
    changed: bool = False
    busy: bool = False
    status: str = "Move: left stick / turn: right stick"
    beam: tuple = ()
    target: tuple | None = None

class Navigation:
    def __init__(self):
        self.last_ns = None
        self.turn_held = False
        self.teleporting = False
        self.destination = None
        self.grab_role = None
        self.grab_anchor = None
        self.require_neutral = False

    def reset(self, *, neutral=True):
        self.last_ns = None
        self.turn_held = False
        self.teleporting = False
        self.destination = None
        self.grab_role = self.grab_anchor = None
        self.require_neutral = neutral

    def step(self, inputs, origin, viewer, hands, *, timestamp_ns, units,
             locked=False, target=None, primary="RIGHT", speed=1.5, turn_degrees=30, aim=None):
        if (not isinstance(inputs,NavInput) or primary not in ("LEFT","RIGHT")
                or type(timestamp_ns) is not int or timestamp_ns < 0
                or not isfinite(units) or units <= 0 or not .1 <= speed <= 5
                or turn_degrees not in (15,30,45,60,90)):
            raise ValueError("Valid bounded navigation configuration required")
        dt = 0 if self.last_ns is None else (timestamp_ns-self.last_ns)/1e9
        self.last_ns = timestamp_ns
        dt = dt if 0 <= dt <= .25 else 0
        idle = NavResult(origin)
        if locked or inputs.cancel:
            self.reset()
            return NavResult(origin,status="Navigation locked: active edit or calibrated capture" if locked else "Navigation cancelled")
        if inputs.menu_left or inputs.menu_right:
            self.reset()
            return NavResult(origin,busy=True,status="MENU: stick left/right / trigger confirm")
        if self.require_neutral:
            if inputs.neutral:
                self.require_neutral = False
            return NavResult(origin,status="Release sticks and grips to enable navigation")
        move_x,move_y,turn_x,teleport_y = ((inputs.left_x,inputs.left_y,inputs.right_x,inputs.right_y)
            if primary == "RIGHT" else (inputs.right_x,inputs.right_y,inputs.left_x,inputs.left_y))
        # One hand owns a grab until release. The anchor stays fixed in world
        # coordinates, so navigation feedback never becomes repeated drift.
        held = {"LEFT":inputs.grab_left,"RIGHT":inputs.grab_right}
        if self.grab_role and not held[self.grab_role]:
            self.grab_role = self.grab_anchor = None
        if self.grab_role is None:
            self.grab_role = next((r for r in ("LEFT","RIGHT") if held[r] and r in hands),None)
            if self.grab_role:
                self.grab_anchor = hands[self.grab_role].position
        if self.grab_role:
            self.teleporting = False
            self.destination = None
            hand = hands.get(self.grab_role)
            if hand is None:
                self.reset()
                return NavResult(origin,status="World grab cancelled: hand unavailable")
            delta = tuple(a-b for a,b in zip(self.grab_anchor,hand.position))
            if hypot(*delta) > units:
                self.reset()
                return NavResult(origin,status="World grab cancelled: tracking jump")
            pose = Pose(tuple(a+b for a,b in zip(origin.position,delta)),origin.rotation)
            return NavResult(pose,pose!=origin,True,"World grab: move hand / release grip to stop")
        if teleport_y > .6 and abs(turn_x) < .5:
            self.teleporting = True
            self.destination = finite_vector(target) if target is not None else None
            hand = aim or hands.get(primary)
            end = self.destination or (tuple(a+b for a,b in zip(hand.position,
                rotate_vector(hand.rotation,(0,0,-10*units)))) if hand else None)
            beam = (hand.position,end) if hand and end else ()
            return NavResult(origin,busy=True,status="Release stick to teleport" if self.destination else "No walkable teleport target",
                             beam=beam,target=self.destination)
        if self.teleporting:
            destination = self.destination
            self.teleporting = False
            self.destination = None
            if abs(teleport_y) < .25 and abs(turn_x) < .25 and destination is not None:
                # Preserve head height, align the viewer's ground projection to destination.
                delta = (destination[0]-viewer.position[0],destination[1]-viewer.position[1],
                         destination[2]-origin.position[2])
                pose = Pose(tuple(a+b for a,b in zip(origin.position,delta)),origin.rotation)
                self.require_neutral = True
                return NavResult(pose,pose!=origin,True,"Teleported")
            return NavResult(origin,busy=True,status="Teleport cancelled")
        if abs(turn_x) < .25:
            self.turn_held = False
        if abs(turn_x) > .65 and not self.turn_held:
            self.turn_held = True
            angle = -turn_degrees*pi/180*(1 if turn_x>0 else -1)
            q=(cos(angle/2),0,0,sin(angle/2))
            pivot=(viewer.position[0],viewer.position[1],origin.position[2])
            offset=rotate_vector(q,tuple(a-b for a,b in zip(origin.position,pivot)))
            pose=Pose(tuple(a+b for a,b in zip(pivot,offset)),quaternion_multiply(q,origin.rotation))
            return NavResult(pose,True,True,"Snap turn")
        if max(abs(move_x),abs(move_y)) <= .2 or not dt:
            return idle
        forward = rotate_vector(viewer.rotation,(0,0,-1))
        length = hypot(forward[0],forward[1])
        if length < .1:
            forward = rotate_vector(origin.rotation,(0,1,0));length=hypot(*forward[:2])
        forward=(forward[0]/length,forward[1]/length,0)
        right=(forward[1],-forward[0],0)
        length=max(1,hypot(move_x,move_y))
        delta=tuple((right[i]*move_x+forward[i]*move_y)/length*speed*units*dt for i in range(3))
        pose=Pose(tuple(a+b for a,b in zip(origin.position,delta)),origin.rotation)
        return NavResult(pose,pose!=origin,True,"Moving / collision avoidance is manual")
