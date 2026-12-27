"""Explicit reference rig admission, immutable rest topology and pose conversion."""
from dataclasses import dataclass
import hashlib
import json
import math
from itertools import islice
from uuid import uuid4
from ..coordinates import Pose, compose, inverse, normalize_quaternion
from ..mocap.calibration import assert_uniform_positive_scale

REFERENCE_TAG = "bvr-workspatial-six-point-v1"


def direction_quaternion(direction):
    values = tuple(float(v) for v in direction)
    n = math.sqrt(sum(v*v for v in values))
    if len(values) != 3 or not math.isfinite(n) or n < 1e-10:
        raise ValueError("Finite nonzero bone direction required")
    x,y,z = (v/n for v in values)
    return (0.0,0.0,0.0,1.0) if y < -1+1e-10 else normalize_quaternion((1+y,z,0,-x))


@dataclass(frozen=True)
class BoneSpec:
    name: str
    parent: str | None
    head: tuple
    tail: tuple

    def __post_init__(self):
        if type(self.name) is not str or not self.name or (self.parent is not None and type(self.parent) is not str):
            raise ValueError("Immutable bone identities required")
        object.__setattr__(self,"head",Pose(self.head).position)
        object.__setattr__(self,"tail",Pose(self.tail).position)
        if self.length <= 1e-6:
            raise ValueError("Positive bone length required")

    @property
    def length(self):
        return math.dist(self.head,self.tail)

    @property
    def rest_pose(self):
        return Pose(self.head,direction_quaternion(tuple(b-a for a,b in zip(self.head,self.tail))))


@dataclass(frozen=True)
class RigContract:
    rig_id: str
    bones: tuple
    role_bones: tuple
    profile: str = REFERENCE_TAG
    max_bones: int = 32

    def __post_init__(self):
        if type(self.rig_id) is not str or not self.rig_id or self.profile != REFERENCE_TAG:
            raise ValueError("Explicit supported reference rig identity required")
        if type(self.max_bones) is not int or not 0<self.max_bones<=32:
            raise ValueError("Explicit reference topology cap must be within 32 bones")
        bones=tuple(islice(iter(self.bones),self.max_bones+1))
        if not 0 < len(bones) <= self.max_bones or any(type(b) is not BoneSpec for b in bones):
            raise ValueError("Bounded immutable BoneSpec topology required")
        names=set()
        for b in bones:
            if b.name in names or (b.parent is not None and b.parent not in names):
                raise ValueError("Unique topologically ordered acyclic bones required")
            names.add(b.name)
        roles=tuple(tuple(row) for row in islice(iter(self.role_bones),7))
        if len(roles)>6:raise ValueError("At most six declared rig role controls allowed")
        if any(len(row)!=2 or any(type(v) is not str for v in row) or row[1] not in names for row in roles):
            raise ValueError("Explicit role-to-bone mapping required")
        if len({r for r,b in roles}) != len(roles):
            raise ValueError("Duplicate rig role")
        object.__setattr__(self,"bones",bones)
        object.__setattr__(self,"role_bones",roles)

    @property
    def by_name(self):
        return {b.name:b for b in self.bones}

    @property
    def fingerprint(self):
        data=(self.rig_id,self.profile,tuple((b.name,b.parent,b.head,b.tail) for b in self.bones),self.role_bones)
        return hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()

    def armature_from_basis(self, basis_poses):
        rows=tuple(islice(iter(basis_poses),len(self.bones)+1))
        if len(rows)>len(self.bones) or len({name for name,p in rows})!=len(rows):
            raise ValueError("Duplicate or oversized basis pose update")
        values=dict(rows)
        if not set(values)<=set(self.by_name) or any(type(p) is not Pose for p in values.values()):
            raise ValueError("Only admitted typed basis channels are supported")
        output={}
        for bone in self.bones:
            parent_rest=self.by_name[bone.parent].rest_pose if bone.parent else Pose()
            parent_current=output[bone.parent] if bone.parent else Pose()
            relative=compose(inverse(parent_rest),bone.rest_pose)
            output[bone.name]=compose(parent_current,compose(relative,values.get(bone.name,Pose())))
        return tuple((b.name,output[b.name]) for b in self.bones)

    def basis_poses(self, armature_poses):
        """Convert complete armature-space poses into Blender matrix_basis."""
        rows=tuple(islice(iter(armature_poses),len(self.bones)+1))
        if len(rows)!=len(self.bones) or len({name for name,p in rows})!=len(rows):
            raise ValueError("Complete bounded unique armature pose update required")
        poses=dict(rows)
        if set(poses) != set(self.by_name) or any(type(p) is not Pose for p in poses.values()):
            raise ValueError("Exactly one typed armature-space pose per admitted bone required")
        output=[]
        for bone in self.bones:
            parent_rest=self.by_name[bone.parent].rest_pose if bone.parent else Pose()
            parent_current=poses[bone.parent] if bone.parent else Pose()
            rest_relative=compose(inverse(parent_rest),bone.rest_pose)
            current_relative=compose(inverse(parent_current),poses[bone.name])
            output.append((bone.name,compose(inverse(rest_relative),current_relative)))
        return tuple(output)


def reference_contract(rig_id="reference-fixture"):
    specs=(
        ("root",None,(0,0,.94),(0,0,1.04)),
        ("spine","root",(0,0,1.04),(0,0,1.24)),
        ("chest","spine",(0,0,1.24),(0,0,1.48)),
        ("head","chest",(0,0,1.55),(0,0,1.8)),
        ("left_upper_arm","chest",(-.22,0,1.4),(-.52,0,1.4)),
        ("left_forearm","left_upper_arm",(-.52,0,1.4),(-.79,0,1.4)),
        ("left_hand","left_forearm",(-.79,0,1.4),(-.89,0,1.4)),
        ("right_upper_arm","chest",(.22,0,1.4),(.52,0,1.4)),
        ("right_forearm","right_upper_arm",(.52,0,1.4),(.79,0,1.4)),
        ("right_hand","right_forearm",(.79,0,1.4),(.89,0,1.4)),
        ("left_thigh","root",(-.1,0,.94),(-.1,0,.51)),
        ("left_shin","left_thigh",(-.1,0,.51),(-.1,0,.08)),
        ("left_foot","left_shin",(-.1,0,.08),(-.1,.18,.08)),
        ("right_thigh","root",(.1,0,.94),(.1,0,.51)),
        ("right_shin","right_thigh",(.1,0,.51),(.1,0,.08)),
        ("right_foot","right_shin",(.1,0,.08),(.1,.18,.08)),
    )
    return RigContract(rig_id,tuple(BoneSpec(*row) for row in specs),
        (("head","head"),("left_hand","left_hand"),("right_hand","right_hand"),
         ("waist","root"),("left_foot","left_foot"),("right_foot","right_foot")))


def admit_rig(obj, *, tolerance=1e-5):
    """Admit only the documented editable fixture; arbitrary user rigs are rejected."""
    if obj is None or obj.type!="ARMATURE" or obj.library or obj.data.library or not obj.is_editable:
        raise ValueError("An editable local armature is required")
    if obj.get("bvr_reference_rig") != REFERENCE_TAG or not obj.get("bvr_rig_id"):
        raise ValueError("Rig requires the documented BVR reference fixture profile")
    if obj.parent is not None or obj.constraints:
        raise ValueError("Parented/constrained armature objects are unsupported")
    assert_uniform_positive_scale(obj.scale)
    for data in (obj,obj.data):
        animation=getattr(data,"animation_data",None)
        if animation is not None and animation.drivers:
            raise ValueError("Driver graphs are unsupported")
    expected=reference_contract(obj["bvr_rig_id"])
    if set(obj.data.bones.keys()) != set(expected.by_name):
        raise ValueError("Rig topology differs from the supported fixture")
    for spec in expected.bones:
        bone=obj.data.bones[spec.name]
        if (bone.parent.name if bone.parent else None)!=spec.parent:
            raise ValueError("Unsupported bone parent graph")
        if math.dist(tuple(bone.head_local),spec.head)>tolerance or math.dist(tuple(bone.tail_local),spec.tail)>tolerance:
            raise ValueError("Changed rig proportions require an explicitly supported profile")
        if bone.inherit_scale != "FULL" or not bone.use_inherit_rotation or not bone.use_local_location:
            raise ValueError("Unsupported bone inheritance mode")
        if obj.pose.bones[spec.name].constraints:
            raise ValueError("Constraints on source rig controls are unsupported")
        # Bone roll must match the documented zero-roll rest orientation.
        q=tuple(bone.matrix_local.to_quaternion())
        if abs(sum(a*b for a,b in zip(q,spec.rest_pose.rotation))) < 1-1e-5:
            raise ValueError("Unsupported bone roll/rest orientation")
    return expected


def native_pose(matrix):
    return Pose(tuple(matrix.to_translation()),tuple(matrix.to_quaternion()))


def pose_matrix(pose):
    from mathutils import Matrix,Vector,Quaternion
    return Matrix.LocRotScale(Vector(pose.position),Quaternion(pose.rotation),Vector((1,1,1)))


def create_reference_rig(context=None, *, name="BVR Reference Puppet"):
    """Explicit desktop preparation; creates a new fixture without clearing a scene."""
    import bpy
    context=context or bpy.context
    if context.window_manager.xr_session_state and context.window_manager.xr_session_state.is_running(context):
        raise ValueError("Prepare rig outside an active XR session")
    if context.mode!="OBJECT":
        raise ValueError("Fixture creation requires Object Mode")
    contract=reference_contract(str(uuid4()))
    data=bpy.data.armatures.new(name+" Data")
    obj=bpy.data.objects.new(name,data)
    collection=context.collection or context.scene.collection
    collection.objects.link(obj)
    old_active=context.view_layer.objects.active
    old_selected=tuple(context.selected_objects)
    try:
        for selected in old_selected:selected.select_set(False)
        obj.select_set(True);context.view_layer.objects.active=obj
        bpy.ops.object.mode_set(mode="EDIT")
        for spec in contract.bones:
            bone=data.edit_bones.new(spec.name)
            bone.head=spec.head;bone.tail=spec.tail
            bone.roll=0
            if spec.parent:bone.parent=data.edit_bones[spec.parent]
        bpy.ops.object.mode_set(mode="OBJECT")
        units=1.0/context.scene.unit_settings.scale_length
        obj.scale=(units,units,units)
        obj["bvr_reference_rig"]=REFERENCE_TAG
        obj["bvr_rig_id"]=contract.rig_id
        obj.show_in_front=True
        data.display_type="STICK"
        admit_rig(obj)
    except Exception:
        if obj.mode!="OBJECT":bpy.ops.object.mode_set(mode="OBJECT")
        bpy.data.objects.remove(obj,do_unlink=True)
        if data.users==0:bpy.data.armatures.remove(data)
        raise
    finally:
        for selected in context.selected_objects:selected.select_set(False)
        for selected in old_selected:
            if selected.name in context.view_layer.objects:selected.select_set(True)
        context.view_layer.objects.active=old_active
    return obj

def rig_source_revision(source,contract):
    """Canonical native signature including bounded current Action key content.

    Blender stays a lazy dependency so pure registry/solver suites do not import
    bpy. Empty slots/layers are included because allocation changes authority
    even before a curve has a key.
    """
    from ..blender_gateway import source_revision
    animation=source.animation_data
    actions={}
    if animation:
        if len(animation.nla_tracks)>64:
            raise ValueError("Source NLA track capacity exceeded")
        def structure(action):
            if action is None:return
            key=int(action.session_uid)
            if key in actions:return
            if len(action.slots)>64 or len(action.layers)>64:
                raise ValueError("Source Action structure capacity exceeded")
            layers=[]
            for layer in action.layers:
                if len(layer.strips)>64:
                    raise ValueError("Source Action strip capacity exceeded")
                layers.append((layer.name,tuple((strip.type,tuple(bag.slot_handle for bag in strip.channelbags)
                    if strip.type=="KEYFRAME" else ()) for strip in layer.strips)))
            actions[key]=(tuple((slot.identifier,slot.target_id_type) for slot in action.slots),tuple(layers))
        structure(animation.action)
        for track in animation.nla_tracks:
            if len(track.strips)>64:raise ValueError("Source NLA strip capacity exceeded")
            for strip in track.strips:structure(strip.action)
    data=(contract.fingerprint,source_revision(source),actions,
          animation.action_extrapolation if animation else None)
    return hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()
