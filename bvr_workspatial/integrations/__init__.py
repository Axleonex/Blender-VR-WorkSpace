"""Optional integrations, registered once per Extended installation."""
from .manager import ADAPTERS, BY_KEY, issue, owner_issue

_registered = []
_running = False
_vendor_error = ""


def check_xr_owner(context):
    # Enabled add-ons belong to global Blender preferences, independent of the modal window.
    import bpy
    conflict = owner_issue(bpy.context.preferences.addons.keys())
    if conflict:
        raise RuntimeError(conflict)


def availability(context, adapter):
    import bpy
    from .. import app, workspace
    settings = context.window_manager.bvr_integrations
    instance = app.get()
    busy = ""
    if _running:
        busy = "Integration in progress"
    elif context.mode != "OBJECT":
        busy = "Switch to Object Mode"
    elif (instance and instance.xr) or bpy.types.XrSessionState.is_running(bpy.context):
        busy = "Exit VR first"
    elif instance:
        busy = workspace.busy_reason(instance)
        if instance.parked.preview:
            busy = "Resume or discard the parked edit"
    importer = False
    if adapter.key == "bvh":
        try:
            props = bpy.ops.import_anim.bvh.get_rna_type().properties.keys()
            importer = "io_anim_bvh" in context.preferences.addons and all(
                k in props for k in ("target","use_fps_scale","update_scene_fps","update_scene_duration"))
        except (AttributeError, KeyError, RuntimeError):
            pass
    return issue(adapter, version=bpy.app.version, core_only=settings.core_only,
                 enabled=getattr(settings,adapter.key), busy=busy, modules=context.preferences.addons.keys(),
                 importer=importer, target=getattr(context.active_object,"type",""),vendor_error=_vendor_error)


def _menu(self, context):
    self.layout.menu("BVR_MT_integrations")


def register():
    import bpy
    from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, PointerProperty, StringProperty
    global _vendor_error
    _vendor_error = ""
    try:
        from . import vendor
        for name in ("flatten_project","circle_3d_to_2d","circle_calculate_min_fit",
                     "circle_project_regular","simplify_RDP"):
            if not callable(getattr(vendor,name)):
                raise ValueError(name)
    except Exception as exc:
        _vendor_error = "Reinstall Extended - " + str(exc)

    class BVR_Integrations(bpy.types.PropertyGroup):
        core_only: BoolProperty(name="Core only", default=True, options={"SKIP_SAVE"},
            description="Pause all integrations and retain native Blender VR WorkSpace tools")
        last_output: StringProperty(options={"SKIP_SAVE"})

    for spec in ADAPTERS:
        BVR_Integrations.__annotations__[spec.key] = BoolProperty(
            name=spec.name, description=spec.description, default=False, options={"SKIP_SAVE"})

    class BVR_OT_integrate(bpy.types.Operator):
        bl_idname = "bvr.integrate"
        bl_label = "Run Blender VR WorkSpace Integration"
        bl_options = {"REGISTER","UNDO"}
        tool: EnumProperty(items=[(s.key,s.name,s.description) for s in ADAPTERS],
                           options={"HIDDEN","SKIP_SAVE"})
        face: IntProperty(name="Face index", description="Use -1 for the last active face or face 0",
                          min=-1,default=-1)
        strength: FloatProperty(name="Strength",min=.01,max=1,default=.8)
        radius: FloatProperty(name="Patch radius",description="Radius in mesh local units",
                              min=.001,max=100,default=3)
        tolerance: FloatProperty(name="Tolerance",description="Maximum deviation in scene units",
                                 min=.00001,max=1,default=.01, precision=5)
        scale: FloatProperty(name="BVH scale",min=.0001,max=100,default=1)
        filepath: StringProperty(subtype="FILE_PATH",options={"HIDDEN","SKIP_SAVE"})
        filter_glob: StringProperty(default="*.bvh",options={"HIDDEN"})

        @classmethod
        def description(cls,context,properties):
            return BY_KEY[properties.tool].description

        def draw(self,context):
            fields = {"circle":("face","strength"),"flatten":("face","strength","radius"),
                      "cue":("tolerance",),"bvh":("scale",)}
            for field in fields.get(self.tool,()):
                self.layout.prop(self,field)

        def invoke(self,context,event):
            if self.tool == "bvh":
                context.window_manager.fileselect_add(self)
                return {"RUNNING_MODAL"}
            return self.execute(context)

        def execute(self,context):
            global _running
            problem = availability(context,BY_KEY[self.tool])
            if problem:
                self.report({"WARNING"},problem)
                return {"CANCELLED"}
            _running = True
            try:
                from . import actions
                name = actions.execute(context,self.tool,self)
                context.window_manager.bvr_integrations.last_output = name
                self.report({"INFO"},"Created " + name)
                return {"FINISHED"}
            except Exception as exc:
                self.report({"WARNING"},str(exc))
                return {"CANCELLED"}
            finally:
                _running = False

    class BVR_MT_integrations(bpy.types.Menu):
        bl_idname = "BVR_MT_integrations"
        bl_label = "Blender VR WorkSpace Integrations"
        def draw(self,context):
            layout = self.layout
            layout.operator_context = "INVOKE_DEFAULT"
            for spec in ADAPTERS:
                row = layout.row()
                row.enabled = not availability(context,spec)
                row.operator("bvr.integrate",text=spec.name).tool = spec.key
            layout.label(text="Setup in Sidebar > Blender VR WorkSpace")

    class BVR_PT_integrations(bpy.types.Panel):
        bl_idname = "BVR_PT_integrations"
        bl_label = "Integration Manager"
        bl_category = "Blender VR WorkSpace"
        bl_space_type = "VIEW_3D"
        bl_region_type = "UI"
        def draw(self,context):
            layout = self.layout
            cfg = context.window_manager.bvr_integrations
            layout.prop(cfg,"core_only")
            conflict = owner_issue(context.preferences.addons.keys())
            if conflict:
                layout.label(text=conflict,icon="ERROR")
            if cfg.core_only:
                layout.label(text="Turn off Core only to choose tools")
                return
            layout.label(text="Desktop tools • session settings")
            for spec in ADAPTERS:
                box = layout.box()
                box.prop(cfg,spec.key)
                if not getattr(cfg,spec.key):
                    continue
                problem = availability(context,spec)
                if problem:
                    box.label(text=problem,icon="INFO")
                else:
                    box.operator_context = "INVOKE_DEFAULT"
                    box.operator("bvr.integrate",text=spec.name,icon="ADD").tool = spec.key
            if cfg.last_output:
                layout.label(text="Last created • " + cfg.last_output)

    try:
        for cls in (BVR_Integrations,BVR_OT_integrate,BVR_MT_integrations,BVR_PT_integrations):
            bpy.utils.register_class(cls)
            _registered.append(cls)
        bpy.types.WindowManager.bvr_integrations = PointerProperty(type=BVR_Integrations,options={"SKIP_SAVE"})
        bpy.types.VIEW3D_MT_object.append(_menu)
    except Exception:
        unregister()
        raise


def unregister():
    import bpy
    bpy.types.VIEW3D_MT_object.remove(_menu)
    if hasattr(bpy.types.WindowManager,"bvr_integrations"):
        for wm in bpy.data.window_managers:
            wm.property_unset("bvr_integrations")
        del bpy.types.WindowManager.bvr_integrations
    while _registered:
        bpy.utils.unregister_class(_registered.pop())
