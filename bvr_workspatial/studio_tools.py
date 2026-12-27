"""Private stroke, drawing and BMesh operations for Studio."""
from collections import defaultdict
from math import ceil, isfinite, tau, sin, cos
import bpy
import bmesh
from mathutils import Vector
from mathutils.kdtree import KDTree
from .studio_scene import require, editable

SCULPT = ('Clay','Clay Strips','Smooth','Grab','Crease','Mask')
INK = ('Ink','Erase point','Erase stroke')
MESH = ('Move','Extrude','Inset','Bevel','Loop cut','Subdivide')
COLORS = ((1,.4,.045,1),(.01,.8,.8,1),(.9,.06,.16,1),(.3,.1,1,1),(.98,.98,.98,1),(.02,.02,.02,1))
MASK = ".sculpt_mask"


def revision(obj):
    mesh = editable(obj,'MESH').data
    attr = mesh.attributes.get(MASK)
    if attr:
        require(attr.domain=='POINT' and attr.data_type=='FLOAT',"Invalid mask")
    return (mesh.session_uid,mesh.users,tuple(tuple(v.co) for v in mesh.vertices),
            tuple(tuple(e.vertices) for e in mesh.edges),
            tuple((tuple(p.vertices),p.material_index) for p in mesh.polygons),
            tuple(a.value for a in attr.data) if attr else None,
            tuple((a.name,a.data_type,a.domain) for a in mesh.attributes),
            tuple(m.session_uid if m else 0 for m in mesh.materials))


def ring(center, normal, radius):
    u = normal.orthogonal().normalized()*radius
    v = normal.cross(u)
    points = [center+u*cos(i*tau/24)+v*sin(i*tau/24) for i in range(24)]
    return [p for i in range(24) for p in (points[i-1],points[i])]


class Stroke:
    def __init__(self,obj,kind,radius,strength,mirror,falloff):
        require(kind in SCULPT and .001<=radius<=2 and abs(strength)<=1,"Invalid brush")
        self.kind,self.r,self.strength = kind,radius,strength
        self.mirror,self.falloff = mirror,falloff
        mesh = obj.data
        self.base = [v.co.copy() for v in mesh.vertices]
        self.normals = [v.normal.copy() for v in mesh.vertices]
        self.edges = defaultdict(set)
        self.tree = KDTree(len(self.base))
        for i,p in enumerate(self.base):
            self.tree.insert(p,i)
        self.tree.balance()
        for e in mesh.edges:
            i,j = e.vertices
            self.edges[i].add(j)
            self.edges[j].add(i)
        attr = mesh.attributes.get(MASK)
        self.mask = [v.value for v in attr.data] if attr else [0.]*len(self.base)
        self.changed = {}
        self.last = self.anchor = None
        self.dabs = 0

    def sample(self,loc,n,seed,gain=1):
        require(all(isfinite(x) for x in (*loc,*n,gain)) and 0<=gain<=1,"Invalid brush sample")
        if self.anchor is None:
            self.anchor = loc.copy(),n.copy(),seed
        start = self.last if self.last is not None else loc
        length = (loc-start).length
        if self.last is not None and length < self.r*.08:
            return
        steps = max(1,ceil(length/(self.r*.28)))
        require(steps<=24 and self.dabs+steps<=512,"Brush gap or stroke limit. Start a fresh stroke")
        for i in range(1,steps+1):
            point = start.lerp(loc,i/steps)
            origin,normal,vertex = self.anchor if self.kind=='Grab' else (point,n,seed)
            visited = set()
            for sign in ((1,-1) if self.mirror else (1,)):
                reflect = Vector((sign,1,1))
                c = origin*reflect
                axis = normal*reflect
                hits = {j:d for _,j,d in self.tree.find_range(c,self.r)}
                require(len(hits)<=2048,"Reduce radius below 2048 vertices")
                if not hits:
                    continue
                nearest = vertex if sign==1 else min(hits,key=hits.get)
                if nearest not in hits:
                    continue
                queue = [nearest]
                while queue:
                    j = queue.pop()
                    if j not in hits or j in visited:
                        continue
                    visited.add(j)
                    queue.extend(self.edges[j]-visited)
                    t = hits[j]/self.r
                    w = (1-t*t)**self.falloff * self.strength*gain
                    if self.kind=="Mask":
                        self.mask[j] = max(0,min(1,self.mask[j]+w))
                        self.changed[j] = self.base[j]
                        continue
                    w *= 1-self.mask[j]
                    p = self.changed.get(j,self.base[j])
                    if self.kind=="Grab":
                        dest = self.base[j]+(point-origin)*reflect*w
                    elif self.kind=="Smooth":
                        adj = self.edges[j]
                        mean = sum((self.base[k] for k in adj),Vector())/max(1,len(adj))
                        dest = p.lerp(mean,abs(w))
                    elif self.kind=="Crease":
                        dest = p+((c-p)*.24-axis*self.r*.12)*w
                    elif self.kind=="Clay Strips":
                        dest = p+axis*((c-p).dot(axis)+self.r*.14)*w
                    else:
                        dest = p+axis*(self.r*.09*w)
                    if self.mirror and abs(self.base[j].x)<1e-6:
                        dest.x = 0
                    self.changed[j]=dest
            self.dabs += 1
            require(len(self.changed)<=4096,"Stroke limit reached")
        self.last=loc.copy()

    def apply(self,mesh):
        require(self.changed,"No affected vertices. Try a smaller spacing or larger radius")
        if self.kind=="Mask":
            set_mask(mesh,self.mask)
        else:
            for i,p in self.changed.items():
                mesh.vertices[i].co = p
        mesh.update()


def set_mask(mesh,values):
    attr = mesh.attributes.get(MASK) or mesh.attributes.new(MASK,'FLOAT','POINT')
    attr.data.foreach_set('value',values)
    mesh.update()


def mesh_copy(obj,write):
    old = obj.data
    new = old.copy()
    try:
        write(new)
        require(len(new.vertices)<=10000 and len(new.loops)<=60000 and len(new.edges)<=30000
                and all(isfinite(x) for v in new.vertices for x in v.co)
                and not new.validate(verbose=False,clean_customdata=False),"Mesh invalid or over budget")
        obj.data=new
    except Exception:
        if not new.users:
            bpy.data.meshes.remove(new)
        raise


def loop_edges(edge):
    visited = {edge}
    stack = [edge]
    while stack:
        e = stack.pop()
        require(1<=len(e.link_faces)<=2,"Non-manifold loop")
        for face in e.link_faces:
            require(len(face.edges)==4,"Loop requires an uninterrupted quad strip")
            opposite = face.edges[(list(face.edges).index(e)+2)%4]
            if opposite not in visited:
                visited.add(opposite)
                stack.append(opposite)
    return list(visited)


def topology(mesh,op,mode,indices,delta,amount,segments,slide):
    bm = bmesh.new()
    try:
        bm.from_mesh(mesh)
        items = {'Vertex':bm.verts,'Edge':bm.edges,'Face':bm.faces}[mode]
        items.ensure_lookup_table()
        require(indices and all(0<=i<len(items) for i in indices),"Select elements again")
        chosen = [items[i] for i in sorted(indices)]
        if op=="Move":
            verts = chosen if mode=='Vertex' else list({v for item in chosen for v in item.verts})
            bmesh.ops.translate(bm,verts=verts,vec=delta)
        elif op in ('Inset','Extrude'):
            require(mode=='Face' and len(chosen)==1,"Choose one face")
            if op=='Inset':
                bmesh.ops.inset_individual(bm,faces=chosen,thickness=amount,depth=0)
            else:
                n = chosen[0].normal.copy()
                out=bmesh.ops.extrude_face_region(bm,geom=chosen)
                verts=[v for v in out['geom'] if isinstance(v,bmesh.types.BMVert)]
                bmesh.ops.translate(bm,verts=verts,vec=n*amount)
        elif op=='Bevel':
            require(mode=='Edge' and len(chosen)<=32,"Choose up to 32 edges")
            bmesh.ops.bevel(bm,geom=chosen,offset=amount,segments=segments,
                            affect='EDGES',clamp_overlap=True)
        else:
            if op=='Loop cut':
                require(mode=='Edge' and len(chosen)==1,"Choose one edge")
                edges=loop_edges(chosen[0])
            else:
                require(mode!='Vertex',"Choose edges or faces")
                edges=chosen if mode=='Edge' else list({e for face in chosen for e in face.edges})
            require(len(edges)<=1500 and len(edges)+len(bm.verts)<=10000,"Subdivision over budget")
            # Carry slide orientation between opposite edges in each quad.
            endpoints={}
            if op=='Loop cut':
                stack=[(chosen[0],chosen[0].verts[0])]
                while stack:
                    edge,start=stack.pop()
                    if edge in endpoints:
                        require(endpoints[edge]==start,"Ambiguous slide direction")
                        continue
                    endpoints[edge]=start
                    for f in edge.link_faces:
                        opposite=f.edges[(list(f.edges).index(edge)+2)%4]
                        side=next(e for e in f.edges if e!=edge and start in e.verts)
                        stack.append((opposite,side.other_vert(start)))
            cuts={e:(slide if v==e.verts[0] else 1-slide) for e,v in endpoints.items()}
            bmesh.ops.subdivide_edges(bm,edges=edges,cuts=1,use_grid_fill=True,edge_percents=cuts)
        bm.normal_update()
        require(len(bm.verts)<=10000 and len(bm.edges)<=30000 and
                all(f.calc_area()>1e-12 for f in bm.faces),"Degenerate or oversized result")
        bm.to_mesh(mesh)
        mesh.update()
    finally:
        bm.free()


def drawing_revision(obj):
    if not obj:
        return None
    return (obj.data.session_uid,tuple((l.name,l.lock,l.hide,tuple(
        (f.frame_number,tuple((s.material_index,tuple((tuple(p.position),p.radius,p.opacity)
        for p in s.points)) for s in f.drawing.strokes)) for f in l.frames)) for l in obj.data.layers))


def draw(context,obj,layer_index,op,points,color,radius,opacity):
    old = obj.data if obj else None
    gp = old.copy() if old else bpy.data.grease_pencils.new("Studio Ink")
    material = None
    try:
        if not gp.layers or op=='Add layer':
            gp.layers.new("Ink "+str(len(gp.layers)+1),set_active=True)
            layer_index=len(gp.layers)-1
        layer=gp.layers[layer_index]
        gp.layers.active=layer
        if op=='Lock layer':
            layer.lock=not layer.lock
        elif op=='Hide layer':
            layer.hide=not layer.hide
        elif op!='Add layer':
            require(not layer.lock and not layer.hide,"Unlock and show this layer first")
            require(2<=len(points)<=512,"Draw a longer mark")
            # Studio ink is held from frame one, independent of the animation cursor.
            drawing=(next((f for f in layer.frames if f.frame_number==1),None) or layer.frames.new(1)).drawing
            if op=="Ink":
                require(sum(len(s.points) for s in drawing.strokes)+len(points)<=8192,"Use a new layer")
                idx=next((i for i,m in enumerate(gp.materials) if m and m.get("bvr_color")==color),None)
                if idx is None:
                    material=bpy.data.materials.new("Studio ink")
                    bpy.data.materials.create_gpencil_data(material)
                    material.grease_pencil.color=COLORS[color]
                    material["bvr_color"]=color
                    idx=len(gp.materials)
                    gp.materials.append(material)
                drawing.add_strokes([len(points)])
                stroke=drawing.strokes[-1]
                stroke.material_index=idx
                for p,(co,pressure) in zip(stroke.points,points):
                    p.position=co
                    p.radius=radius*pressure
                    p.opacity=opacity
            else:
                tree=KDTree(len(points))
                for i,(co,_) in enumerate(points):
                    tree.insert(co,i)
                tree.balance()
                kept=[]
                hit=False
                for s in drawing.strokes:
                    parts=[[]]
                    for p in s.points:
                        if tree.find(p.position)[2]<=radius:
                            hit=True
                            parts.append([])
                        else:
                            parts[-1].append((p.position.copy(),p.radius,p.opacity))
                    if len(parts)==1 or op=='Erase point':
                        kept.extend((s.material_index,part) for part in parts if len(part)>=2)
                require(hit,"No ink under the eraser")
                drawing.remove_strokes()
                if kept:
                    drawing.add_strokes([len(part) for _,part in kept])
                    for s,(idx,part) in zip(drawing.strokes,kept):
                        s.material_index=idx
                        for p,(co,r,a) in zip(s.points,part):
                            p.position,p.radius,p.opacity=co,r,a
        if obj:
            obj.data=gp
        else:
            obj=bpy.data.objects.new("Studio Sparks",gp)
            obj["bvr_ink"]=True
            context.scene.collection.objects.link(obj)
        return obj,layer_index
    except Exception:
        if not gp.users:
            bpy.data.grease_pencils.remove(gp)
        if material and not material.users:
            bpy.data.materials.remove(material)
        raise
