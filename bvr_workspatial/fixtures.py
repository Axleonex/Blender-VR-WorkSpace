"""Local, editable stage for repeatable handoff trials."""
def make_stage(context):
    import bpy
    import bmesh
    collection = bpy.data.collections.new("BVR Shot")
    context.scene.collection.children.link(collection)
    def create(name, data, xyz):
        obj = bpy.data.objects.new(name, data)
        collection.objects.link(obj)
        obj.location = xyz
        return obj

    def mesh(name, grid=False):
        data = bpy.data.meshes.new(name)
        bm = bmesh.new()
        try:
            if grid:
                bmesh.ops.create_grid(bm, x_segments=24, y_segments=24, size=1)
            else:
                bmesh.ops.create_cube(bm, size=2)
            bm.to_mesh(data)
        finally:
            bm.free()
        return data

    cube = mesh("Shared cube")
    a = create("BVR A", cube, (-2.5,4,1))
    b = create("BVR B", cube, (0,4,1))
    c = create("BVR C", mesh("Brush grid",True), (2.5,4,1))
    create("BVR Floor",mesh("Floor",True),(0,4,-.02)).scale = (6,6,1)
    for x in (-1,1):
        create("BVR Marker",None,(x,2,0)).empty_display_size = .12
    cam = create("BVR Shot Camera",bpy.data.cameras.new("Shot"),(0,-3,2))
    cam.rotation_euler.x = 1.45
    for obj in tuple(context.selected_objects):
        obj.select_set(False)
    for obj in (a,b,c,cam):
        obj.select_set(True)
    context.view_layer.objects.active = a
    context.view_layer.update()
    return a,b,c,cam
