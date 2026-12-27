"""Actual foreground one-operation transform undo, without XR."""
import importlib.util
from pathlib import Path
import bpy
from bvr_workspatial import blender_gateway as gateway


def run(context):
    if bpy.app.background:
        raise RuntimeError("Foreground Blender required for actual Undo")
    path=Path(__file__).with_name("test_native_gateway.py")
    spec=importlib.util.spec_from_file_location("bvr_native_undo_helpers",path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    obj=module.fixture(context)["props"][0]
    name,uid=obj.name,gateway.source_id(obj)
    initial=gateway.object_pose(obj)
    bpy.ops.ed.undo_push(message="BVR transform baseline")
    native,request=module.ready(context,obj)
    result=native.commit(request)
    assert result.applied,result.reason
    assert bpy.ops.ed.undo()=={"FINISHED"}
    restored=gateway.resolve(uid,context)
    assert restored is not None,"Stable ID missing after Undo"
    assert gateway._close_pose(gateway.object_pose(restored),initial)
    assert context.scene.objects[name]==restored
    assert not native.commit(request).applied
    return {"one_operation_undo":True,"stable_identity_rebound":True,"hardware_tested":False}
