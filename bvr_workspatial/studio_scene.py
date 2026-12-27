"""Local Studio project, fixture and append-only checkpoints."""
from pathlib import Path
import math
import os
import re
import uuid
import bpy
import bmesh
from mathutils import Vector


def require(condition, message):
    if not condition:
        raise ValueError(message)


def editable(obj, kind=None):
    require(obj and obj.mode == 'OBJECT' and obj.is_editable and not obj.library
            and not obj.override_library and not obj.parent and not obj.constraints
            and not obj.modifiers and not (obj.animation_data and obj.animation_data.drivers)
            and not (obj.data and obj.data.library) and (not kind or obj.type == kind),
            "Choose a plain editable local " + (kind or "object"))
    if obj.type == 'MESH':
        mesh = obj.data
        require(not mesh.shape_keys and len(mesh.vertices) <= 10000
                and len(mesh.loops) <= 60000 and len(mesh.edges) <= 30000,
                "Use a base mesh under 10000 vertices without shape keys")
    return obj


def focus(context, obj):
    for other in tuple(context.selected_objects):
        other.select_set(False)
    obj.select_set(True)
    context.view_layer.objects.active = obj


def add_mesh(context, kind, location):
    bm = bmesh.new()
    mesh = bpy.data.meshes.new("Studio " + kind)
    try:
        if kind == "Lantern":
            # Pivot at the top, separated torus handle, contiguous quad shade.
            rows, sides = 28, 48
            rings = []
            for i in range(rows + 1):
                r = .14 + .045 * math.sin(math.pi*i/rows)
                z = -.12 - .38*i/rows
                rings.append([bm.verts.new((r*math.cos(j*math.tau/sides),
                                            r*math.sin(j*math.tau/sides),z)) for j in range(sides)])
            uv = bm.loops.layers.uv.new("UVMap")
            for i in range(rows):
                for j in range(sides):
                    k = (j+1)%sides
                    f = bm.faces.new((rings[i][j],rings[i+1][j],rings[i+1][k],rings[i][k]))
                    f.smooth = True
                    for loop,(x,y) in zip(f.loops, ((0,0),(0,1),(1,1),(1,0))):
                        loop[uv].uv = ((j+x)/sides,1-(i+y)/rows)
            for i in range(32):
                a = i*math.tau/32
                ring = []
                for j in range(8):
                    b = j*math.tau/8
                    r = .078 + .009*math.cos(b)
                    ring.append(bm.verts.new((r*math.cos(a),.009*math.sin(b),r*math.sin(a)-.061)))
                if i == 0:
                    first = ring
                else:
                    for j in range(8):
                        bm.faces.new((prev[j-1],prev[j],ring[j],ring[j-1]))
                prev = ring
            for j in range(8):
                bm.faces.new((prev[j-1],prev[j],first[j],first[j-1]))
        elif kind == "Sphere":
            bmesh.ops.create_uvsphere(bm,u_segments=32,v_segments=20,radius=.2,calc_uvs=True)
        else:
            bmesh.ops.create_cube(bm,size=.35,calc_uvs=True)
        bm.to_mesh(mesh)
    except Exception:
        bpy.data.meshes.remove(mesh)
        raise
    finally:
        bm.free()
    obj = bpy.data.objects.new("Studio " + kind,mesh)
    obj.location = location
    context.scene.collection.objects.link(obj)
    focus(context,obj)
    return obj


def lantern(context):
    obj = add_mesh(context,"Lantern",context.scene.cursor.location + Vector((0,0,1.55)))
    material = bpy.data.materials.new("Amber silk")
    material.diffuse_color = (1,.37,.08,1)
    obj.data.materials.append(material)
    return obj


def project_root(folder):
    path = folder or (bpy.path.abspath("//") if bpy.data.filepath else "")
    require(path and (bpy.data.filepath or not path.startswith("//")),
            "Choose an absolute Studio folder for an untitled project")
    root = Path(bpy.path.abspath(path)).resolve(strict=True)
    require(root.is_dir(), "Studio folder unavailable")
    return root


def save_copy(folder, name, verify, *, activate=False):
    """Write privately then publish atomically without replacing another file."""
    root = project_root(folder)
    require(re.fullmatch(r"[a-zA-Z0-9_-]{1,28}", name), "Invalid project name")
    if activate:
        # Reserve a new directory atomically. Never replace an existing .blend.
        for index in range(1,10000):
            directory=root / f"{name}-{index:04d}"
            try:
                directory.mkdir()
            except FileExistsError:
                continue
            temp=directory/(directory.name+".blend")
            break
        else:
            raise ValueError("Choose another name")
    else:
        temp = root / (".studio-" + uuid.uuid4().hex + ".blend")
    before = bpy.data.filepath
    receipt = []
    def saved(*args):
        receipt.append(True)
    bpy.app.handlers.save_post.append(saved)
    try:
        result = bpy.ops.wm.save_as_mainfile(filepath=str(temp), copy=not activate,
                    relative_remap=True, check_existing=False)
        require('FINISHED' in result and receipt == [True] and (Path(bpy.data.filepath)==temp if activate else bpy.data.filepath==before)
                and temp.is_file() and temp.stat().st_size > 100 and verify(),
                "Copy unconfirmed. Check changes and retry")
        if activate:
            return temp
        for index in range(1,10000):
            path = root / f"{name}-{index:04d}.blend"
            try:
                os.link(temp,path)
            except FileExistsError:
                continue
            return path
        raise ValueError("Use a new project name")
    finally:
        if saved in bpy.app.handlers.save_post:
            bpy.app.handlers.save_post.remove(saved)
        if not activate:
            temp.unlink(missing_ok=True)


def categories(folder):
    root=project_root(folder)
    available=[root]
    for child in root.iterdir():
        if child.is_dir() and not child.is_symlink() and child.resolve().parent==root:
            available.append(child)
        if len(available)>=32:
            break
    return available


def assets(folder):
    """Allow only bounded local OBJ geometry. No external materials, scripts or links."""
    if not folder:
        return []
    root = project_root(folder)
    items = []
    for p in root.iterdir():
        if p.suffix.lower() == ".obj" and p.is_file() and not p.is_symlink():
            items.append(p)
        if len(items) >= 64:
            break
    return sorted(items)


def read_asset(path):
    require(path and path.is_file() and not path.is_symlink(), "Missing local OBJ")
    with path.open('rb') as stream:
        raw = stream.read(1_048_577)
    require(len(raw) <= 1_048_576, "OBJ exceeds 1 MiB")
    vertices,faces = [],[]
    count = 0
    for line in raw.decode("utf8").splitlines():
        parts = line.partition('#')[0].split()
        if not parts:
            continue
        if parts[0] == 'v':
            co = tuple(float(x) for x in parts[1:4])
            require(len(co)==3 and all(abs(x)<10000 for x in co) and len(vertices)<10000,
                    "Invalid or oversized OBJ")
            vertices.append(co)
        elif parts[0] == 'f':
            face = tuple(int(x.split('/')[0])-1 for x in parts[1:])
            count += len(face)
            require(3<=len(face)<=64 and len(set(face))==len(face) and count<=60000
                    and all(0<=i<len(vertices) for i in face), "Invalid OBJ face")
            faces.append(face)
        elif parts[0] not in {'o','g','s','vn','vt'}:
            raise ValueError("Use a geometry-only OBJ without dependencies")
    require(faces, "No mesh faces found")
    return vertices,faces


def place_asset(context, path, source, matrix):
    require(read_asset(path)==source,"Asset changed. Preview again")
    mesh = bpy.data.meshes.new(path.stem)
    try:
        mesh.from_pydata(source[0],[],source[1])
        require(not mesh.validate() and len(mesh.edges)<=30000,"Invalid asset mesh")
        obj = bpy.data.objects.new(path.stem,mesh)
        obj.matrix_world = matrix
        context.scene.collection.objects.link(obj)
        focus(context,obj)
        return obj
    except Exception:
        if not mesh.users:
            bpy.data.meshes.remove(mesh)
        raise
