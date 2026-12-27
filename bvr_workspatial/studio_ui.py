"""World anchored Studio palette. The modal loop prepares immutable GPU batches."""
from math import sin,cos,tau
from .coordinates import Pose,compose,inverse,transform_point

GROUPS={
 "Home":("Drawing","Sculpt","Model","Animate","Surface","Objects","Project","Settings"),
 "Drawing":("Ink","Erase point","Erase stroke","Add layer","Next layer","Hide layer","Lock layer","Swatch","Width +","Width -","Opacity","Preset"),
 "Sculpt":("Clay","Clay Strips","Smooth","Grab","Crease","Mask","Invert mask","Clear mask","Mirror","Falloff","Settings"),
 "Model":("Vertex","Edge","Face","Multi","Move","Extrude","Inset","Bevel","Loop cut","Subdivide","Geometry","Select"),
 "Geometry":("Amount +","Amount -","Segments","Slide","Axis","Snap","Model"),
 "Animate":("Key pose","Timeline","Play","Onion skin","Next bone","Object keys","Record","Camera","Add camera","Next object","Select","Key tools"),
 "Key tools":("Move key","Delete key","Curve","Set curve","Step","Animate"),
 "Timeline":("Frame 1","Frame 25","Previous","Next","Step","Set start","Set end","Play","Key pose","Animate","Key tools","Scrub"),
 "Surface":("Material","Swatch","Color","Metallic","Roughness","Noise","Paint","Connect","Disconnect","Remove image","Vertex color","Settings"),
 "Objects":("Select","Next object","Move object","Cube","Sphere","Duplicate","Delete","Rename","Catalog","Place asset","Name","Add camera"),
 "Catalog":("Previous asset","Next asset","Category","Scale up","Scale down","Preview OBJ","Place asset","Objects"),
 "Project":("Save copy","Name","Folder","Versions","Undo","Redo","Save as","Save","Move panel","Pin here","Exit VR","Objects"),
 "Settings":("Radius +","Radius -","Strength +","Strength -","Reverse","Pressure","Smaller","Larger","Pin here","Switch hand","Project","Home"),
 "Review":("Apply","Cancel","Audition"),
}
for i,s in enumerate(("ABCDEFGHI","JKLMNOPQR","STUVWXYZ-","0123456789")):
    GROUPS["Name" if i==0 else "Name"+str(i)]=tuple(s)+("More","Backspace","Done")


class Panel:
    def __init__(self):
        self.anchor=None
        self.page="Home"
        self.open=False
        self.size=1.
        self.pinned=False
        self.hover=""
        self._cache=None
        self.moving=False

    def hide(self):
        self.open=False
        self.hover=""
        self.moving=False

    def show(self,page):
        self.page=page
        self.open=True
        if not self.pinned:
            self.anchor=None

    def boxes(self):
        entries=GROUPS[self.page]
        if self.page=="Home":
            for i,name in enumerate(entries):
                a=i*tau/8
                yield name,.227*sin(a),.155*cos(a),.066,.026
            yield "Undo",0,0,.064,.027
        else:
            for i,name in enumerate(entries):
                yield name,(i%3-1)*.178,.118-(i//3)*.061,.084,.026
        if self.page!="Review":
            yield "Home",-.18,-.217,.08,.024
            yield "Close",0,-.217,.08,.024
            yield "Save copy",.18,-.217,.08,.024

    def point(self,head,hand,units):
        self.hover=""
        self.scale=self.size*units
        if self.anchor is None:
            self.anchor=compose(head,Pose((0,0,-.82*units)))
        if self.moving and hand:
            self.anchor=Pose(transform_point(hand,(0,0,-.65*units)),head.rotation)
            self.pinned=True
        if self.open and hand and not self.moving:
            local=compose(inverse(self.anchor),hand)
            origin=local.position
            end=transform_point(local,(0,0,-1))
            dz=end[2]-origin[2]
            if dz<-.001 and origin[2]>0:
                x,y=((origin[j]-(end[j]-origin[j])*origin[2]/dz)/self.scale for j in (0,1))
                for name,u,v,w,h in self.boxes():
                    if abs(x-u)<=w and abs(y-v)<=h:
                        self.hover=name
                        break
        return self.hover

    def draw(self,renderer,head,hand,studio,info):
        from mathutils import Matrix,Quaternion,Vector
        from gpu_extras.batch import batch_for_shader
        from .ui import _FONT
        scale=self.scale
        anchor=self.anchor if self.open else compose(head,Pose((0,-.16*scale,-.78*scale)))
        batches=[]
        def batch(dest,mode,points,color):
            if points:
                dest.append((batch_for_shader(renderer.shader,mode,{"pos":points}),color))
        def at(x,y):
            return (x,y,0)
        def text(s,x,y,pixel=.00165):
            # Build in panel space once. Moving the viewer only changes the GPU transform.
            for i,char in enumerate(s[:64].upper()):
                for j,row in enumerate(_FONT.get(char,_FONT[" "])):
                    for k,bit in enumerate(row):
                        if bit=="1":
                            u,v=x+pixel*(6*i+k),y-pixel*j
                            w=pixel*.85
                            yield from ((u,v,0),(u+w,v,0),(u+w,v-w,0),
                                        (u,v,0),(u+w,v-w,0),(u,v-w,0))
        key=(self.open,self.page,self.hover,info)
        if not self._cache or self._cache[0]!=key:
            fixed=[]
            labels=[]
            base=[]
            active=[]
            if self.open:
                for name,x,y,w,h in self.boxes():
                    coords=[at(x+dx*w,y+dy*h) for dx,dy in ((-1,-1),(1,-1),(1,1),(-1,1))]
                    (active if name==self.hover else base).extend(coords[j] for j in (0,1,2,0,2,3))
                    labels.extend(text(name,x-len(name)*.0055,y+.006,.00184))
            for i,line in enumerate(info):
                y=(.298 if self.open else -.012)-i*.022
                pts=[at(x,y+dy) for x,dy in ((-.307,-.017),(.307,-.017),(.307,.005),(-.307,.005))]
                base.extend(pts[j] for j in (0,1,2,0,2,3))
                labels.extend(text(line,-.298,y,.00153))
            batch(fixed,"TRIS",base,(.008,.035,.05,.92))
            batch(fixed,"TRIS",active,(.02,.48,.34,1))
            batch(fixed,"TRIS",labels,(.85,1,.94,1))
            self._cache=key,tuple(fixed)
        if hand:
            batch(batches,"LINES",[hand.position,transform_point(hand,(0,0,-3*scale))],(.1,.8,1,1))
        batch(batches,"LINES",studio.nav_lines,(.2,.8,1,1))
        batch(batches,"LINES",studio.mask_lines,(1,.11,.36,.9))
        batch(batches,"LINES",studio.lines,(1,.48,.04,1))
        batch(batches,"LINES",studio.selection_lines,(.2,.95,.55,1))
        if studio.ghost_lines:
            batch(batches,"LINES",studio.ghost_lines,(.55,.45,1,.7))
        matrix=Matrix.LocRotScale(Vector(anchor.position),Quaternion(anchor.rotation),Vector((scale,)*3))
        renderer.batches=tuple(batches)
        renderer.overlay=(matrix,self._cache[1])
