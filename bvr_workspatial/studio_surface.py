"""Material copies and bounded UV painting. No external image writes."""
import bpy
from mathutils import Vector
from mathutils.geometry import barycentric_transform
from .studio_scene import require
from .studio_tools import COLORS, mesh_copy


def uv_at(mesh,index,point):
    require(mesh.uv_layers.active,"Add UVs before painting")
    uvs=mesh.uv_layers.active.data
    for tri in mesh.loop_triangles:
        if tri.polygon_index!=index:
            continue
        a,b,c=(mesh.vertices[i].co for i in tri.vertices)
        p=barycentric_transform(point,a,b,c,Vector((0,0,0)),Vector((1,0,0)),Vector((0,1,0)))
        if min(p.x,p.y,1-p.x-p.y)>=-1e-4:
            x,y,z=(uvs[i].uv for i in tri.loops)
            uv=x+(y-x)*p.x+(z-x)*p.y
            require(abs((y-x).cross(z-x))>1e-9 and all(0<=v<=1 for v in uv),"Use nondegenerate 0 to 1 UVs")
            return tuple(uv)
    raise ValueError("No UV triangle under the brush")


def signature(obj):
    mat=obj.active_material
    tree=mat.node_tree if mat else None
    if not tree:
        return None
    images=[]
    for n in tree.nodes:
        if n.type=="TEX_IMAGE" and n.image:
            im=n.image
            require(tuple(im.size)==(256,256) and im.get("studio_canvas"),"Use a Studio canvas")
            images.append((im.session_uid,hash(im.pixels[:])))
    def value(socket):
        v=getattr(socket,"default_value",None)
        return tuple(v) if hasattr(v,'__len__') and not isinstance(v,str) else str(v)
    return (mat.session_uid,obj.active_material_index,images,
            tuple((n.name,tuple(value(s) for s in n.inputs)) for n in tree.nodes),
            tuple((l.from_node.name,l.from_socket.name,l.to_node.name,l.to_socket.name) for l in tree.links),
            tuple(tuple(d.uv) for d in obj.data.uv_layers.active.data) if obj.data.uv_layers.active else ())


def apply(obj,op,color,amount,faces,points=()):
    source=obj.active_material
    require(op=='Material' or source and source.get("studio_shader"),"Assign a Studio material first")
    mat=bpy.data.materials.new("Studio silk") if op=='Material' else source.copy()
    im=None
    try:
        mat["studio_shader"]=True
        mat.use_nodes=True
        tree=mat.node_tree
        bsdf=next(n for n in tree.nodes if n.type=='BSDF_PRINCIPLED')
        base=bsdf.inputs["Base Color"]
        tex=tree.nodes.get("Studio Image")
        if op in ('Material','Color'):
            mat.diffuse_color=COLORS[color]
            base.default_value=COLORS[color]
        elif op in ('Metallic','Roughness'):
            bsdf.inputs[op].default_value=amount
        elif op=='Disconnect':
            require(base.links,"Base color already free")
            tree.links.remove(base.links[0])
        elif op=='Remove image':
            require(tex,"No image node")
            tree.nodes.remove(tex)
        elif op=='Noise':
            noise=tree.nodes.new("ShaderNodeTexNoise")
            noise.location=(-550,200)
            tree.links.new(noise.outputs["Color"],base)
        elif op=='Vertex color':
            node=tree.nodes.new("ShaderNodeVertexColor")
            node.layer_name="Studio Color"
            node.location=(-550,-300)
            tree.links.new(node.outputs["Color"],base)
        else:
            if not tex:
                tex=tree.nodes.new("ShaderNodeTexImage")
                tex.name="Studio Image"
                tex.location=(-550,0)
            if op=="Paint":
                require(points,"No painted UVs")
                pixels=list(tex.image.pixels[:]) if tex.image else list(base.default_value)*65536
                im=bpy.data.images.new("Studio Paint",width=256,height=256,alpha=True)
                im["studio_canvas"]=True
                r=max(1,int(amount*12))
                for u,v in points:
                    x,y=min(255,int(u*256)),min(255,int(v*256))
                    for j in range(max(0,y-r),min(256,y+r+1)):
                        for i in range(max(0,x-r),min(256,x+r+1)):
                            if (i-x)**2+(j-y)**2<=r*r:
                                k=4*(j*256+i)
                                pixels[k:k+4]=COLORS[color]
                im.pixels.foreach_set(pixels)
                im.update()
                im.pack()
                tex.image=im
            require(tex.image,"Paint a texture first")
            tree.links.new(tex.outputs["Color"],base)
        idx=obj.active_material_index
        def assign(mesh):
            nonlocal idx
            if op=="Material" and faces:
                idx=len(mesh.materials)
                mesh.materials.append(mat)
                for i in faces:
                    mesh.polygons[i].material_index=idx
            elif mesh.materials:
                require(obj.material_slots[idx].link=='DATA',"Choose a mesh material slot")
                mesh.materials[idx]=mat
                if op=='Material':
                    for f in mesh.polygons:
                        f.material_index=idx
            else:
                mesh.materials.append(mat)
            if op=="Vertex color":
                attr=mesh.color_attributes.get("Studio Color") or mesh.color_attributes.new(
                    name="Studio Color",type="FLOAT_COLOR",domain="CORNER")
                for f in mesh.polygons:
                    if not faces or f.index in faces:
                        for i in f.loop_indices:
                            attr.data[i].color=COLORS[color]
        mesh_copy(obj,assign)
        obj.active_material_index=idx
    except Exception:
        if not mat.users:
            bpy.data.materials.remove(mat)
        if im and not im.users:
            bpy.data.images.remove(im)
        raise
