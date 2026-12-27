"""Studio regression exercises for Blender's real data API with synthetic controller poses."""
from math import pi
import tempfile
from pathlib import Path
import bpy
from mathutils import Vector,Quaternion
from bvr_workspatial import app,studio_tools as t,studio_surface as surf,studio_motion as motion
from bvr_workspatial.studio import Studio,apply_once
from bvr_workspatial.coordinates import Pose
from bvr_workspatial import studio_scene as sc


def aim(x=0,z=1.25):
    return Pose((x,-.8,z),tuple(Quaternion((1,0,0),pi/2)))


def gesture(a,c,op,start=None,end=None):
    c.view_layer.update()
    a.begin(c,start or aim(),1_000_000,op)
    if a.draft["down"]:
        a.sample(c,end or aim(.04),31_000_000,1.)
        a.finish()
    apply_once(a)
    c.view_layer.update()





def run(c):
    # Other suites may follow, so avoid loading files or resetting the add-on.
    app.shutdown()
    c.scene.cursor.location=(0,0,0)
    bpy.ops.bvr.lantern()
    c.view_layer.update()
    a=Studio(c)
    obj=a.object(c)
    saved=[(o,o.hide_viewport) for o in c.scene.objects if o!=obj]
    for o,_ in saved:
        o.hide_viewport=True
    c.view_layer.update()
    # Missing and held inputs must not leak between tools or across role changes.
    def event(v,missing=False):
        a.step_inputs(c,Pose(),{} if missing else {"LEFT":aim()},
                      {"LEFT":v,"RIGHT":0.},False,False,a.last_ns+20_000_000,1)
    event(1)
    assert not a.role
    event(0)
    event(1)
    event(0)
    assert a.role=="LEFT"
    a.panel.hide()
    event(1)
    assert a.draft
    event(1,True)
    assert not a.draft and not a.role and not a.ink
    event(1)
    assert not a.role
    before=t.revision(obj)
    for op in t.SCULPT:
        gesture(a,c,op,aim(-.03),aim(.03))
    assert t.revision(obj)!=before
    gesture(a,c,"Clear mask")
    a.begin(c,aim(),1000,"Clay")
    a.finish()
    obj.data.attributes[t.MASK].data[0].value=.4
    try:
        a.commit(c)
        raise AssertionError("Stale mask allowed")
    except ValueError as exc:
        assert "Changed" in str(exc)
    a.reset("stale")
    for op in ('Ink','Ink','Add layer','Ink','Hide layer','Hide layer','Lock layer','Lock layer'):
        gesture(a,c,op)
    gp=c.scene.objects[a.ink].data
    assert len(gp.layers)==2 and len(gp.layers[0].frames[0].drawing.strokes)==2
    gesture(a,c,"Erase stroke")
    assert len(c.scene.objects[a.ink].data.layers[1].frames[0].drawing.strokes)==0
    for op in ('Material','Noise','Disconnect','Paint','Paint','Connect','Vertex color'):
        gesture(a,c,op)
    tex=obj.active_material.node_tree.nodes['Studio Image']
    assert tex.image.packed_file
    a.begin(c,aim(),1000,"Paint")
    a.finish()
    tex.image.pixels[1]=.45
    try:
        a.commit(c)
        raise AssertionError("Stale pixels allowed")
    except ValueError as exc:
        assert "Changed" in str(exc)
    a.reset("pixel test")
    obj.hide_viewport=True
    for op in t.MESH:
        cube=sc.add_mesh(c,'Cube',(0,0,1.25))
        c.view_layer.update()
        a.select(c,cube)
        a.mode="Face" if op in ("Inset","Extrude") else "Edge"
        sibling=cube.copy()
        sibling.location.x+=1
        c.scene.collection.objects.link(sibling)
        c.view_layer.update()
        a.pick(c,aim(.02))
        gesture(a,c,op)
        assert cube.data!=sibling.data and len(sibling.data.vertices)==8
        bpy.data.objects.remove(cube,do_unlink=True)
        bpy.data.objects.remove(sibling,do_unlink=True)
    obj.hide_viewport=False
    c.view_layer.update()
    a.select(c,obj)
    a.change_frame(c,3)
    gesture(a,c,"Key pose")
    a.change_frame(c,9)
    gesture(a,c,"Key pose")
    a.change_frame(c,31)
    gesture(a,c,"Key pose")
    a.interpolation="CONSTANT"
    gesture(a,c,"Set curve")
    gesture(a,c,"Move key")
    a.change_frame(c,32)
    gesture(a,c,"Delete key")
    previous=obj.animation_data.action
    gesture(a,c,"Record")
    assert obj.animation_data.nla_tracks[-1].mute
    assert obj.animation_data.nla_tracks[-1].strips[0].action==previous
    assert obj.animation_data.action["studio_samples"]
    gesture(a,c,"Add camera")
    camera=a.object(c)
    a.begin(c,aim(),1,"Record")
    for i in range(1,126):
        a.sample(c,aim(.005*i),1+i*40_000_000,1.)
    a.finish()
    try:
        a.action(c,"Ink",aim(),0)
        raise AssertionError("Unreviewed take lost during switch")
    except ValueError:
        assert a.draft
    apply_once(a)
    assert len(motion.curves(camera.animation_data.action)[0].keyframe_points)==121
    assert len(motion.ghost_lines(camera,c.scene.frame_current))>0
    a.begin(c,aim(),1,"Record")
    a.sample(c,aim(.02),40_000_001,1.)
    a.interrupt("test loss")
    assert not a.ready and a.role is None and not a.draft["down"]
    assert len(a.draft["samples"])==2
    event(0)
    event(1)
    event(0)
    assert a.panel.page=="Review"
    a.action(c,"Apply",aim(),a.last_ns)
    assert camera.animation_data.action["studio_gap"]=="test loss"
    assert camera.animation_data.nla_tracks[-1].mute
    bpy.ops.object.armature_add(enter_editmode=False)
    c.view_layer.update()
    rig=c.active_object
    a.select(c,rig)
    a.action(c,"Next bone",aim(),0)
    gesture(a,c,"Key pose")
    assert all(f.data_path.startswith("pose.bones") for f in motion.curves(rig.animation_data.action))
    gesture(a,c,"Record")
    assert rig.animation_data.nla_tracks[-1].mute
    a.bone=""
    with tempfile.TemporaryDirectory() as folder:
        path=Path(folder)/'Triangle.obj'
        path.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
        c.scene.bvr_workspatial.studio_assets=folder
        a.action(c,"Next asset",aim(),0)
        assert a.asset.samefile(path)
        a.begin(c,aim(),1,"Place asset")
        a.finish()
        path.write_text("mtllib other.mtl")
        try:
            a.commit(c)
            raise AssertionError("Replaced asset accepted")
        except ValueError:
            a.reset("Changed asset")
        path.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
        gesture(a,c,"Place asset")
        assert len(a.object(c).data.vertices)==3
        gesture(a,c,"Duplicate")
        gesture(a,c,"Rename")
        gesture(a,c,"Delete")
        c.scene.bvr_workspatial.studio_folder=folder
        a.name="Scene"
        p=a.checkpoint(c)
        q=a.checkpoint(c)
        assert p!=q and p.is_file() and q.is_file()
        a.action(c,"Versions",aim(),0)
        assert Path(c.window_manager.bvr_studio_recovery)==q
        a.action(c,"Folder",aim(),0)
        a.action(c,"Save as",aim(),0)
        first=Path(bpy.data.filepath)
        assert first.parent.parent.samefile(Path(folder)/"Copies") and first.is_file(),(first,folder)
        a.action(c,"Save",aim(),0)
        assert Path(bpy.data.filepath)!=first and first.is_file()
        a.action(c,"Save copy",aim(),0)
        assert Path(a.saved)!=Path(bpy.data.filepath)
        try:
            sc.save_copy(folder,"Fail",lambda:False)
            raise AssertionError("Missing confirmation accepted")
        except ValueError:
            assert not list(Path(folder).glob('Fail*'))
    for o,v in saved:
        o.hide_viewport=v
    return dict(brushes=6,mesh_operations=6,stale_mask=True,stale_pixels=True,
                camera_seconds=5,bone_passes=True,catalog_replacement_rejected=True,
                held_ink=True,asset=True,previous_action=True,versioned_copy=True,hardware_tested=False)
