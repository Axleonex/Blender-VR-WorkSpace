"""One synchronous, undoable desktop operation. Inputs stay on their original objects."""
import math
from types import SimpleNamespace

import bmesh
import bpy


from ..geometry_gateway import _cue
from ..tools.shape import MAX_POINTS, MAX_VERTS
from .manager import checked_bvh


def mesh_copy(context, source, key, face, radius, strength, owned):
    from . import vendor
    data = source.data
    if face < 0:
        face = max(0,data.polygons.active)
    if (len(data.vertices) > MAX_VERTS or len(data.loops) > 60000 or
            data.shape_keys or source.modifiers or face >= len(data.polygons)):
        raise ValueError("Use a valid face on a plain mesh with at most 10,000 vertices")
    bm = bmesh.new()
    try:
        bm.from_mesh(data)
        bm.verts.ensure_lookup_table()
        bm.faces.ensure_lookup_table()
        target = bm.faces[face]
        normal, center = target.normal.copy(), target.calc_center_median()
        if normal.length < .99 or target.calc_area() < 1e-10:
            raise ValueError("Choose a nondegenerate face")
        if key == "circle":
            ring = ([v.index for v in target.verts], True)
            points, p, q = vendor.circle_3d_to_2d(bm, ring, center, normal)
            x, y, r = vendor.circle_calculate_min_fit(points)
            if r < 1e-6:
                raise ValueError("Face is too narrow to round")
            targets = [(i,center+p*(u+x)+q*(v+y),1.0)
                       for u,v,i in vendor.circle_project_regular(points,x,y,r,0.0)]
        else:
            # Only flood connected vertices inside the local brush sphere.
            seen, pending = set(), list(target.verts)
            while pending:
                v = pending.pop()
                if v.index in seen or (v.co-center).length >= radius:
                    continue
                seen.add(v.index)
                pending.extend(edge.other_vert(v) for edge in v.link_edges)
            projected = vendor.flatten_project(bm, (sorted(seen),False), center,normal)
            targets = [(i,co,1-((bm.verts[i].co-center).length/radius)**2) for i,co in projected]
        moved = False
        for index, point, weight in targets:
            v = bm.verts[index]
            delta = (point-v.co) * strength * weight
            if not all(map(math.isfinite, delta)):
                raise ValueError("Invalid coordinates")
            if delta.length > 1e-7:
                moved = True
                v.co += delta
        if not moved:
            raise ValueError("No change. Choose a different face or increase the patch radius")
        out = data.copy()
        owned.append((bpy.data.meshes, out))
        bm.to_mesh(out)
        out.update()
    finally:
        bm.free()
    obj = bpy.data.objects.new("BVR " + key.title(), out)
    owned.append((bpy.data.objects, obj))
    obj.matrix_world = source.matrix_world
    context.scene.collection.objects.link(obj)
    return obj


def cue_copy(context, source, tolerance):
    from . import vendor
    layer = source.data.layers.active
    frame = layer.current_frame() if layer else None
    if not frame or len(frame.drawing.strokes) != 1:
        raise ValueError("Use a layer with one visible stroke")
    stroke = frame.drawing.strokes[0]
    if stroke.cyclic or not 3 <= len(stroke.points) <= MAX_POINTS:
        raise ValueError("Choose one open cue with 3–512 points")
    if not layer.matrix_local.is_identity or layer.parent:
        raise ValueError("Use an unparented cue layer with identity transform")
    points = [source.matrix_world @ p.position for p in stroke.points]
    keep = vendor.simplify_RDP(points, (None,None,None,None,tolerance))
    if len(keep) == len(points):
        raise ValueError("No redundant points at this tolerance")
    job = SimpleNamespace(target=source, frame=context.scene.frame_current,
                          points=[points[i] for i in keep])
    previous = {o.session_uid for o in bpy.data.objects}
    _cue(context, job, False)
    return next(o for o in bpy.data.objects if o.type=="GREASEPENCIL" and o.session_uid not in previous)


def tracker_camera(context, source, owned):
    anim = source.animation_data
    if (not anim or not anim.action or not anim.action_slot or source.parent or source.constraints
            or source.rotation_mode != "QUATERNION" or anim.drivers or
            any(not track.mute for track in anim.nla_tracks)):
        raise ValueError("Use an unparented quaternion empty with one active action and no live drivers or NLA")
    action = anim.action
    if len(action.layers) != 1 or len(action.layers[0].strips) != 1:
        raise ValueError("Use a single recorded keyframe strip")
    bag = action.layers[0].strips[0].channelbag(anim.action_slot)
    if not bag:
        raise ValueError("Missing recorded action channels")
    channels = []
    for path, size in (("location",3),("rotation_quaternion",4)):
        for i in range(size):
            c = bag.fcurves.find(path,index=i)
            if not c or c.mute or c.modifiers or not 1 <= len(c.keyframe_points) <= 18000:
                raise ValueError("Need seven keyed tracker channels, up to 18,000 keys each")
            if any(not all(map(math.isfinite, k.co)) for k in c.keyframe_points):
                raise ValueError("Non-finite tracker data")
            channels.append(c)
    data = bpy.data.cameras.new("BVR Tracker")
    owned.append((bpy.data.cameras, data))
    obj = bpy.data.objects.new("BVR Tracker",data)
    owned.append((bpy.data.objects, obj))
    obj.rotation_mode = "QUATERNION"
    take = bpy.data.actions.new("BVR Tracker Take")
    owned.append((bpy.data.actions, take))
    slot = take.slots.new("OBJECT",obj.name)
    strip = take.layers.new("Motion").strips.new(type="KEYFRAME")
    output = strip.channelbag(slot,ensure=True)
    for src in channels:
        curve = output.fcurves.new(src.data_path,index=src.array_index)
        curve.keyframe_points.add(len(src.keyframe_points))
        for old, new in zip(src.keyframe_points,curve.keyframe_points):
            new.co = old.co
            new.interpolation = old.interpolation
            new.handle_left_type = old.handle_left_type
            new.handle_right_type = old.handle_right_type
            new.handle_left = old.handle_left
            new.handle_right = old.handle_right
        curve.update()
    dest = obj.animation_data_create()
    dest.action = take
    dest.action_slot = slot
    context.scene.collection.objects.link(obj)
    return obj


def import_bvh(context, filename, scale, owned):
    path = checked_bvh(bpy.path.abspath(filename))
    scene = context.scene
    start, sub = scene.frame_current, scene.frame_subframe
    active = context.view_layer.objects.active
    selected = list(context.selected_objects)
    previous = {o.session_uid for o in bpy.data.objects}
    old_rigs = {d.session_uid for d in bpy.data.armatures}
    old_actions = {a.session_uid for a in bpy.data.actions}
    try:
        result = bpy.ops.import_anim.bvh("EXEC_DEFAULT",False,filepath=path,target="ARMATURE",
            frame_start=max(1,start),global_scale=scale,use_fps_scale=True,
            update_scene_fps=False,update_scene_duration=False,rotate_mode="QUATERNION")
        if result != {"FINISHED"}:
            raise ValueError("Blender declined the motion file")
    finally:
        # The stock importer creates an active armature and keys it before restoring the frame.
        # Other handlers may create unrelated objects. Never sweep all new IDs on failure.
        rig = context.view_layer.objects.active
        if (rig and rig.type == "ARMATURE" and rig.session_uid not in previous
                and rig.data.session_uid not in old_rigs
                and rig.name.startswith(bpy.path.display_name_from_filepath(path)[:12])):
            owned.extend(((bpy.data.armatures,rig.data),(bpy.data.objects,rig)))
            action = rig.animation_data and rig.animation_data.action
            if action and action.session_uid not in old_actions:
                owned.append((bpy.data.actions,action))
        if owned and context.mode != "OBJECT" and bpy.ops.object.mode_set.poll():
            bpy.ops.object.mode_set(mode="OBJECT")
        for obj in context.selected_objects:
            obj.select_set(False)
        for obj in selected:
            obj.select_set(True)
        context.view_layer.objects.active = active
        if (scene.frame_current,scene.frame_subframe) != (start,sub):
            scene.frame_set(start,subframe=sub)
    if not owned or not rig.animation_data or not rig.animation_data.action:
        raise ValueError("Expected a new keyed BVH armature")
    return rig


def execute(context, key, op):
    owned = []
    try:
        source = context.active_object
        if key in {"circle","flatten"}:
            result = mesh_copy(context, source, key, op.face, op.radius, op.strength, owned)
        elif key == "cue":
            # The Core drawing transaction owns its own cleanup.
            return cue_copy(context, source, op.tolerance).name
        elif key == "tracker":
            result = tracker_camera(context, source, owned)
        elif key == "bvh":
            result = import_bvh(context, op.filepath, op.scale, owned)
        else:
            raise ValueError("Unknown integration")
        return result.name
    except Exception:
        objects = [(pool,item) for pool,item in owned if isinstance(item,bpy.types.Object)]
        data = [(pool,item) for pool,item in owned if not isinstance(item,bpy.types.Object)]
        for pool,item in objects:
            pool.remove(item,do_unlink=True)
        for pool,item in data:
            if not item.users:
                pool.remove(item)
        raise
