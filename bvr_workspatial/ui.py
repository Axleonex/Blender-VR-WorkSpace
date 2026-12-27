"""Desktop preparation plus cached stereo spatial feedback and one-controller menus."""
import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, PointerProperty, StringProperty
from bpy.app.handlers import persistent
from . import app, workspace
from .geometry_gateway import BVR_OT_author
from .studio import BVR_OT_studio_commit, Studio
from .coordinates import Pose, compose, transform_point
import math
from time import monotonic_ns

_PROFILES = (
    ("/interaction_profiles/oculus/touch_controller","Touch","Oculus/Meta Touch candidate"),
    ("/interaction_profiles/valve/index_controller","Index","Valve Index candidate"),
    ("/interaction_profiles/htc/vive_controller","Vive","HTC Vive candidate"),
    ("/interaction_profiles/khr/simple_controller","Simple","Generic select/menu candidate"))
_ACTIVE_MODAL = None
_SAVE_TICKET = None
_DESKTOP_HANDLER = None
_DESKTOP_CACHE = None


def _desktop_preview():
    global _DESKTOP_CACHE
    instance = app.get()
    job = instance.job if instance and not instance.xr else None
    if (not job or not job.lines or job.scene != bpy.context.scene.session_uid
            or not bpy.context.space_data.overlay.show_overlays):
        _DESKTOP_CACHE = None
        return
    import gpu
    from gpu_extras.batch import batch_for_shader
    if _DESKTOP_CACHE is None or _DESKTOP_CACHE[0] is not job.lines:
        shader = gpu.shader.from_builtin("UNIFORM_COLOR")
        batch = batch_for_shader(shader,"LINES",{"pos":job.lines})
        _DESKTOP_CACHE = (job.lines,shader,batch)
    _,shader,batch = _DESKTOP_CACHE
    old = gpu.state.depth_test_get()
    try:
        gpu.state.depth_test_set("NONE")
        shader.bind()
        shader.uniform_float("color",(1,.55,.12,1))
        batch.draw(shader)
    finally:
        gpu.state.depth_test_set(old)

class BVR_Settings(bpy.types.PropertyGroup):
    studio_folder: StringProperty(name="Studio copies",subtype='DIR_PATH',options={'SKIP_SAVE'})
    studio_assets: StringProperty(name="Local OBJ catalog",subtype='DIR_PATH',options={'SKIP_SAVE'})
    mode: EnumProperty(name="Workflow",items=(("STAGE","Staging","Place, Aim and Free Grab"),
        ("CAMERA","Camera Recording","Controller camera transform takes"),
        ("PUPPET","Puppetry","Object or reference rig performance"),
        ("MOCAP","Live VR Mocap","Six-point calibrated tracker rig capture"),
        ("KEYS","Two poses","Author frames 1 and 25")))
    face_index: bpy.props.IntProperty(name="Desktop face",min=0,default=0)
    face_distance: FloatProperty(name="Extrude",min=-2,max=2,default=.25)
    dab_radius: FloatProperty(name="Dab radius",min=.001,max=5,default=.35)
    dab_strength: FloatProperty(name="Dab depth",min=-1,max=1,default=.1)
    pose_offset: bpy.props.FloatVectorProperty(name="Desktop offset",size=3,subtype='TRANSLATION')
    profile: EnumProperty(name="Controller profile",items=_PROFILES)
    puppet_control: EnumProperty(name="Puppet control",items=(("head","Head","Head control"),("left_hand","Left Hand","Left-hand bone control"),("right_hand","Right Hand","Right-hand bone control")))
    navigation_enabled: BoolProperty(name="Enable VR navigation",default=True)
    navigation_hand: EnumProperty(name="Turn / teleport hand",items=(("RIGHT","Right","Left stick moves"),("LEFT","Left","Right stick moves")))
    navigation_speed: FloatProperty(name="Move speed (m/s)",default=1.5,min=.1,max=5)
    navigation_turn: EnumProperty(name="Snap turn",items=tuple((str(n),str(n)+" degrees","") for n in (15,30,45,60,90)),default="30")
    gain: FloatProperty(name="Manipulation gain",default=1.0,min=0.01,max=10)
    manual_unknown: BoolProperty(name="Manual stop for UNKNOWN validity",default=False,
        description="Accept native per-device loss is not exposed; stop manually if tracking fails")
    confirm_head: BoolProperty(name="Head role checked",default=False,options={"SKIP_SAVE"})
    confirm_left: BoolProperty(name="Left hand checked",default=False,options={"SKIP_SAVE"})
    confirm_right: BoolProperty(name="Right hand checked",default=False,options={"SKIP_SAVE"})
    confirm_waist: BoolProperty(name="Waist checked",default=False,options={"SKIP_SAVE"})
    confirm_left_foot: BoolProperty(name="Left foot checked",default=False,options={"SKIP_SAVE"})
    confirm_right_foot: BoolProperty(name="Right foot checked",default=False,options={"SKIP_SAVE"})

class BVR_OT_prepare(bpy.types.Operator):
    bl_idname = "bvr.prepare"
    bl_label = "Prepare Selected Working Set"
    bl_description = "Prepare bounded proxies and admitted source identities outside VR"
    def execute(self,context):
        try:
            count = app.get(context).prepare()
            self.report({"INFO"},str(count)+" targets prepared")
            return {"FINISHED"}
        except Exception as exc:
            self.report({"ERROR"},str(exc))
            return {"CANCELLED"}

class BVR_OT_lantern(bpy.types.Operator):
    bl_idname = "bvr.lantern"
    bl_label = "Create Studio Lantern"
    bl_description = "Add a UV mapped lantern at the cursor for the immersive trial"
    bl_options = {"REGISTER","UNDO"}

    @classmethod
    def poll(cls,context):
        return context.mode=="OBJECT" and not (app.get() and app.get().xr)

    def execute(self,context):
        from .studio_scene import lantern
        lantern(context)
        return {"FINISHED"}


def _add_studio(self,context):
    self.layout.operator("bvr.lantern",icon="MESH_CYLINDER")


class BVR_OT_start(bpy.types.Operator):
    studio: BoolProperty(default=False,options={"SKIP_SAVE"})
    bl_idname = "bvr.start"
    bl_label = "Enter VR"
    _timer = None
    _wm = None
    _next_service_ns = 0
    def execute(self,context):
        global _ACTIVE_MODAL
        if _ACTIVE_MODAL is not None:
            self.report({"ERROR"},"BVR session already running")
            return {"CANCELLED"}
        try:
            from . import _optional
            if _optional:
                _optional.check_xr_owner(context)
            if getattr(self,"studio",False):
                previous=app.get()
                if previous and (previous.xr or workspace.busy_reason(previous) or previous.parked.preview):
                    raise ValueError("Resolve outstanding work before entering Studio")
                if context.scene.bvr_workspatial.profile.endswith("simple_controller"):
                    raise ValueError("Studio requires aim, stick click and independent Cancel")
                session=Studio(context)
                app.shutdown()
                instance=app.get(context)
                instance.studio=session
                instance.units=1.0/context.scene.unit_settings.scale_length
            app.get(context).start(context)
            self._wm = context.window_manager
            self._timer = self._wm.event_timer_add(0.02,window=context.window)
            self._next_service_ns = monotonic_ns() + 20_000_000
            context.window_manager.modal_handler_add(self)
            _ACTIVE_MODAL = self
            return {"RUNNING_MODAL"}
        except Exception as exc:
            self.cleanup()
            self.report({"ERROR"},str(exc))
            return {"CANCELLED"}
    def modal(self,context,event):
        instance = app.get()
        if not instance or instance._closed:
            self.cleanup()
            return {"FINISHED"}
        if event.type == "ESC":
            instance.close()
            self.cleanup()
            return {"FINISHED"}
        if event.type == "TIMER" and self._timer is not None:
            # Blender Event exposes a type, not the originating Timer handle.
            # Other timer events may wake this handler: cap service starts at
            # the owned timer's 20ms cadence without guessing event identity.
            now = monotonic_ns()
            if now < self._next_service_ns:
                return {"PASS_THROUGH"}
            self._next_service_ns = now + 20_000_000
            if not instance.tick():
                self.cleanup()
                return {"FINISHED"}
            if context.area:
                context.area.tag_redraw()
        return {"PASS_THROUGH"}
    def cleanup(self):
        global _ACTIVE_MODAL
        if self._timer is not None:
            try:
                self._wm.event_timer_remove(self._timer)
            except (ReferenceError,RuntimeError):
                pass
            self._timer = None
        self._next_service_ns = 0
        if _ACTIVE_MODAL is self:
            _ACTIVE_MODAL = None

class BVR_OT_command(bpy.types.Operator):
    bl_idname = "bvr.command"
    bl_label = "BVR Command"
    command: StringProperty()
    def execute(self,context):
        try:
            instance = app.get(context)
            if self.command == "SELECT_CONTROL":
                instance.select_puppet_control(context.scene.bvr_workspatial.puppet_control)
            else:
                instance.command(self.command)
            if context.area:
                context.area.tag_redraw()
            return {"FINISHED"}
        except Exception as exc:
            self.report({"ERROR"},str(exc))
            return {"CANCELLED"}

class BVR_OT_fixture(bpy.types.Operator):
    bl_idname = "bvr.fixture"
    bl_label = "Create Reference Fixture"
    bl_options = {"REGISTER","UNDO"}
    kind: EnumProperty(items=(("STAGE","Staging","Three props and a camera"),
                              ("SHOT","Shot","Shared props, sculpt grid and camera"),
                              ("RIG","Reference Rig","Documented supported humanoid rig")))
    def execute(self,context):
        # Distribution embeds fixture creators via the admitted rig adapter/gateway.
        try:
            instance = app.get()
            if instance and (instance.xr or workspace.busy_reason(instance)):
                raise ValueError("Finish the current workflow before creating a fixture")
            if self.kind == "SHOT":
                from .fixtures import make_stage
                make_stage(context)
            elif self.kind == "RIG":
                from .puppetry.rig_adapter import create_reference_rig
                rig = create_reference_rig(context)
                for obj in context.selected_objects:
                    obj.select_set(False)
                rig.select_set(True)
                context.view_layer.objects.active = rig
            else:
                collection = bpy.data.collections.new("BVR Staging Fixture")
                context.scene.collection.children.link(collection)
                for obj in context.selected_objects:
                    obj.select_set(False)
                for index in range(3):
                    mesh = bpy.data.meshes.new("BVR Prop Mesh")
                    mesh.from_pydata([(-.2,-.2,-.2),(.2,-.2,-.2),(.2,.2,-.2),(-.2,.2,-.2),
                                      (-.2,-.2,.2),(.2,-.2,.2),(.2,.2,.2),(-.2,.2,.2)],
                                     [],[(0,1,2,3),(4,7,6,5),(0,4,5,1),(1,5,6,2),(2,6,7,3),(4,0,3,7)])
                    obj = bpy.data.objects.new("BVR Prop "+str(index+1),mesh)
                    obj.location = (index*.75-0.75,1.5,1.0)
                    collection.objects.link(obj)
                    obj.select_set(True)
                data = bpy.data.cameras.new("BVR Fixture Camera")
                camera = bpy.data.objects.new("BVR Fixture Camera",data)
                collection.objects.link(camera)
                camera.location = (0,-2,1.3)
                camera.select_set(True)
                context.view_layer.objects.active = camera
            return {"FINISHED"}
        except Exception as exc:
            self.report({"ERROR"},str(exc))
            return {"CANCELLED"}

class BVR_OT_save(bpy.types.Operator):
    bl_idname = "bvr.save"
    bl_label = "Save Blender File"
    def execute(self,context):
        instance = app.get(context)
        if instance.immersive:
            self.report({"ERROR"},"Exit VR before saving")
            return {"CANCELLED"}
        if bpy.data.filepath:
            return bpy.ops.wm.save_mainfile()
        return bpy.ops.wm.save_as_mainfile("INVOKE_DEFAULT")

class BVR_PT_main(bpy.types.Panel):
    bl_label = "Blender VR WorkSpace"
    bl_idname = "BVR_PT_main"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Blender VR WorkSpace"
    def draw(self,context):
        layout = self.layout
        settings = context.scene.bvr_workspatial
        instance = app.get()
        from . import EDITION, integration_error
        layout.label(text=f"{EDITION} 0.4.0  /  Studio preview",icon="INFO")
        if instance and instance.studio:
            layout.label(text=instance.status)
            layout.operator("bvr.command",text="Exit Studio").command="EXIT"
            return
        studio=layout.box()
        studio.enabled=not (instance and (instance.xr or workspace.busy_reason(instance)))
        studio.label(text="Immersive Studio / Experimental")
        studio.operator("bvr.lantern",icon="MESH_CYLINDER")
        studio.prop(settings,"studio_folder")
        studio.prop(settings,"studio_assets")
        if context.window_manager.bvr_studio_recovery:
            studio.prop(context.window_manager,"bvr_studio_recovery",text="Recovery copy")
        studio.operator("bvr.start",text="Enter Studio VR",icon="PLAY").studio=True
        if integration_error:
            layout.label(text="Core only - " + integration_error, icon="ERROR")
        mode = settings.mode
        live = bool(instance and instance.xr)
        busy = workspace.busy_reason(instance) if instance else ""
        group = layout.box()
        group.label(text=workspace.GROUPS[mode],icon="WORKSPACE")
        for name, items in (("Shape & Dress",(("STAGE","Stage and shape"),)),
                            ("Animate & Frame",(("KEYS","Two poses"),("CAMERA","Camera"))),
                            ("Rehearse & Capture",(("PUPPET","Puppet"),("MOCAP","Mocap")))):
            group.label(text=name)
            row = group.row(align=True)
            for value,label in items:
                op = row.operator("bvr.command",text=label,depress=mode==value)
                op.command = next(k for k,v in workspace.SWITCHES.items() if v==value)
        if busy:
            group.label(text=busy,icon="INFO")
        if instance and instance.job:
            try:
                group.label(text=instance.job.kind+" / "+instance.job.target.name)
            except ReferenceError:
                group.label(text="Source removed - cancel and prepare again")
        setup = layout.column()
        setup.enabled = not live and not busy
        setup.prop(settings,"profile")
        setup.prop(settings,"gain")
        setup.operator("bvr.fixture",text="Create Shot Fixture").kind="SHOT"
        row = setup.row(align=True)
        row.operator("bvr.fixture",text="Staging Fixture").kind="STAGE"
        row.operator("bvr.fixture",text="Reference Rig").kind="RIG"
        setup.operator("bvr.prepare")
        row=layout.row(align=True)
        start = row.row()
        start.enabled = bool(instance and instance.prepared and instance.mode==mode and not live and not busy)
        start.operator("bvr.start")
        row.operator("bvr.command",text="Exit VR").command="EXIT"
        box = layout.box()
        box.label(text="VR Navigation")
        box.prop(settings,"navigation_enabled")
        box.prop(settings,"navigation_hand")
        box.prop(settings,"navigation_speed")
        box.prop(settings,"navigation_turn")
        box.label(text="Hold stick click: command menu")
        box.label(text="Turn-hand stick up: aim teleport; release: go")
        box.label(text="Grip: grab world. Navigation locks during capture.")
        box = layout.box()
        box.label(text="Check role correspondence for this session")
        box.prop(settings,"confirm_left")
        box.prop(settings,"confirm_right")
        if settings.mode == "MOCAP":
            box.prop(settings,"confirm_head")
            box.prop(settings,"confirm_waist")
            box.prop(settings,"confirm_left_foot")
            box.prop(settings,"confirm_right_foot")
            box.label(text="Body roles need Blender 5.3+ candidate")
        if settings.mode in ("CAMERA","PUPPET","MOCAP"):
            box.prop(settings,"manual_unknown")
        if settings.mode == "PUPPET":
            layout.prop(settings,"puppet_control")
            layout.operator("bvr.command",text="Select Puppet Control").command="SELECT_CONTROL"
            layout.operator("bvr.command",text="Use Reviewed Take as Reference").command="SET_REFERENCE"
        tools = layout.box()
        tools.enabled = bool(instance and instance.mode==mode)
        if mode=="STAGE":
            tools.label(text="Local mesh units / VR uses ray hit")
            tools.prop(settings,"face_index")
            tools.prop(settings,"face_distance")
            tools.prop(settings,"dab_radius")
            tools.prop(settings,"dab_strength")
            row = tools.row(align=True)
            row.enabled = not live
            row.operator("bvr.command",text="Preview extrusion").command="EXTRUDE"
            row.operator("bvr.command",text="Preview dab").command="DAB"
            tools.label(text="Draw cue in VR with trigger")
        elif mode=="KEYS":
            tools.prop(settings,"pose_offset")
            tools.label(text="Linear / frames 1 and 25 / muted NLA")
            row = tools.row(align=True)
            row.enabled = not live
            for cmd in ("POSE_A","POSE_B"):
                row.operator("bvr.command",text=cmd.replace("_"," ")).command=cmd
            if instance and instance.job:
                tools.label(text="Set: "+" ".join(x for x,p in zip(("A","B"),instance.job.poses) if p))
        else:
            for commands in (("CALIBRATE","REHEARSE","ARM"),("START","STOP","REVIEW"),("SNAP_POSE","DISCARD")):
                row = tools.row(align=True)
                for command in commands:
                    if command in workspace.commands(mode):
                        row.operator("bvr.command",text=command.replace("_"," ").title()).command=command
        row = tools.row(align=True)
        row.operator("bvr.command",text="Cancel").command="CANCEL"
        apply = row.row()
        apply.enabled = not live or mode=="STAGE"
        apply.operator("bvr.command",text="Apply").command="APPLY"
        row.operator("bvr.command",text="Undo").command="UNDO"
        if mode in ("STAGE","PUPPET"):
            row = tools.row(align=True)
            for command in ("PARK","RESUME","DISCARD"):
                row.operator("bvr.command",text=command.title()).command=command
        layout.operator("bvr.save")
        if instance:
            for text in (instance.status,instance.persistence.snapshot.status.value):
                layout.label(text=text[:70])
            if instance.last_native:
                for role,status in instance.last_native.role_status:
                    layout.label(text=role+": "+status)
            for value in (*instance.display.transform_values,*instance.display.capture_values):
                layout.label(text=value[:80])
            if instance.preview:
                p=instance.preview.position
                layout.label(text="Preview xyz: %.4f, %.4f, %.4f" % p)
        layout.label(text="Hold stick click + horizontal: menu; trigger: confirm.")
        layout.label(text="Staging grab applies on release.")
        layout.label(text="Shape previews need explicit Apply.")

# Explicit vector font, prepared outside drawing. 5x7 glyph pixels become cached triangles.
_FONT = {
"A":["01110","10001","10001","11111","10001","10001","10001"],
"B":["11110","10001","10001","11110","10001","10001","11110"],
"C":["01111","10000","10000","10000","10000","10000","01111"],
"D":["11110","10001","10001","10001","10001","10001","11110"],
"E":["11111","10000","10000","11110","10000","10000","11111"],
"F":["11111","10000","10000","11110","10000","10000","10000"],
"G":["01111","10000","10000","10111","10001","10001","01111"],
"H":["10001","10001","10001","11111","10001","10001","10001"],
"I":["11111","00100","00100","00100","00100","00100","11111"],
"J":["00111","00010","00010","00010","10010","10010","01100"],
"K":["10001","10010","10100","11000","10100","10010","10001"],
"L":["10000","10000","10000","10000","10000","10000","11111"],
"M":["10001","11011","10101","10101","10001","10001","10001"],
"N":["10001","11001","10101","10011","10001","10001","10001"],
"O":["01110","10001","10001","10001","10001","10001","01110"],
"P":["11110","10001","10001","11110","10000","10000","10000"],
"Q":["01110","10001","10001","10001","10101","10010","01101"],
"R":["11110","10001","10001","11110","10100","10010","10001"],
"S":["01111","10000","10000","01110","00001","00001","11110"],
"T":["11111","00100","00100","00100","00100","00100","00100"],
"U":["10001","10001","10001","10001","10001","10001","01110"],
"V":["10001","10001","10001","10001","10001","01010","00100"],
"W":["10001","10001","10001","10101","10101","10101","01010"],
"X":["10001","10001","01010","00100","01010","10001","10001"],
"Y":["10001","10001","01010","00100","00100","00100","00100"],
"Z":["11111","00001","00010","00100","01000","10000","11111"],
"0":["01110","10001","10011","10101","11001","10001","01110"],
"1":["00100","01100","00100","00100","00100","00100","01110"],
"2":["01110","10001","00001","00010","00100","01000","11111"],
"3":["11110","00001","00001","01110","00001","00001","11110"],
"4":["00010","00110","01010","10010","11111","00010","00010"],
"5":["11111","10000","10000","11110","00001","00001","11110"],
"6":["01110","10000","10000","11110","10001","10001","01110"],
"7":["11111","00001","00010","00100","01000","01000","01000"],
"8":["01110","10001","10001","01110","10001","10001","01110"],
"9":["01110","10001","10001","01111","00001","00001","01110"],
":":["00000","00100","00100","00000","00100","00100","00000"],
".":["00000","00000","00000","00000","00000","00100","00100"],
"-":["00000","00000","00000","11111","00000","00000","00000"],
"+":["00000","00100","00100","11111","00100","00100","00000"],
"/":["00001","00001","00010","00100","01000","10000","10000"],
" ":["00000"]*7}
def _text_vertices(text,pose,pixel):
    vertices=[]
    for column,char in enumerate(text.upper()[:64]):
        for y,row in enumerate(_FONT.get(char,_FONT[" "])):
            for x,bit in enumerate(row):
                if bit=="1":
                    x0=(column*6+x)*pixel;y0=-y*pixel
                    for point in ((x0,y0,0),(x0+pixel*.85,y0,0),(x0+pixel*.85,y0-pixel*.85,0),
                                  (x0,y0,0),(x0+pixel*.85,y0-pixel*.85,0),(x0,y0-pixel*.85,0)):
                        vertices.append(transform_point(pose,point))
    return vertices

class SpatialRenderer:
    def __init__(self):
        self.handler=None
        self.batches=()
        self.shader=None
        self.failure=None
        self.overlay=None
    def start(self):
        import gpu
        self.shader=gpu.shader.from_builtin("UNIFORM_COLOR")
        self.handler=bpy.types.SpaceView3D.draw_handler_add(self.draw,(),"XR","POST_VIEW")
    def update(self,display,units):
        from gpu_extras.batch import batch_for_shader
        batches=[]
        if display.viewer:
            scale=display.viewer_scale*units
            mode = display.information[0] if display.information else "STAGE"
            labels=("BVR / "+workspace.GROUPS.get(mode,"STAGE").replace("&","AND")+" / "+display.role,
                "CANCEL / STOP RECORDING - EITHER HAND",
                display.pending or display.operation,display.status,
                "HOLD STICK CLICK: MENU / GRIP: GRAB WORLD",
                *(role+": "+label for role,label in display.menu),
                display.persistence,"VALIDITY UNKNOWN / PHYSICAL SCALE UNQUALIFIED",
                *display.transform_values,*display.capture_values)
            for i,label in enumerate(labels[:20]):
                pose=compose(display.viewer,Pose((-.32*scale,(.08-i*.036)*scale,-.65*scale)))
                verts=_text_vertices(label,pose,.00155*scale)
                if verts:
                    batches.append((batch_for_shader(self.shader,"TRIS",{"pos":verts}),
                                    (0.9,0.95,1,0.95)))
        lines=[]
        if display.hand:
            start=display.hand.position
            end=transform_point(display.hand,(0,0,-3*units))
            lines.extend((start,end))
        for proxy in display.proxies:
            r=proxy.radius;c=proxy.center
            corners=[(c[0]+x*r,c[1]+y*r,c[2]+z*r) for x,y,z in
                     ((-1,-1,-1),(1,-1,-1),(1,1,-1),(-1,1,-1),(-1,-1,1),(1,-1,1),(1,1,1),(-1,1,1))]
            for a,b in ((0,1),(1,2),(2,3),(3,0),(4,5),(5,6),(6,7),(7,4),(0,4),(1,5),(2,6),(3,7)):
                lines.extend((corners[a],corners[b]))
        if lines:
            batches.append((batch_for_shader(self.shader,"LINES",{"pos":lines}),(0.25,0.6,1,0.5)))
        if display.author_lines:
            batches.append((batch_for_shader(self.shader,"LINES",{"pos":display.author_lines}),(1,.55,.12,1)))
        if display.navigation_lines:
            color=(.1,1,.3,1) if display.navigation_target else (1,.3,.1,1)
            batches.append((batch_for_shader(self.shader,"LINES",{"pos":display.navigation_lines}),color))
            if display.navigation_target:
                c=display.navigation_target;r=.15*units
                ring=[]
                for i in range(24):
                    for angle in (i*math.tau/24,(i+1)*math.tau/24):
                        ring.append((c[0]+r*math.cos(angle),c[1]+r*math.sin(angle),c[2]+.01*units))
                batches.append((batch_for_shader(self.shader,"LINES",{"pos":ring}),color))
        if display.preview:
            lines=[]
            for axis in range(3):
                point=[0,0,0];point[axis]=.2*units
                lines.extend((display.preview.position,transform_point(display.preview,point)))
            batches.append((batch_for_shader(self.shader,"LINES",{"pos":lines}),(0.1,1,0.4,1)))
        if display.camera_frustum:
            batches.append((batch_for_shader(self.shader,"LINES",{"pos":display.camera_frustum}),
                            (1.0,0.75,0.2,0.9)))
        if display.trajectory:
            batches.append((batch_for_shader(self.shader,"LINES",{"pos":display.trajectory}),
                            (0.9,0.4,1.0,0.85)))
        # Atomic tuple replacement: both eye callbacks consume the same cached batch set.
        self.batches=tuple(batches)
    def draw(self):
        import gpu
        old_blend=gpu.state.blend_get()
        old_depth=gpu.state.depth_test_get()
        try:
            gpu.state.blend_set("ALPHA")
            gpu.state.depth_test_set("NONE")
            self.shader.bind()
            for batch,color in self.batches:
                self.shader.uniform_float("color",color)
                batch.draw(self.shader)
            if self.overlay:
                matrix,overlay=self.overlay
                with gpu.matrix.push_pop():
                    gpu.matrix.multiply_matrix(matrix)
                    for batch,color in overlay:
                        self.shader.uniform_float("color",color)
                        batch.draw(self.shader)
        except Exception as exc:
            self.failure=repr(exc)[:160]
        finally:
            gpu.state.blend_set(old_blend)
            gpu.state.depth_test_set(old_depth)
    def stop(self):
        if self.handler is not None:
            bpy.types.SpaceView3D.draw_handler_remove(self.handler,"XR")
            self.handler=None
        self.overlay=None
        self.batches=()
        self.shader=None

@persistent
def _load_pre(_):
    app.shutdown()
    if _ACTIVE_MODAL:
        _ACTIVE_MODAL.cleanup()
@persistent
def _undo_redo(_):
    instance=app.get()
    if instance:
        if instance.studio:
            instance.studio.after_undo(bpy.context)
            return
        instance.invalidate("Undo/redo changed source")
        instance._refresh_pending=True
@persistent
def _depsgraph_update(scene,depsgraph):
    instance=app.get()
    if not instance or instance._own_write or not instance.object_refs:
        return
    ids=set()
    for obj in instance.object_refs.values():
        try:
            ids.add(int(obj.session_uid))
            if obj.data:
                ids.add(int(obj.data.session_uid))
        except ReferenceError:
            instance._source_changed_pending=True
            return
    for index,update in enumerate(depsgraph.updates):
        if index >= 256:
            instance._source_changed_pending=True
            break
        original=update.id.original
        if int(original.session_uid) in ids:
            instance._source_changed_pending=True
            break

@persistent
def _save_pre(_):
    global _SAVE_TICKET
    instance=app.get()
    if instance and not instance.immersive and bpy.data.filepath:
        instance.observe_source_changes()
        if _SAVE_TICKET is not None:
            instance.persistence.finish_save(_SAVE_TICKET,False,True)
            _SAVE_TICKET=None
        _SAVE_TICKET=instance.persistence.begin_save(bpy.data.filepath)
@persistent
def _save_post(_):
    global _SAVE_TICKET
    instance=app.get()
    if instance and _SAVE_TICKET:
        ticket=_SAVE_TICKET
        def confirm():
            global _SAVE_TICKET
            if app.get() is instance:
                instance.persistence.finish_save(ticket,bool(bpy.data.filepath),bpy.data.is_dirty)
            if _SAVE_TICKET == ticket:
                _SAVE_TICKET=None
            return None
        bpy.app.timers.register(confirm,first_interval=.1)

@persistent
def _save_fail(_):
    global _SAVE_TICKET
    instance=app.get()
    if instance and _SAVE_TICKET:
        instance.persistence.finish_save(_SAVE_TICKET,False,True)
    _SAVE_TICKET=None

_CLASSES=(BVR_Settings,BVR_OT_studio_commit,BVR_OT_lantern,BVR_OT_author,BVR_OT_prepare,BVR_OT_start,BVR_OT_command,BVR_OT_fixture,BVR_OT_save,BVR_PT_main)
_HANDLERS=((bpy.app.handlers.load_pre,_load_pre),(bpy.app.handlers.undo_post,_undo_redo),
           (bpy.app.handlers.redo_post,_undo_redo),(bpy.app.handlers.depsgraph_update_post,_depsgraph_update),(bpy.app.handlers.save_pre,_save_pre),
           (bpy.app.handlers.save_post,_save_post),(bpy.app.handlers.save_post_fail,_save_fail))
def register():
    global _DESKTOP_HANDLER
    completed=[]
    try:
        for cls in _CLASSES:
            bpy.utils.register_class(cls)
            completed.append(cls)
        bpy.types.Scene.bvr_workspatial=PointerProperty(type=BVR_Settings)
        bpy.types.VIEW3D_MT_add.append(_add_studio)
        bpy.types.WindowManager.bvr_studio_recovery=StringProperty(subtype="FILE_PATH",options={"SKIP_SAVE"})
        for collection,callback in _HANDLERS:
            if callback not in collection:
                collection.append(callback)
        if not bpy.app.background:
            _DESKTOP_HANDLER = bpy.types.SpaceView3D.draw_handler_add(_desktop_preview,(),"WINDOW","POST_VIEW")
    except Exception:
        for collection,callback in _HANDLERS:
            if callback in collection:
                collection.remove(callback)
        if hasattr(bpy.types.Scene,"bvr_workspatial"):
            del bpy.types.Scene.bvr_workspatial
        if hasattr(bpy.types.WindowManager,"bvr_studio_recovery"):
            del bpy.types.WindowManager.bvr_studio_recovery
        bpy.types.VIEW3D_MT_add.remove(_add_studio)
        for cls in reversed(completed):
            bpy.utils.unregister_class(cls)
        raise
def unregister():
    global _DESKTOP_HANDLER, _DESKTOP_CACHE
    if _DESKTOP_HANDLER is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_DESKTOP_HANDLER,"WINDOW")
        _DESKTOP_HANDLER = None
    _DESKTOP_CACHE = None
    if _ACTIVE_MODAL:
        _ACTIVE_MODAL.cleanup()
    for collection,callback in _HANDLERS:
        if callback in collection:
            collection.remove(callback)
    if hasattr(bpy.types.Scene,"bvr_workspatial"):
        del bpy.types.Scene.bvr_workspatial
    if hasattr(bpy.types.WindowManager,"bvr_studio_recovery"):
        del bpy.types.WindowManager.bvr_studio_recovery
    bpy.types.VIEW3D_MT_add.remove(_add_studio)
    for cls in reversed(_CLASSES):
        if getattr(cls,"is_registered",False):
            bpy.utils.unregister_class(cls)
