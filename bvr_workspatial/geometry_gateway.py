"""One-use, undoable Blender writes for the authoring palette."""
from uuid import uuid4
import bpy
import bmesh
from mathutils import Vector
from .blender_gateway import source_revision
from .tools import key_poses
from .tools.shape import displacement, extrusion_count, MAX_POINTS

_dispatch = {}


def revision(obj):
    if (obj.mode != "OBJECT" or not obj.is_editable or obj.library or obj.override_library
            or obj.parent or obj.constraints or obj.modifiers or obj.type != "MESH"
            or obj.data.library or obj.data.shape_keys or obj.data.is_editmode
            or (obj.animation_data and obj.animation_data.drivers)):
        raise ValueError("Prepare a plain local editable mesh in Object Mode")
    mesh = obj.data
    if len(mesh.loops) > 60000 or len(mesh.edges) > 30000:
        raise ValueError("Topology exceeds budget")
    return (source_revision(obj), mesh.session_uid, mesh.users,
            tuple(tuple(e.vertices) for e in mesh.edges),
            tuple((tuple(f.vertices), f.material_index) for f in mesh.polygons),
            tuple((a.name,a.domain,a.data_type) for a in mesh.attributes))


def hit(obj, hand, face_index):
    mesh = obj.data
    if hand:
        from .coordinates import rotate_vector
        inv = obj.matrix_world.inverted()
        ok, center, normal, face_index = obj.ray_cast(
            inv @ Vector(hand.position),
            inv.to_3x3() @ Vector(rotate_vector(hand.rotation,(0,0,-1))))
        if not ok:
            raise ValueError("Aim at a face on the prepared mesh")
    if not 0 <= face_index < len(mesh.polygons):
        raise ValueError("Face outside the prepared mesh")
    face = mesh.polygons[face_index]
    if face.normal.length < .99:
        raise ValueError("Degenerate face")
    return face, center if hand else face.center


def preview(obj, command, hand, settings):
    face, center = hit(obj, hand, settings.face_index)
    mesh = obj.data
    world = obj.matrix_world
    if command == 'EXTRUDE':
        amount = settings.face_distance
        extrusion_count(len(mesh.vertices),len(face.vertices),amount)
        edges = []
        ring = [mesh.vertices[i].co.copy() for i in face.vertices]
        for a,b in zip(ring,ring[1:]+ring[:1]):
            offset = face.normal * amount
            edges.extend((a,a+offset,a+offset,b+offset))
        return (face.index,amount),tuple(tuple(world @ p) for p in edges)
    changes = displacement([v.co for v in mesh.vertices],center,face.normal,
                           settings.dab_radius,settings.dab_strength)
    return changes,tuple(tuple(world @ Vector(p)) for i,co in changes
                         for p in (mesh.vertices[i].co,co))


def _edit_mesh(obj, job, fail):
    original = obj.data
    copy = original.copy()
    try:
        if job.kind == "EXTRUDE":
            index, amount = job.payload
            bm = bmesh.new()
            try:
                bm.from_mesh(copy)
                bm.faces.ensure_lookup_table()
                face = bm.faces[index]
                offset = face.normal.copy() * amount
                cap = bmesh.ops.extrude_discrete_faces(bm,faces=[face])["faces"][0]
                bmesh.ops.translate(bm,verts=list(cap.verts),vec=offset)
                bm.normal_update()
                bm.to_mesh(copy)
            finally:
                bm.free()
        else:
            for index,co in job.payload:
                copy.vertices[index].co = co
        copy.update()
        if copy.validate(verbose=False):
            raise ValueError("Invalid geometry refused")
        obj.data = copy
        if fail:
            raise RuntimeError("Injected assignment failure")
    except Exception:
        if obj.data == copy:
            obj.data = original
        if copy.users == 0:
            bpy.data.meshes.remove(copy)
        raise


def _cue(context, job, fail):
    if not 2 <= len(job.points) <= MAX_POINTS:
        raise ValueError("Draw at least two distinct points")
    # Each cue owns a fresh layer and frame. Never modify a shared drawing.
    data = bpy.data.grease_pencils.new("BVR Cue")
    obj = material = None
    try:
        obj = bpy.data.objects.new("BVR Cue",data)
        obj.matrix_world = job.target.matrix_world.copy()
        inv = obj.matrix_world.inverted()
        material = bpy.data.materials.new("BVR Ink")
        bpy.data.materials.create_gpencil_data(material)
        material.grease_pencil.color = (.1,.8,1,1)
        data.materials.append(material)
        drawing = data.layers.new("Direction",set_active=True).frames.new(job.frame).drawing
        drawing.add_strokes([len(job.points)])
        for p,co in zip(drawing.strokes[0].points,job.points):
            p.position = inv @ Vector(co)
            p.radius = .008
            p.opacity = 1
        drawing.tag_positions_changed()
        context.scene.collection.objects.link(obj)
        if fail:
            raise RuntimeError("Injected drawing failure")
    except Exception:
        if obj is not None:
            bpy.data.objects.remove(obj,do_unlink=True)
        bpy.data.grease_pencils.remove(data)
        if material is not None and material.users == 0:
            bpy.data.materials.remove(material)
        raise


class BVR_OT_author(bpy.types.Operator):
    bl_idname = "bvr.author"
    bl_label = "Apply Blender VR WorkSpace Edit"
    bl_options = {"UNDO"}
    ticket: bpy.props.StringProperty(options={"HIDDEN","SKIP_SAVE"})

    def execute(self,context):
        packet = _dispatch.pop(self.ticket,None)
        if packet is None:
            return {"CANCELLED"}
        job,fail,errors = packet
        try:
            obj = job.target
            if (context.scene.session_uid != job.scene or context.scene.objects.get(obj.name) != obj
                    or context.scene.frame_current != job.frame or revision(obj) != job.revision):
                raise ValueError("Stale source, frame or topology. Prepare again")
            if job.kind == "CUE":
                _cue(context,job,fail)
            elif job.kind == "POSES":
                key_poses.publish(obj,job.poses,fail)
            elif job.kind in {"EXTRUDE","DAB"}:
                _edit_mesh(obj,job,fail)
            else:
                raise ValueError("Unsupported operation")
        except Exception as exc:
            errors.append(str(exc))
            return {"CANCELLED"}
        return {"FINISHED"}


def commit(job,fail=False):
    if job.consumed:
        raise ValueError("This preview has ended")
    job.consumed = True
    ticket = uuid4().hex
    errors = []
    _dispatch[ticket] = (job,fail,errors)
    try:
        if "FINISHED" not in bpy.ops.bvr.author("EXEC_DEFAULT", True, ticket=ticket):
            raise ValueError(errors[0] if errors else "Apply rejected")
    finally:
        _dispatch.pop(ticket,None)
