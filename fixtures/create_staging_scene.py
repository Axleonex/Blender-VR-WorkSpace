"""Explicit scratch fixture; never clears existing scenes or runs on import."""
from uuid import uuid4
import bpy


def create(context):
    suffix = uuid4().hex[:8]
    props = []
    corners = [(-.25,-.25,-.25),(.25,-.25,-.25),(.25,.25,-.25),(-.25,.25,-.25),
               (-.25,-.25,.25),(.25,-.25,.25),(.25,.25,.25),(-.25,.25,.25)]
    faces = [(0,1,2,3),(4,7,6,5),(0,4,5,1),(1,5,6,2),(2,6,7,3),(4,0,3,7)]
    for index in range(3):
        mesh=bpy.data.meshes.new("BVR Fixture Mesh "+suffix+" "+str(index))
        mesh.from_pydata(corners,[],faces)
        mesh.update()
        obj=bpy.data.objects.new("BVR Fixture Prop "+suffix+" "+str(index),mesh)
        context.scene.collection.objects.link(obj)
        obj.location=(index*1.0,0,0)
        props.append(obj)
    data=bpy.data.cameras.new("BVR Fixture Camera "+suffix)
    camera=bpy.data.objects.new("BVR Fixture Camera "+suffix,data)
    context.scene.collection.objects.link(camera)
    camera.location=(0,-3,1)
    camera.rotation_mode="QUATERNION"
    context.view_layer.update()
    return {"props":tuple(props),"camera":camera}
