"""Disposable read-only XR probe. Register explicitly in a fresh factory-startup UI.

No action maps are replaced, no session is started/stopped, and no source scene
object is written. Candidate slot numbers must be physically identified.
"""
import collections
import json
import time
import bpy

MAX_SAMPLES = 256
PROBE_INTERVAL = 0.1  # Diagnostic cadence, not a latency or frame-rate guarantee.
RNA_NAMES = ("XrSessionState", "XrSessionSettings", "XrActionMap",
             "XrActionMapItem", "XrActionMapBinding", "Action", "ActionSlot",
             "ActionLayer", "ActionKeyframeStrip", "ActionChannelbag")
_live = None


def inventory():
    result = {"blender_version": bpy.app.version_string,
              "build_hash": bpy.app.build_hash.decode(),
              "background": bpy.app.background,
              "physical_gates": "UNVERIFIED", "rna": {}}
    for name in RNA_NAMES:
        cls = getattr(bpy.types, name, None)
        if cls is None:
            continue
        result["rna"][name] = {
            "properties": list(cls.bl_rna.properties.keys()),
            "functions": {
                f.identifier: [
                    {"name": p.identifier, "type": p.type,
                     "required": p.is_required, "output": p.is_output,
                     "description": p.description}
                    for p in f.parameters]
                for f in cls.bl_rna.functions}}
    result["draw_handler_doc"] = bpy.types.SpaceView3D.draw_handler_add.__doc__
    return result


class Probe:
    def __init__(self):
        self.samples = collections.deque(maxlen=MAX_SAMPLES)
        self.draw_costs_ns = collections.deque(maxlen=MAX_SAMPLES)
        self.enabled = False
        self.handler = None
        self.timer = None
        self.window_manager = None
        self.previous_overlay = None
        self.shader = None
        self.batch = None
        self.active_identity = None
        self.session_generation = 0
        self.errors = collections.deque(maxlen=16)

    def start(self, context):
        if self.enabled:
            return
        if bpy.app.background or context.window is None:
            raise RuntimeError("XR observation needs foreground Blender")
        wm = context.window_manager
        settings = wm.xr_session_settings
        if settings is None:
            raise RuntimeError("XR settings unavailable")
        if self.timer is not None or self.handler is not None:
            raise RuntimeError("Unreleased probe resources; stop again before restart")
        self.previous_overlay = settings.show_custom_overlays
        self.window_manager = wm
        try:
            import gpu
            from gpu_extras.batch import batch_for_shader
            self.shader = gpu.shader.from_builtin("UNIFORM_COLOR")
            # Prepared fixed scene marker; no proxy building in the draw callback.
            self.batch = batch_for_shader(self.shader, "LINES", {"pos": (
                (0.8, 0, 0), (1.2, 0, 0), (1, -0.2, 0), (1, 0.2, 0),
                (1, 0, -0.2), (1, 0, 0.2))})
            self.handler = bpy.types.SpaceView3D.draw_handler_add(
                self.draw, (), "XR", "POST_VIEW")
            settings.show_custom_overlays = True
            self.timer = wm.event_timer_add(PROBE_INTERVAL, window=context.window)
            self.enabled = True
        except Exception:
            self.stop()
            raise

    def draw(self):
        if not self.enabled:
            return
        started = time.perf_counter_ns()
        try:
            # Blender owns current XR eye matrices; this is a candidate requiring
            # human both-eye verification. No viewport WINDOW substitution.
            self.shader.bind()
            self.shader.uniform_float("color", (0.1, 1.0, 0.2, 1.0))
            self.batch.draw(self.shader)
        except Exception as exc:
            self.errors.append(type(exc).__name__ + ": " + str(exc))
        finally:
            self.draw_costs_ns.append(time.perf_counter_ns() - started)

    def observe(self, context):
        if not self.enabled:
            return
        state = context.window_manager.xr_session_state
        running = bool(state and state.is_running(context))
        identity = (running, state.active_actionmap if state else None)
        if identity != self.active_identity:
            self.session_generation += 1
            self.active_identity = identity
        sample = {"observation_ns": time.monotonic_ns(), "running": running,
                  "generation": self.session_generation, "validity": "UNKNOWN",
                  "hardware_sample_ns": None, "slots": [], "actions": []}
        if running:
            sample["viewer"] = {"location": tuple(state.viewer_pose_location),
                                "rotation": tuple(state.viewer_pose_rotation),
                                "viewer_scale": state.viewer_scale}
            for index in range(2):
                # NOT a verified left/right assignment or stable physical ID.
                sample["slots"].append({
                    "candidate_slot": index, "physical_role": "UNVERIFIED",
                    "location": tuple(state.controller_grip_location_get(context, index)),
                    "rotation": tuple(state.controller_grip_rotation_get(context, index)),
                    "validity": "UNKNOWN"})
            maps = tuple(state.actionmaps)
            # Bounded read-only observations of current map, never take ownership.
            idx = state.active_actionmap
            if 0 <= idx < len(maps):
                actionmap = maps[idx]
                for item in tuple(actionmap.actionmap_items)[:32]:
                    if item.type == "POSE":
                        continue
                    for user_path in tuple(item.user_paths)[:2]:
                        sample["actions"].append({
                            "set": actionmap.name, "action": item.name,
                            "path": user_path.path,
                            "value": tuple(state.action_state_get(
                                context, actionmap.name, item.name, user_path.path))})
        self.samples.append(sample)

    def stop(self):
        self.enabled = False
        wm = self.window_manager
        if self.timer is not None:
            try:
                wm.event_timer_remove(self.timer)
                self.timer = None
            except Exception as exc:
                self.errors.append("Timer cleanup: " + str(exc))
        if self.handler is not None:
            try:
                bpy.types.SpaceView3D.draw_handler_remove(self.handler, "XR")
                self.handler = None
            except Exception as exc:
                self.errors.append("Draw cleanup: " + str(exc))
        if wm is not None and self.previous_overlay is not None:
            try:
                # Respect a user change away from the probe's enabled value.
                if wm.xr_session_settings.show_custom_overlays:
                    wm.xr_session_settings.show_custom_overlays = self.previous_overlay
                self.previous_overlay = None
            except Exception as exc:
                self.errors.append("Overlay cleanup: " + str(exc))
        self.shader = self.batch = None
        return self.timer is None and self.handler is None and self.previous_overlay is None

    def report(self):
        return {"inventory": inventory(), "samples": list(self.samples),
                "draw_costs_ns": list(self.draw_costs_ns), "errors": list(self.errors),
                "physical_gates": "UNVERIFIED",
                "note": "A callback count does not prove visibility in both eyes."}


class BVRPROBE_OT_start(bpy.types.Operator):
    bl_idname = "bvr_probe.start"
    bl_label = "Start BVR Read-only XR Probe"

    def execute(self, context):
        global _live
        if _live is not None and (
                _live.enabled or _live.timer is not None or _live.handler is not None):
            self.report({"WARNING"}, "Probe running or cleanup pending; stop first")
            return {"CANCELLED"}
        _live = Probe()
        try:
            _live.start(context)
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        if _live is None or not _live.enabled:
            return {"FINISHED"}
        if event.type == "TIMER" and event.timer == _live.timer:
            try:
                _live.observe(context)
            except Exception as exc:
                _live.errors.append(type(exc).__name__ + ": " + str(exc))
                _live.stop()
                return {"CANCELLED"}
        return {"PASS_THROUGH"}


class BVRPROBE_OT_stop(bpy.types.Operator):
    bl_idname = "bvr_probe.stop"
    bl_label = "Stop BVR Read-only XR Probe"

    def execute(self, context):
        if _live is not None:
            _live.stop()
        return {"FINISHED"}


class BVRPROBE_PT_panel(bpy.types.Panel):
    bl_label = "Blender VR WorkSpace Capability Probe"
    bl_idname = "BVRPROBE_PT_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "BVR Probe"

    def draw(self, context):
        self.layout.label(text="Read-only; physical gates UNVERIFIED")
        self.layout.label(text="Enabled" if _live and _live.enabled else "Stopped")
        self.layout.operator("bvr_probe.start")
        self.layout.operator("bvr_probe.stop")


_CLASSES = (BVRPROBE_OT_start, BVRPROBE_OT_stop, BVRPROBE_PT_panel)


def register():
    if any(getattr(bpy.types, cls.__name__, None) for cls in _CLASSES):
        raise RuntimeError("Probe already registered; unregister the existing instance")
    done = []
    try:
        for cls in _CLASSES:
            bpy.utils.register_class(cls)
            done.append(cls)
    except Exception:
        for cls in reversed(done):
            bpy.utils.unregister_class(cls)
        raise


def unregister():
    if _live is not None:
        _live.stop()
    for cls in reversed(_CLASSES):
        if getattr(bpy.types, cls.__name__, None):
            bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    if bpy.app.background:
        print("BVR_PROBE_INVENTORY " + json.dumps(inventory(), sort_keys=True))
    else:
        register()
