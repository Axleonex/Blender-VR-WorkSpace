"""Prepared owned Blender copies. Call update on the event/main-thread path."""
from time import perf_counter_ns
from uuid import uuid4
from .rig_adapter import admit_rig,pose_matrix
from ..coordinates import Pose


class RigPreview:
    def __init__(self,source,contract,*,max_update_ns=20_000_000):
        import bpy
        if bpy.context.window_manager.xr_session_state and bpy.context.window_manager.xr_session_state.is_running(context):
            raise ValueError("Prepare preview outside XR")
        if admit_rig(source).fingerprint!=contract.fingerprint:
            raise ValueError("Source rig contract changed before preview preparation")
        self.contract=contract;self.max_update_ns=max_update_ns
        self.last_update_ns=0;self.closed=False;self.suspended=False
        self.collection=bpy.data.collections.new("BVR Preview "+str(uuid4()))
        bpy.context.scene.collection.children.link(self.collection)
        self.object=source.copy();self.object.data=source.data.copy()
        self.object.name="BVR Preview "+source.name
        self.object.animation_data_clear();self.object.data.animation_data_clear()
        self.collection.objects.link(self.object)
        self.object.show_in_front=True
        for bone in self.object.pose.bones:
            bone.matrix_basis.identity()
        self._data=self.object.data

    def update(self,frame):
        if self.closed or self.suspended:raise ValueError("Preview is inactive")
        if frame.rig_fingerprint!=self.contract.fingerprint:
            raise ValueError("Solved frame belongs to another rig")
        return self.update_basis(frame.basis_poses)

    def update_basis(self,basis_poses):
        if self.closed or self.suspended:raise ValueError("Preview is inactive")
        values=tuple(basis_poses)
        if len(values)>len(self.contract.bones) or len({name for name,p in values})!=len(values):
            raise ValueError("Duplicate or oversized pose update")
        if any(name not in self.contract.by_name or type(p) is not Pose for name,p in values):
            raise ValueError("Unadmitted pose channel")
        started=perf_counter_ns()
        for name,pose in values:self.object.pose.bones[name].matrix_basis=pose_matrix(pose)
        self.last_update_ns=perf_counter_ns()-started
        if self.last_update_ns>self.max_update_ns:
            self.suspended=True
            raise RuntimeError("Rig preview exceeded admitted elapsed update budget")
        return self.last_update_ns

    def close(self):
        if self.closed:return
        import bpy
        bpy.data.objects.remove(self.object,do_unlink=True)
        if self._data.users==0:bpy.data.armatures.remove(self._data)
        bpy.data.collections.remove(self.collection)
        self.closed=True


class ObjectPreview:
    def __init__(self,source):
        import bpy
        if bpy.context.window_manager.xr_session_state and bpy.context.window_manager.xr_session_state.is_running(context):
            raise ValueError("Prepare preview outside XR")
        if source.type not in ("MESH","EMPTY") or source.library or not source.is_editable or source.parent or source.children or source.constraints:
            raise ValueError("Object puppet requires one editable unparented unconstrained mesh/empty")
        if source.animation_data and source.animation_data.drivers:raise ValueError("Object puppet drivers unsupported")
        self.collection=bpy.data.collections.new("BVR Object Preview "+str(uuid4()))
        bpy.context.scene.collection.children.link(self.collection)
        self.object=source.copy()
        self._data=source.data.copy() if source.data else None
        if self._data:self.object.data=self._data
        self.object.animation_data_clear()
        self.collection.objects.link(self.object);self.closed=False;self._scale=tuple(source.scale)

    def update(self,pose):
        if self.closed or type(pose) is not Pose:raise ValueError("Active preview and typed world pose required")
        from mathutils import Matrix,Vector,Quaternion
        self.object.matrix_world=Matrix.LocRotScale(Vector(pose.position),Quaternion(pose.rotation),Vector(self._scale))

    def close(self):
        if self.closed:return
        import bpy
        bpy.data.objects.remove(self.object,do_unlink=True)
        if self._data and self._data.users==0:bpy.data.meshes.remove(self._data)
        bpy.data.collections.remove(self.collection);self.closed=True


def prepare_rig_preview(source,contract=None,**kwargs):
    return RigPreview(source,contract or admit_rig(source),**kwargs)


def prepare_object_preview(source):
    return ObjectPreview(source)
