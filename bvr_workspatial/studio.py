"""Controller-driven Studio. Preview state owns no linked scene edits."""
import json
from math import ceil
from time import monotonic_ns
from pathlib import Path
import bpy
from mathutils import Matrix, Quaternion, Vector
from . import studio_motion as motion, studio_surface as surface, studio_tools as tools
from .studio_scene import (add_mesh, editable, focus, read_asset, place_asset, require,
                           project_root, save_copy, assets, categories)
from .coordinates import Pose, transform_point
from .studio_ui import Panel

ACTIONS=('Key pose','Record','Move object','Place asset','Paint')+tools.SCULPT+tools.INK+tools.MESH
LOOK=('Material','Color','Metallic','Roughness','Noise','Disconnect','Connect','Remove image','Vertex color','Paint')
LAYER=('Add layer','Lock layer','Hide layer')
KEYS=('Key pose','Record','Move key','Delete key','Set curve')
SINGLE=('Cube','Sphere','Duplicate','Delete','Rename','Add camera','Invert mask','Clear mask')+LAYER+LOOK[:-1]+KEYS[2:]


def transform(p):
    return Matrix.LocRotScale(Vector(p.position),Quaternion(p.rotation),Vector((1,1,1)))


def matrix_values(matrix):
    return tuple(tuple(r) for r in matrix)


def wire(obj,matrix):
    corners=[matrix@Vector(p) for p in obj.bound_box]
    return [corners[k] for i,j in ((0,1),(1,2),(2,3),(3,0),(4,5),(5,6),(6,7),(7,4),(0,4),(1,5),(2,6),(3,7)) for k in (i,j)]


class Studio:
    def __init__(self,c):
        require(c.mode=='OBJECT',"Enter Studio in Object Mode")
        self.scene=c.scene.session_uid
        self.target=c.active_object.name if c.active_object and c.active_object.name in c.scene.objects else ""
        self.ink=next((o.name for o in c.scene.objects if o.type=='GREASEPENCIL' and o.get("bvr_ink")),"")
        self.layer=self.color=0
        self.radius,self.strength,self.opacity,self.falloff=.045,.45,1.,2
        self.mirror=False
        self.width=.006
        self.preset=0
        self.mask_lines=[]
        self.interpolation="LINEAR"
        self.bone=""
        self.ghosts=False
        self.step=1
        self.mode="Face"
        self.additive=False
        self.indices=set()
        self.selection_revision=None
        self.axis="Free"
        self.snap="Off"
        self.amount=.02
        self.segments=2
        self.slide=.5
        self.status="Release controls then pull drawing trigger"
        self.tool="Ink"
        self.samples_ns=[]
        self.last_save_ns=0
        self.panel=Panel()
        self.role=None
        self.ready=False
        self.buttons={}
        self.last_ns=0
        self.draft=None
        self.lines=[]
        self.generation=0
        self.serial=0
        self.saved=""
        self.playing=None
        self.audition=None
        self.exit=False
        self.name="Studio"
        self.folder=0
        self.asset=None
        self.category=None
        self.asset_scale=1.
        self.nav_lines=[]
        self.project_root=None
        self.pressure=False
        self.limits=[1.,0.]
        self.analog=set()
        self.scrub=None
        self.ghost_lines=[]
        self.selected_path=""
        self.selection_lines=[]


    def object(self,c):
        return c.scene.objects.get(self.target)

    def select(self,c,obj):
        editable(obj)
        require(obj.visible_get(),"Choose a visible object")
        self.target=obj.name
        self.mask_lines=[]
        self.bone=""
        self.indices.clear()
        self.selection_lines=[]
        self.selection_revision=None
        self.status="Target "+obj.name

    def reset(self,message,reauth=False):
        self.generation+=1
        self.draft=None
        self.lines=[]
        self.playing=self.audition=None
        self.ready=False
        self.status=message
        if reauth:
            self.role=None
            self.panel.anchor=None
            self.indices.clear()
            self.selection_lines=[]
            self.selection_revision=None
            self.bone=""
            self.mask_lines=[]
            self.pressure=False
            self.limits=[1.,0.]
            self.analog.clear()
            self.scrub=None

    def interrupt(self,reason):
        # Preserve only a stopped take from a still-valid session. Never bridge a gap.
        d=self.draft
        if d and d['op']=='Record' and d['down'] and len(d["samples"])>1:
            d["gap"]=str(reason)
            self.finish()
            self.status="Stopped at tracking gap. Review partial take"
            self.role=None
            self.ready=False
            self.pressure=False
            self.analog.clear()
        else:
            self.reset(str(reason),True)

    def signature(self,c,op):
        require(c.scene.session_uid==self.scene and c.mode=='OBJECT',"Scene changed")
        marker=(self.generation,self.scene,c.scene.frame_current)
        if op in tools.INK+LAYER:
            ink=c.scene.objects.get(self.ink)
            if self.ink:
                require(ink and ink.get("bvr_ink") and ink.matrix_world==Matrix.Identity(4),
                        "Use untransformed Studio ink")
            return marker,self.ink,tools.drawing_revision(ink)
        if op in ('Sphere','Cube','Place asset','Add camera'):
            return marker,len(c.scene.objects)
        o=editable(self.object(c))
        marker+=(o.session_uid,matrix_values(o.matrix_world),o.name)
        if op in tools.MESH+tools.SCULPT+LOOK+('Clear mask','Invert mask'):
            return marker,tools.revision(o),surface.signature(o) if op in LOOK else None
        if op in KEYS:
            owner,_=motion.channels(o,self.bone)
            return marker,motion.motion_revision(o),matrix_values(owner.matrix_basis)
        return marker

    def ray(self,c,pose):
        m=transform(pose)
        ok,p,n,i,obj,_=c.scene.ray_cast(c.evaluated_depsgraph_get(),m.translation,
                                      -m.col[2].xyz,distance=20)
        require(ok and obj,"Aim at a visible surface")
        return obj.original,p,n,i

    def hit(self,c,pose):
        obj,p,n,i=self.ray(c,pose)
        require(obj==self.object(c) and obj.type=='MESH' and 0<=i<len(obj.data.polygons),
                "Point at the selected mesh")
        inv=obj.matrix_world.inverted()
        return inv@p,(obj.matrix_world.to_3x3().transposed()@n).normalized(),i

    def pick(self,c,pose):
        obj=self.object(c)
        p,n,f=self.hit(c,pose)
        rev=tools.revision(obj)
        if not self.additive or rev!=self.selection_revision:
            self.indices.clear()
        self.selection_revision=rev
        mesh=obj.data
        poly=mesh.polygons[f]
        if self.mode=='Vertex':
            idx=min(poly.vertices,key=lambda j:(mesh.vertices[j].co-p).length)
        elif self.mode=='Edge':
            from mathutils.geometry import intersect_point_line
            def distance(j):
                a,b=[mesh.vertices[k].co for k in mesh.edges[j].vertices]
                _,t=intersect_point_line(p,a,b)
                return (a.lerp(b,max(0,min(1,t)))-p).length
            idx=min((mesh.loops[j].edge_index for j in poly.loop_indices),key=distance)
        else:
            idx=f
        self.indices.symmetric_difference_update({idx})
        self.selection_lines=[]
        for j in sorted(self.indices):
            if self.mode=='Vertex':
                self.selection_lines.extend(tools.ring(mesh.vertices[j].co,n,.008))
            else:
                ids=mesh.edges[j].vertices if self.mode=='Edge' else mesh.polygons[j].vertices
                self.selection_lines.extend(mesh.vertices[k].co.copy() for h in range(len(ids))
                                            for k in (ids[h-1],ids[h]))
        self.selection_lines=[obj.matrix_world@q for q in self.selection_lines]
        self.status=f"{len(self.indices)} selected"

    def mesh_edit(self,mesh,d):
        tools.topology(mesh,d['op'],self.mode,self.indices,d['delta'],self.amount,self.segments,self.slide)

    def begin(self,c,pose,now,op=None):
        require(not self.draft and not self.playing,"Finish the current action")
        op=op or self.tool
        if op=="Select":
            self.select(c,self.ray(c,pose)[0])
            return
        if op=="Pick":
            self.pick(c,pose)
            return
        obj=self.object(c)
        stamp=self.signature(c,op)
        d=dict(op=op,start=transform(pose),stamp=stamp,points=[],times=[],down=True,
               start_ns=now,delta=Vector(),world=transform(pose),samples=[])
        if op in tools.MESH or op in LOOK and self.indices:
            require(self.indices and stamp[1]==self.selection_revision,"Pick elements again")
        if op in tools.SCULPT:
            d["brush"]=tools.Stroke(obj,op,self.radius,self.strength,self.mirror,self.falloff)
        if op in ("Move object","Key pose","Record"):
            if op=="Move object":
                require(not obj.animation_data,"Pose animated objects on the timeline")
            base=obj.matrix_world.copy()
            if self.bone and op in KEYS:
                bone=obj.pose.bones[self.bone]
                base=base@bone.matrix
            d["base"]=base
        if op=="Place asset":
            d["source"]=read_asset(self.asset)
            d["asset"]=self.asset
        if op in ("Duplicate","Delete"):
            require(obj.type in ('CAMERA','MESH') and len(obj.users_collection)==1
                    and len(obj.users_scene)==1 and not obj.children and obj.users==1,
                    "Choose a standalone local prop")
        self.draft=d
        self.lines=[]
        try:
            if op in SINGLE:
                self.finish()
            else:
                self.sample(c,pose,now,1.)
        except Exception:
            self.draft=None
            raise

    def sample(self,c,pose,now,pressure):
        d=self.draft
        op=d['op']
        m=transform(pose)
        obj=self.object(c)
        prev=d.get("last",now)
        require(0<=now-prev<=180_000_000,"Sampling gap. Gesture cancelled")
        d["last"]=now
        if op in tools.INK:
            p=m@Vector((0,0,-.15))
            pts=d["points"]
            dist=(p-pts[-1][0]).length if pts else 0
            require(dist<=.18,"Drawing gap. Try again")
            if not pts or dist>=.002:
                count=max(1,ceil(dist/max(.003,self.width)))
                require(len(pts)+count<=512,"Stroke exceeds 512 points")
                a=pts[-1][0] if pts else p
                for j in range(1,count+1):
                    pts.append((a.lerp(p,j/count),pressure))
                self.lines=[pts[k][0] for j in range(1,len(pts)) for k in (j-1,j)]
        elif op in tools.SCULPT+("Paint",):
            p,n,f=self.hit(c,pose)
            mesh=obj.data
            lines=tools.ring(p,n,self.radius)
            if op=="Paint":
                require(len(d["points"])<512,"Paint limit reached")
                require(mesh.polygons[f].material_index==obj.active_material_index,"Pick the active material")
                d["points"].append(surface.uv_at(mesh,f,p))
            else:
                j=min(mesh.polygons[f].vertices,key=lambda i:(mesh.vertices[i].co-p).length)
                brush=d['brush']
                brush.sample(p,n,j,pressure)
                for i,v in brush.changed.items():
                    if len(lines)>3000:
                        break
                    for k in brush.edges[i]:
                        if i<k:
                            lines.extend((v,brush.changed.get(k,brush.base[k])))
            self.lines=[obj.matrix_world@v for v in lines]
        elif op in tools.MESH:
            delta=obj.matrix_world.inverted().to_3x3()@(m.translation-d["start"].translation)
            if self.snap=="Surface" and op=="Move":
                dest=self.ray(c,pose)[1]
                mesh=obj.data
                j=min(self.indices)
                a=(mesh.vertices[j].co if self.mode=="Vertex" else mesh.polygons[j].center
                   if self.mode=="Face" else sum((mesh.vertices[k].co for k in mesh.edges[j].vertices),Vector())*.5)
                delta=obj.matrix_world.inverted()@dest-a
            if self.snap=="Grid":
                delta=Vector(round(x/.025)*.025 for x in delta)
            if self.axis!="Free":
                delta=Vector(x if i=="XYZ".index(self.axis) else 0 for i,x in enumerate(delta))
            if d.get("preview") and (op!="Move" or (delta-d['delta']).length<.001):
                return
            d['delta']=delta
            tmp=obj.data.copy()
            try:
                self.mesh_edit(tmp,d)
                self.lines=[obj.matrix_world@tmp.vertices[j].co for e in tmp.edges for j in e.vertices]
                d["preview"]=True
            finally:
                bpy.data.meshes.remove(tmp)
        elif op=="Place asset":
            d["world"]=Matrix.Translation(m@Vector((0,0,-.5)))@Matrix.Scale(self.asset_scale,4)
            vs,faces=d["source"]
            self.lines=[d["world"]@Vector(vs[k]) for face in faces[:250] for i in range(len(face))
                        for k in (face[i-1],face[i])]
        else:
            world=m@d["start"].inverted()@d["base"]
            if op=="Record" and obj.type=="CAMERA":
                world=m
            local=world.copy()
            if self.bone and op in KEYS:
                bone=obj.pose.bones[self.bone]
                local=obj.convert_space(pose_bone=bone,matrix=world,from_space='WORLD',to_space='LOCAL')
            d["world"]=world
            d["local"]=local
            if op=="Record":
                require(len(d["samples"])<1800,"Take limit reached")
                d["samples"].append((now-d["start_ns"],local))
            self.lines=wire(obj,world)
            if op=="Record":
                pts=d['samples']
                self.lines.extend(pts[k][1].translation for j in range(1,len(pts)) for k in (j-1,j))

    def finish(self):
        self.draft["down"]=False
        self.status="Review "+self.draft['op']+" / Apply or Cancel"
        self.panel.show("Review")

    def commit(self,c):
        d=self.draft
        require(d and not d["down"] and not d.get("used"),"No completed preview")
        d["used"]=True
        op=d["op"]
        require(d["stamp"]==self.signature(c,op),"Changed target or frame. Retry")
        obj=self.object(c)
        frame=c.scene.frame_current
        if op in tools.INK+LAYER:
            ink,self.layer=tools.draw(c,c.scene.objects.get(self.ink),self.layer,op,d["points"],
                                      self.color,self.width if op=="Ink" else self.radius,self.opacity)
            self.ink=ink.name
        elif op in tools.SCULPT:
            tools.mesh_copy(obj,d['brush'].apply)
        elif op in ('Clear mask','Invert mask'):
            mask=obj.data.attributes.get(tools.MASK)
            values=[1-v.value for v in mask.data] if mask and op=='Invert mask' else [0.]*len(obj.data.vertices)
            tools.mesh_copy(obj,lambda mesh:tools.set_mask(mesh,values))
        elif op in tools.MESH:
            tools.mesh_copy(obj,lambda mesh:self.mesh_edit(mesh,d))
        elif op in LOOK:
            surface.apply(obj,op,self.color,abs(self.strength),self.indices if self.mode=="Face" else (),d["points"])
        elif op in KEYS:
            items=[]
            raw=None
            if op=="Key pose":
                items=[(frame,d["local"])]
            if op=="Record":
                require(len(d['samples'])>=2,"Record a longer take")
                fps=c.scene.render.fps/c.scene.render.fps_base
                samples={frame+round(t/1e9*fps):mat for t,mat in d['samples']}
                require(len(samples)>1,"Record at least two frames")
                items=list(samples.items())
                raw=json.dumps([(t,matrix_values(mat)) for t,mat in d['samples']])
            motion.edit(c,obj,self.bone,op,frame,items,self.interpolation,self.step,raw,d.get("gap"))
        elif op=="Move object":
            obj.matrix_world=d['world']
        elif op in ('Cube','Sphere','Add camera','Place asset','Duplicate'):
            require(len(c.scene.objects)<32,"Studio creation limit 32 objects")
            location=d['world']@Vector((0,0,-.6))
            if op=="Place asset":
                new=place_asset(c,d["asset"],d["source"],d["world"])
            elif op in ("Cube","Sphere"):
                new=add_mesh(c,op,location)
            else:
                if op=="Duplicate":
                    new=obj.copy()
                    new.data=obj.data.copy()
                    new.location.x+=.4
                else:
                    new=bpy.data.objects.new("Studio Camera",bpy.data.cameras.new("Studio Camera"))
                    new.matrix_world=d['world']
                c.scene.collection.objects.link(new)
                focus(c,new)
            self.select(c,new)
        elif op=="Delete":
            bpy.data.objects.remove(obj,do_unlink=True)
            self.target=""
        elif op=="Rename":
            obj.name=self.name
            self.target=obj.name
        else:
            raise ValueError("Unknown operation")
        self.mask_lines=[]
        if op in ("Mask","Invert mask","Clear mask"):
            attr=obj.data.attributes.get(tools.MASK)
            for vertex,item in zip(obj.data.vertices,attr.data):
                if item.value>.01:
                    self.mask_lines.extend((obj.matrix_world@vertex.co,
                        obj.matrix_world@(vertex.co+vertex.normal*(item.value*.012))))
                if len(self.mask_lines)>=4096:
                    break
        self.serial+=1
        self.saved=""
        self.indices.clear()
        self.selection_lines=[]
        self.selection_revision=None
        self.reset(op+" applied / unsaved")
        self.panel.hide()

    def checkpoint(self,c,activate=False):
        require(not self.draft and not self.playing,"Resolve preview and playback first")
        cfg=c.scene.bvr_workspatial
        root=self.project_root or project_root(cfg.studio_folder)
        if self.folder:
            root=root/"Copies"
            require(not root.is_symlink(),"Select a local copies folder")
            root.mkdir(exist_ok=True)
        def stamp():
            return (self.generation,self.serial,c.scene.session_uid,c.scene.frame_current,
                    tuple((o.session_uid,matrix_values(o.matrix_world),
                           tools.revision(o) if o.type=="MESH" and o.name==self.target else None,
                           motion.motion_revision(o) if o.name==self.target else None,
                           tools.drawing_revision(o) if o.name==self.ink else None)
                          for o in c.scene.objects))
        c.view_layer.update()
        before=stamp()
        self.saved=""
        started=monotonic_ns()
        path=save_copy(str(root),self.name,lambda:before==stamp() and not self.draft,activate=activate)
        self.last_save_ns=monotonic_ns()-started
        self.project_root=self.project_root or (root.parent if self.folder else root)
        self.saved=str(path)
        c.window_manager.bvr_studio_recovery=self.saved
        self.status=("Active file " if activate else "Saved copy ")+path.name
        return path

    def change_frame(self,c,f):
        require(-1048574<=f<=1048574,"Frame outside Blender range")
        c.scene.frame_set(int(f))
        self.indices.clear()
        self.selection_lines=[]
        self.mask_lines=[]
        self.selection_revision=None

    def action(self,c,key,pose,now):
        from .studio_ui import GROUPS
        s=c.scene
        obj=self.object(c)
        require(not self.draft or key in ('Apply','Cancel','Audition'),"Apply or Cancel first")
        if key=="Cancel":
            self.reset("Cancelled")
            self.panel.hide()
        elif key=="Apply":
            require(self.draft and not self.draft["down"],"Finish first")
            self.audition=None
            apply_once(self)
        elif key=="Audition":
            require(self.draft and self.draft["samples"],"Record a take first")
            self.audition=now
            self.panel.hide()
        elif key=="Close":
            self.panel.hide()
        elif key in GROUPS:
            self.panel.show(key)
        elif key=="Move panel":
            self.panel.moving=True
            self.status="Move hand and pull trigger to pin"
        elif key=="Pin here":
            self.panel.pinned=not self.panel.pinned
            self.panel.anchor=None
            self.status="Panel pinned" if self.panel.pinned else "Panel follows next open"
        elif key in ("Smaller","Larger"):
            self.panel.size=max(.55,min(1.35,self.panel.size+(.1 if key=="Larger" else -.1)))
        elif key=="Switch hand":
            self.reset("Release then pull new trigger",True)
            self.panel.hide()
        elif key=="Exit VR":
            self.exit=True
        elif key in ("Save copy","Save as","Save"):
            self.checkpoint(c,activate=key!="Save copy")
        elif key=="Folder":
            self.folder=1-self.folder
            self.status="Destination "+("Copies" if self.folder else "Project")
        elif key=="Versions":
            p=self.project_root or project_root(s.bvr_workspatial.studio_folder)
            p=p/"Copies" if self.folder else p
            pattern=self.name+"-[0-9][0-9][0-9][0-9]"
            files=sorted([*p.glob(pattern+".blend"),*(d/(d.name+".blend") for d in p.glob(pattern)
                          if d.is_dir() and not d.is_symlink() and (d/(d.name+".blend")).is_file())],
                         key=lambda f:f.stat().st_mtime_ns)
            require(files,"No copies in this folder")
            i=next((i for i,x in enumerate(files) if str(x)==self.selected_path),len(files))
            self.selected_path=str(files[i-1])
            c.window_manager.bvr_studio_recovery=self.selected_path
            self.status="Recover after exit "+Path(self.selected_path).name
        elif self.panel.page.startswith("Name"):
            if key=="Done":
                require(self.name,"Enter a name")
                self.panel.show("Project")
            elif key=="More":
                pages=("Name","Name1","Name2","Name3")
                self.panel.show(pages[(pages.index(self.panel.page)+1)%4])
            elif key=="Backspace":
                self.name=self.name[:-1]
            elif len(key)==1:
                self.name=(self.name+key)[:28]
            self.status="Name "+self.name
        elif key in ("Undo","Redo"):
            fn=bpy.ops.ed.undo if key=="Undo" else bpy.ops.ed.redo
            require(fn.poll() and 'FINISHED' in fn(),key+" unavailable")
            self.after_undo(c)
        elif key in ("Next object","Camera"):
            choices=[o for o in c.scene.objects if o.visible_get() and o.type in (
                ("CAMERA",) if key=="Camera" else ("CAMERA","MESH","ARMATURE"))]
            require(choices,"No available target")
            index=choices.index(obj)+1 if obj in choices else 0
            self.select(c,choices[index%len(choices)])
        elif key in ('Next bone','Object keys'):
            require(obj,"Choose target")
            if key=="Next bone":
                require(obj.type=='ARMATURE' and obj.pose.bones,"Choose an armature")
                names=[b.name for b in obj.pose.bones if not b.constraints and not b.bone.use_connect]
                require(names,"No free bone")
                self.bone=names[(names.index(self.bone)+1)%len(names)] if self.bone in names else names[0]
            else:
                self.bone=""
        elif key in ('Next asset','Previous asset','Category'):
            folder=s.bvr_workspatial.studio_assets
            require(folder,"Set the Studio catalog folder")
            roots=categories(folder)
            if self.category not in roots:
                self.category=roots[0]
            if key=="Category":
                self.category=roots[(roots.index(self.category)+1)%len(roots)]
                self.asset=None
            choices=assets(str(self.category))
            direction=-1 if key=='Previous asset' else 1
            self.asset=(choices[(choices.index(self.asset)+direction)%len(choices)]
                        if self.asset in choices else choices[0] if choices else None)
            self.status=self.category.name+" / "+(self.asset.name if self.asset else "Empty")
        elif key in ("Scale up","Scale down"):
            self.asset_scale=min(16.,max(.0625,self.asset_scale*(2 if key=="Scale up" else .5)))
            self.status=f"Asset scale {self.asset_scale}"
        elif key=="Preview OBJ":
            self.begin(c,pose,now,"Place asset")
            self.finish()
        elif key in ("Vertex","Edge","Face"):
            self.mode=key
            self.indices.clear()
            self.selection_lines=[]
            self.tool="Pick"
            self.panel.hide()
        elif key=="Multi":
            self.additive=not self.additive
            self.status="Toggle selection" if self.additive else "Single selection"
        elif key in SINGLE:
            self.begin(c,pose,now,key)
        elif key in ACTIONS+('Pick','Select','Scrub'):
            self.tool=key
            self.panel.hide()
            self.status="Trigger to use "+key
        elif key=="Next layer":
            ink=c.scene.objects.get(self.ink)
            require(ink,"Draw ink first")
            self.layer=(self.layer+1)%len(ink.data.layers)
        elif key=="Swatch":
            self.color=(self.color+1)%len(tools.COLORS)
            self.status=("Amber","Cyan","Red","Violet","White","Black")[self.color]
        elif key=="Preset":
            presets=(("Marker",.006,1.),("Pencil",.003,.5),("Ribbon",.011,1.),("Wash",.018,.25))
            self.preset=(self.preset+1)%len(presets)
            self.status,self.width,self.opacity=presets[self.preset]
        elif key.startswith(("Radius ","Strength ","Amount ","Width ")):
            attr=key.split()[0].lower()
            low,high={"radius":(.005,.5),"strength":(.05,1.),"amount":(.002,.3),"width":(.001,.04)}[attr]
            v=getattr(self,attr)
            setattr(self,attr,max(low,min(high,abs(v)*(1.35 if key.endswith("+") else 1/1.35)))*(-1 if v<0 else 1))
        elif key=="Reverse":
            self.strength=-self.strength
        elif key=="Pressure":
            require(self.pressure or len(self.analog)>=5 and self.limits[1]-self.limits[0]>.55,
                    "Need measured analog range. Slowly squeeze and release")
            self.pressure=not self.pressure
            self.status="Trigger modulation" if self.pressure else "Fixed strength"
        elif key in ("Mirror","Onion skin"):
            attr='mirror' if key=='Mirror' else 'ghosts'
            setattr(self,attr,not getattr(self,attr))
            self.status=key+(" on" if getattr(self,attr) else " off")
        elif key in ("Frame 1","Frame 25","Previous","Next"):
            self.change_frame(c,{"Frame 1":1,"Frame 25":25,"Previous":s.frame_current-self.step,
                                 "Next":s.frame_current+self.step}[key])
        elif key in ("Set start","Set end"):
            setattr(s,"frame_start" if key=="Set start" else "frame_end",s.frame_current)
            self.saved=""
        elif key=="Play":
            self.playing=None if self.playing else (now,s.frame_current)
            self.panel.hide()
        else:
            attr,values={"Curve":("interpolation",("LINEAR","BEZIER","CONSTANT")),
                         "Axis":("axis",("Free","X","Y","Z")),"Snap":("snap",("Off","Grid","Surface")),
                         "Segments":("segments",(1,2,3,4,6)),"Slide":("slide",(.5,.25,.75)),
                         "Falloff":("falloff",(1,2,3,4)),"Step":("step",(1,5,10,24,-1,-5)),
                         "Opacity":("opacity",(1.,.25,.5,.75))}[key]
            v=values[(values.index(getattr(self,attr))+1)%len(values)]
            setattr(self,attr,v)
            self.status=f"{key} {v}"

    def after_undo(self,c):
        self.reset("History changed. Release to continue",True)
        self.scene=c.scene.session_uid
        self.saved=""
        if self.ink not in c.scene.objects:
            self.ink=""
        if not self.ink:
            self.ink=next((o.name for o in c.scene.objects if o.get("bvr_ink")),"")
        self.layer=0
        if not self.object(c):
            self.target=c.active_object.name if c.active_object else ""
        self.panel.hide()

    def step_inputs(self,c,head,poses,buttons,menu,cancel,now,units):
        require(now>self.last_ns,"Repeated input")
        if self.last_ns:
            self.samples_ns.append(now-self.last_ns)
            if len(self.samples_ns)>1024:
                del self.samples_ns[:512]
        self.last_ns=now
        down={k:v>.5 for k,v in buttons.items()}
        edges=[r for r,v in down.items() if v and not self.buttons.get(r)]
        opened=menu and not self.buttons.get("menu")
        self.buttons={**down,"menu":menu}
        if cancel:
            if self.draft and self.draft['down'] and self.draft["op"]=="Record":
                self.finish()
                self.ready=False
            elif self.ready:
                self.reset("Cancelled")
                self.panel.hide()
            return
        if not self.ready:
            self.ready=not menu and all(v<.15 for v in buttons.values())
            return
        if not self.role:
            if len(edges)==1 and poses.get(edges[0]):
                self.role=edges[0]
                self.ready=False
                self.panel.show("Review" if self.draft else "Home")
                self.status=("Partial take stopped at gap" if self.draft else
                             self.role+" active. Point and pull to choose")
            return
        hand=poses.get(self.role)
        if not hand:
            self.interrupt("Tracking missing. Release and confirm again")
            return
        v=buttons[self.role]
        self.limits=[min(self.limits[0],v),max(self.limits[1],v)]
        self.analog.add(round(v,2))
        gain=max(.1,min(1.,v)) if self.pressure else 1.
        scene=c.scene
        if self.playing:
            if opened or edges:
                self.playing=None
                self.ready=False
            else:
                start,f=self.playing
                span=scene.frame_end-scene.frame_start+1
                self.change_frame(c,scene.frame_start+(f-scene.frame_start+
                    int((now-start)*1e-9*scene.render.fps/scene.render.fps_base))%span)
            return
        if self.audition:
            samples=self.draft["samples"]
            chosen=next((mat for t,mat in samples if t>=now-self.audition),None)
            if chosen is None or edges or opened:
                self.audition=None
                self.panel.show("Review")
                self.ready=False
            else:
                obj=self.object(c)
                if self.bone:
                    chosen=obj.convert_space(pose_bone=obj.pose.bones[self.bone],matrix=chosen,
                                             from_space="LOCAL",to_space="WORLD")
                self.lines=wire(obj,chosen)
            return
        if self.draft and self.draft['down']:
            if not down[self.role]:
                self.finish()
            else:
                self.sample(c,hand,now,gain)
            return
        if self.panel.moving:
            if self.role in edges:
                self.panel.moving=False
                self.status="Panel pinned"
                self.ready=False
            return
        if opened:
            if self.panel.open and not self.draft:
                self.panel.hide()
            else:
                if self.panel.pinned:
                    self.panel.anchor=None
                self.panel.show("Review" if self.draft else "Home")
            self.ready=False
            return
        if self.panel.open:
            hover=self.panel.point(head,hand,units)
            if self.role in edges and hover:
                self.ready=False
                self.action(c,hover,hand,now)
        elif self.tool=="Scrub":
            if self.role in edges:
                self.scrub=hand.position[0],scene.frame_current
            if down[self.role] and self.scrub:
                x,f=self.scrub
                self.change_frame(c,f+round((hand.position[0]-x)*100/units))
        elif self.role in edges:
            self.begin(c,hand,now)

    def tick(self,app,native):
        c=app.context
        head=dict(native.poses)["head"]
        scale=max(.001,c.window_manager.xr_session_state.viewer_scale)*app.units
        poses=dict(native.aims)
        hand=poses.get(self.role)
        buttons=app.xr.studio_buttons
        nav=native.navigation
        try:
            navigating=False
            self.nav_lines=[]
            if self.role and not self.panel.open and not self.draft and not self.playing and not any(
                    x>.15 for x in buttons.values()) and not (nav.cancel or nav.menu_left or nav.menu_right):
                navigating=app._navigate_view(native)
                if navigating:
                    self.nav_lines=app.navigation_feedback.beam
                    self.status=app.navigation_feedback.status
                    self.ready=False
                    self.scrub=None
            else:
                app.navigation.reset()
            if not navigating:
                self.step_inputs(c,head,poses,buttons,nav.menu_left or nav.menu_right,nav.cancel,
                                 native.timestamp_ns,scale)
        except Exception as error:
            if self.draft and self.draft["down"] and self.draft["op"]=="Record":
                self.interrupt(error)
            elif self.draft and (self.draft["down"] or self.draft.get("used")):
                self.reset(str(error))
                self.panel.hide()
            self.status=(str(error) or type(error).__name__).splitlines()[0][:62]
            self.ready=False
        if self.exit:
            app.close()
            return False
        self.panel.point(head,hand,scale)
        obj=self.object(c)
        self.ghost_lines=motion.ghost_lines(obj,c.scene.frame_current) if self.ghosts and obj else []
        app.status=self.status
        label=(self.draft["op"]+" / RELEASE TO REVIEW" if self.draft and self.draft["down"] else
               self.panel.page if self.panel.open else self.tool)
        info=(f"{self.role or 'CONFIRM HAND'} / {label} / {self.target[:18]} {self.bone[:12]} F{c.scene.frame_current}",
              self.status[:62],self.info_line(), "STICK MENU / CANCEL OR STOP EITHER HAND / TRACKING UNKNOWN")
        self.panel.draw(app.renderer,head,hand,self,info)
        return True

    def info_line(self):
        if self.panel.page=="Project" and self.panel.open and self.last_save_ns and self.samples_ns:
            p95=sorted(self.samples_ns)[int((len(self.samples_ns)-1)*.95)]/1e6
            return f"Save {self.last_save_ns/1e6:.0f} ms / Service interval P95 {p95:.1f} ms"
        if self.panel.page=="Catalog" and self.panel.open:
            return f"Scale {self.asset_scale} / "+(self.asset.name if self.asset else "Choose an OBJ")
        if self.panel.page=="Project" and self.panel.open:
            if self.saved:
                return ("Active " if Path(self.saved)==Path(bpy.data.filepath) else "Copy ")+Path(self.saved).name
            return "Project "+self.name+" / Unsaved"
        if self.panel.page in ("Model","Geometry"):
            return f"{self.mode} {len(self.indices)} / {self.axis} {self.snap} / {self.amount:.3f} / Seg {self.segments} / Slide {self.slide}"
        if self.panel.page in ("Animate","Key tools","Timeline"):
            return f"{self.interpolation} / Step {self.step} / {self.bone or 'Object'}"
        return f"Layer {self.layer+1} / W {self.width:.3f} A {self.opacity:.2f} / R {self.radius:.3f} S {self.strength:.2f}"


# The menu and tests dispatch the same single-use, native Undo operator.
_pending={}


def apply_once(studio):
    from uuid import uuid4
    token=uuid4().hex
    _pending[token]=studio
    try:
        require("FINISHED" in bpy.ops.bvr.studio_commit("EXEC_DEFAULT",True,token=token),"Apply failed")
    finally:
        _pending.pop(token,None)


class BVR_OT_studio_commit(bpy.types.Operator):
    bl_idname="bvr.studio_commit"
    bl_label="Apply Studio Edit"
    bl_options={"UNDO","INTERNAL"}
    token:bpy.props.StringProperty(options={"SKIP_SAVE"})
    def execute(self,c):
        studio=_pending.pop(self.token,None)
        if not studio:
            return {"CANCELLED"}
        try:
            studio.commit(c)
            return {"FINISHED"}
        except Exception as exc:
            self.report({"ERROR"},str(exc))
            return {"CANCELLED"}
