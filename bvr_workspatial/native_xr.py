"""Blender-owned XR action coordinator, with honest native observability limits.

No object, rig, animation or scene writes. Blender owns the sole OpenXR session.
Action bindings are independent implementations of public RNA/profile paths.
Native pose validity, physical device IDs and hardware sample times are UNKNOWN.
"""
from dataclasses import dataclass, replace
from math import isfinite
from time import monotonic_ns
from uuid import uuid4

from .coordinates import Pose
from .navigation import NavInput
from .xr_adapter import EdgeNormalizer, SemanticEvent, CANDIDATE_PROFILES, COMMANDS

HAND_PATHS = (("LEFT", "/user/hand/left"), ("RIGHT", "/user/hand/right"))
BODY_PATHS = tuple((role, "/user/vive_tracker_htcx/role/" + role)
                  for role in ("waist", "left_foot", "right_foot"))
TRACKER_PROFILE = "/interaction_profiles/htc/vive_tracker_htcx"
_ACTIVE_OWNER = None

@dataclass(frozen=True)
class MenuEntry:
    command: str
    label: str
    axis: int | None = None
    direction: int | None = None
    rotation: bool = False
    step_index: int | None = None

    def __post_init__(self):
        if self.command not in COMMANDS or not isinstance(self.label,str) or not self.label:
            raise ValueError("Named semantic menu entry required")
        if self.axis is not None and self.axis not in (0,1,2):
            raise ValueError("Unknown nudge axis")
        if self.direction is not None and self.direction not in (-1,1):
            raise ValueError("Unknown nudge direction")
        if type(self.rotation) is not bool or self.step_index not in (None,0,1,2):
            raise ValueError("Invalid rotation/step metadata")

def _menu():
    entries = [MenuEntry(c, label) for c,label in (
        ("SELECT","Select / Grab"),("PLACE","Place"),("AIM","Aim camera"),
        ("FREE_GRAB","Free Grab"),("PRECISION","Precision"))]
    for rotation in (False,True):
        for axis,label in enumerate("XYZ"):
            for direction in (-1,1):
                entries.append(MenuEntry("NUDGE",("Rotate " if rotation else "Move ")+
                                         label+(" -" if direction<0 else " +"),
                                         axis,direction,rotation))
    for step,label in enumerate(("Small step","Medium step","Large step")):
        entries.append(MenuEntry("PRECISION",label,step_index=step))
    entries.extend(MenuEntry(c,label) for c,label in (
        ("APPLY","Apply"),("CANCEL","Cancel"),("UNDO","Undo"),("PARK","Park preview"),
        ("RESUME","Resume preview"),("DISCARD","Discard preview / take"),("EXIT","Exit VR"),
        ("CALIBRATE","Calibrate"),("REHEARSE","Rehearse"),("ARM","Arm recording"),
        ("START","Start recording"),("STOP","Stop recording"),("REVIEW","Review take"),
        ("SNAP_POSE","Snap Pose"),("EXTRUDE","Extrude face"),("DAB","Sculpt dab"),
        ("CUE","Draw cue"),("POSE_A","Pose A 01"),("POSE_B","Pose B 25"),
        ("SHAPE","Shape and Dress"),("FRAME","Frame camera"),("KEYS","Animate poses"),
        ("ACT","Rehearse puppet"),("BODY","Capture body")))
    return tuple(entries)

MENU_ENTRIES = _menu()

@dataclass(frozen=True)
class NativeSnapshot:
    session: str
    generation: int
    timestamp_ns: int
    poses: tuple
    events: tuple
    running: bool
    reason: str
    menu_indices: tuple
    menus: tuple
    role_status: tuple
    validity: str = "UNKNOWN"
    physical_identity: str = "UNKNOWN"
    hardware_time_ns: int | None = None
    reference_frame: str = "BLENDER_XR_COORDINATES_UNQUALIFIED"
    navigation: NavInput = NavInput()
    aims: tuple = ()

    def __post_init__(self):
        if (not isinstance(self.session,str) or not self.session or type(self.generation) is not int
                or self.generation<0 or type(self.timestamp_ns) is not int or self.timestamp_ns<0
                or type(self.running) is not bool or not isinstance(self.reason,str)):
            raise ValueError("Immutable native snapshot identity/status required")
        if not isinstance(self.navigation,NavInput) or len(self.aims)>2 or any(
                role not in ("LEFT","RIGHT") or not isinstance(pose,Pose) for role,pose in self.aims):
            raise ValueError("Typed navigation input and bounded aim observations required")
        poses=tuple(tuple(row) for row in self.poses)
        events=tuple(self.events)
        statuses=tuple(tuple(row) for row in self.role_status)
        indices=tuple(tuple(row) for row in self.menu_indices)
        menus=tuple(tuple(row) for row in self.menus)
        roles={"head","left_hand","right_hand","waist","left_foot","right_foot"}
        if (len(poses)>6 or len({r for r,_ in poses})!=len(poses)
                or any(r not in roles or not isinstance(p,Pose) for r,p in poses)):
            raise ValueError("Bounded typed native role poses required")
        if len(events)>2*len(COMMANDS) or any(not isinstance(e,SemanticEvent)
            or (e.session,e.generation,e.observation_ns)!=(self.session,self.generation,self.timestamp_ns)
            or e.role not in ("LEFT","RIGHT") or e.command not in COMMANDS or e.edge not in ("PRESS","RELEASE")
            or type(e.event_id) is not tuple or len(e.event_id)!=3
            or e.event_id[:2]!=(self.session,self.generation)
            or type(e.event_id[2]) is not int or e.event_id[2]<1 for e in events):
            raise ValueError("Bounded same-update semantic events required")
        if len(statuses)>6 or any(r not in roles or not isinstance(v,str) for r,v in statuses):
            raise ValueError("Bounded immutable role status required")
        if ({r for r,_ in indices}!={"LEFT","RIGHT"} or len(indices)!=2
                or any(type(i) is not int or not 0<=i<len(MENU_ENTRIES) for _,i in indices)
                or len(menus)!=2 or {r for r,_ in menus}!={"LEFT","RIGHT"}
                or any(not isinstance(e,MenuEntry) or e!=MENU_ENTRIES[dict(indices)[r]] for r,e in menus)):
            raise ValueError("Both immutable controller menu selections required")
        if self.validity!="UNKNOWN" or self.physical_identity!="UNKNOWN" or self.hardware_time_ns is not None:
            raise ValueError("Inspected native RNA cannot claim per-device validity/physical ID/hardware time")
        for name,value in (("poses",poses),("events",events),("role_status",statuses),
                           ("menu_indices",indices),("menus",menus)):
            object.__setattr__(self,name,value)

    def get_pose(self, role):
        return next((pose for name,pose in self.poses if name==role),None)

    def menu_entry(self,role):
        return next((entry for name,entry in self.menus if name==role),None)

class NativeXR:
    def __init__(self, context, callback=None, *, profile=CANDIDATE_PROFILES[0],
                 bpy_module=None, clock=monotonic_ns):
        if profile not in CANDIDATE_PROFILES or (callback is not None and not callable(callback)):
            raise ValueError("Candidate interaction profile/callback required")
        self.context,self.callback,self.profile = context,callback,profile
        self._bpy,self._clock = bpy_module,clock
        self.session = uuid4().hex
        self.generation = 0
        self._indices = {"LEFT":0,"RIGHT":0}
        self._palette = tuple(range(len(MENU_ENTRIES)))
        self.studio_buttons = {}
        self._trigger_down = {}
        self._normalizer = EdgeNormalizer()
        self._normalizer.reset(self.session,self.generation,self.profile)
        self._navigation = {}
        self._owned_map = None
        self._owned_state = None
        self._map_name = "bvr_workspatial_"+self.session[:12]
        self._pre_handler = self._initialize_actions
        self._handler_added = False
        self._owns_session = False
        self._starting = False
        self._initialized = False
        self._failure = None
        self._last_timestamp = -1
        self.body_roles_enabled = False
        self.navigation_locked = False
        self.navigation_primary = "RIGHT"
        self.snapshot = self._snapshot(False,"Idle")

    def _module(self):
        if self._bpy is None:
            import bpy
            self._bpy = bpy
        return self._bpy

    def _state(self):
        return getattr(self.context.window_manager,"xr_session_state",None)

    def _is_running(self):
        state = self._state()
        return bool(state and state.is_running(self.context))

    def _active_name(self,state):
        if state is None:
            return None
        index = getattr(state,"active_actionmap",-1)
        maps = state.actionmaps
        if type(index) is int and 0 <= index < len(maps):
            return maps[index].name
        return None

    def _snapshot(self,running,reason,poses=(),events=(),statuses=(),timestamp_ns=None,navigation=NavInput(),aims=()):
        now = self._clock() if timestamp_ns is None else timestamp_ns
        if type(now) is not int or now < 0:
            raise ValueError("Monotonic integer host timestamp required")
        # Duplicate caller clock readings cannot produce repeated semantic events.
        if now < self._last_timestamp:
            raise ValueError("Host clock regressed")
        self._last_timestamp = now
        return NativeSnapshot(self.session,self.generation,now,tuple(poses),tuple(events),
            bool(running),str(reason)[:512],tuple(self._indices.items()),
            tuple((r,MENU_ENTRIES[i]) for r,i in self._indices.items()),tuple(statuses),
            navigation=navigation,aims=tuple(aims))

    def _invalidate(self):
        self.generation += 1
        self._normalizer.reset(self.session,self.generation,self.profile)
        self._navigation.clear()

    def reset_input(self):
        # Reject held controls across a recenter, preserving the serial watermark.
        self._normalizer.held.clear()
        self._normalizer.released.clear()
        self._navigation.clear()
        self._trigger_down.clear()

    def configure_profile(self,profile):
        if self._owns_session or self._starting:
            raise ValueError("Profile changes require an out-of-session transition")
        if profile not in CANDIDATE_PROFILES:
            raise ValueError("Unsupported candidate interaction profile")
        if profile != self.profile:
            self.profile = profile
            self._invalidate()

    def configure_body_trackers(self,enabled):
        if self._owns_session or self._starting:
            raise ValueError("Body-role changes require an out-of-session transition")
        if type(enabled) is not bool:
            raise ValueError("Explicit boolean body-role configuration required")
        if enabled and tuple(self._module().app.version)<(5,3,0):
            raise ValueError("Native Vive body-role path requires Blender 5.3+")
        if enabled != self.body_roles_enabled:
            self.body_roles_enabled = enabled
            self._invalidate()

    def set_palette(self,mode):
        from .workspace import commands
        allowed = commands(mode)
        # Anchor the two recovery controls together at the wrap boundary.
        order = ["SELECT","EXTRUDE","DAB","CUE","APPLY","POSE_A","POSE_B",
                 "CALIBRATE","REHEARSE","ARM","START","REVIEW","SNAP_POSE",
                 "SHAPE","FRAME","KEYS","ACT","BODY"]
        ids = [i for i,e in enumerate(MENU_ENTRIES) if e.command in allowed]
        def position(i):
            name = MENU_ENTRIES[i].command
            if name in order:
                return order.index(name)
            return {"CANCEL":101,"STOP":100}.get(name,50)
        self._palette = tuple(sorted(ids,key=position))
        for role in self._indices:
            self._indices[role] = self._palette[0]

    def select_menu(self,role,index):
        if role not in self._indices or type(index) is not int or not 0<=index<len(MENU_ENTRIES):
            raise ValueError("Known controller role/menu index required")
        self._indices[role] = index
        return MENU_ENTRIES[index]

    def select_command(self,role,command):
        for index,entry in enumerate(MENU_ENTRIES):
            if entry.command==command:
                return self.select_menu(role,index)
        raise ValueError("Unknown semantic command")

    def start(self):
        global _ACTIVE_OWNER
        if self._owns_session or self._starting:
            return self.snapshot
        if self._owned_map is not None or self._handler_added:
            self.snapshot=self._snapshot(False,"Owned resource cleanup pending; retry stop before start")
            return self.snapshot
        bpy = self._module()
        if tuple(bpy.app.version)<(5,2,0):
            self.snapshot = self._snapshot(False,"Blender 5.2+ required")
            return self.snapshot
        if bpy.app.background:
            self.snapshot = self._snapshot(False,"Native XR requires a foreground Blender window")
            return self.snapshot
        if _ACTIVE_OWNER is not None and _ACTIVE_OWNER is not self:
            self.snapshot = self._snapshot(False,"Another BVR coordinator owns the native session")
            return self.snapshot
        if self._is_running():
            self.snapshot = self._snapshot(False,"Existing native XR session/action ownership conflict")
            return self.snapshot
        self.session = uuid4().hex
        self._map_name = "bvr_workspatial_"+self.session[:12]
        self._invalidate()
        self._failure = None
        self._initialized = False
        _ACTIVE_OWNER = self
        self._starting = True
        self._owns_session = True
        try:
            bpy.app.handlers.xr_session_start_pre.append(self._pre_handler)
            self._handler_added = True
            result = bpy.ops.wm.xr_session_toggle()
            if "CANCELLED" in result:
                raise RuntimeError("Blender cancelled native XR startup")
            if self._failure:
                raise RuntimeError(self._failure)
            self.snapshot = self._snapshot(False,"Starting native XR")
            return self.poll()
        except Exception as error:
            reason = str(error)
            self.stop()
            self.snapshot = self._snapshot(False,"Startup failed: "+reason)
            return self.snapshot

    def _bind(self,state,amap,item,name,users,components,profile,declared_users):
        if len(users)!=len(components):
            raise ValueError("Binding user/component paths must correspond")
        # action_create freezes the full subaction-path set in the native action.
        # action_binding_create reads the temporary profile-specific RNA paths.
        while len(item.user_paths):
            item.user_paths.remove(item.user_paths[0])
        for user in users:
            item.user_paths.new(user)
        try:
            binding = item.bindings.new(name,False)
            binding.profile = profile
            for component in components:
                binding.component_paths.new(component)
            if item.type=="FLOAT":
                binding.threshold = 0.5
            if not state.action_binding_create(self.context,amap,item,binding):
                raise RuntimeError("Runtime rejected profile binding: "+name)
        finally:
            while len(item.user_paths):
                item.user_paths.remove(item.user_paths[0])
            for user in declared_users:
                item.user_paths.new(user)

    def _new_action(self,state,amap,name,kind,users,components,profile,binding_users=None):
        item = amap.actionmap_items.new(name,False)
        item.type = kind
        for user in users:
            item.user_paths.new(user)
        if kind=="POSE":
            item.pose_is_controller_grip = name=="grip"
            item.pose_is_controller_aim = name=="aim"
        if not state.action_create(self.context,amap,item):
            raise RuntimeError("Native action creation failed: "+name)
        self._bind(state,amap,item,name+"_binding",binding_users or users,
                   components,profile,users)
        return item

    def _initialize_actions(self,*unused):
        try:
            state = self._state()
            if state is None:
                raise RuntimeError("Blender native XR state unavailable")
            active = self._active_name(state)
            if active and active != self._map_name:
                raise RuntimeError("Other action set is active: "+active)
            if len(state.actionmaps)>16:
                raise RuntimeError("Action-map capacity exceeded; remove external conflicts")
            amap = state.actionmaps.new(state,self._map_name,False)
            self._owned_map,self._owned_state = amap,state
            if not state.action_set_create(self.context,amap):
                raise RuntimeError("Native action set creation failed")
            users = tuple(path for _,path in HAND_PATHS)
            grip_users = users+tuple(path for _,path in BODY_PATHS) if self.body_roles_enabled else users
            # One shared grip action keeps declared path order explicit.
            grip = self._new_action(state,amap,"grip","POSE",grip_users,
                                    ("/input/grip/pose",)*len(users),self.profile,
                                    binding_users=users)
            if self.body_roles_enabled:
                self._bind(state,amap,grip,"body_roles",
                           tuple(path for _,path in BODY_PATHS),
                           ("/input/grip/pose",)*3,TRACKER_PROFILE,grip_users)
            self._new_action(state,amap,"aim","POSE",users,("/input/aim/pose",)*2,self.profile)
            # Blender represents digital click actions as FLOAT, as in its bundled VR defaults.
            simple = self.profile==CANDIDATE_PROFILES[3]
            vive = self.profile==CANDIDATE_PROFILES[2]
            self._new_action(state,amap,"confirm","FLOAT",users,
                             ("/input/select/click" if simple else "/input/trigger/value",)*2,self.profile)
            self._new_action(state,amap,"navigate","FLOAT",users,
                             ("/input/menu/click" if simple else
                              "/input/trackpad/x" if vive else "/input/thumbstick/x",)*2,self.profile)
            if not simple:
                self._new_action(state,amap,"move_y","FLOAT",users,
                    ("/input/trackpad/y" if vive else "/input/thumbstick/y",)*2,self.profile)
                self._new_action(state,amap,"world_grab","FLOAT",users,
                    ("/input/squeeze/click" if vive else "/input/squeeze/force" if self.profile==CANDIDATE_PROFILES[1]
                     else "/input/squeeze/value",)*2,self.profile)
                self._new_action(state,amap,"menu_hold","FLOAT",users,
                    ("/input/trackpad/click" if vive else "/input/thumbstick/click",)*2,self.profile)
                cancel = ("/input/menu/click",)*2 if vive else (
                    "/input/y/click" if self.profile==CANDIDATE_PROFILES[0] else "/input/b/click",
                    "/input/b/click")
                self._new_action(state,amap,"cancel","FLOAT",users,cancel,self.profile)
            if not state.controller_pose_actions_set(self.context,amap.name,"grip","aim"):
                raise RuntimeError("Native controller pose action selection failed")
            if not state.active_action_set_set(self.context,amap.name):
                raise RuntimeError("Native action activation failed")
            self._initialized = True
        except Exception as error:
            self._failure = str(error)[:512]

    def _value(self,state,action,path):
        values = state.action_state_get(self.context,self._map_name,action,path)
        value = float(values[0])
        if not isfinite(value):
            raise ValueError("Nonfinite native input")
        return value

    def _navigate(self,role,value):
        direction = 1 if value>0.5 else -1 if value < -0.5 else 0
        previous = self._navigation.get(role)
        self._navigation[role] = direction
        if direction and previous==0:
            palette = self._palette
            current = self._indices[role]
            index = palette.index(current) if current in palette else 0
            self._indices[role] = palette[(index+direction)%len(palette)]

    def poll(self):
        if not self._owns_session:
            self.snapshot = self._snapshot(False,self.snapshot.reason)
            return self.snapshot
        state = self._state()
        if self._failure:
            reason = self._failure
            self.stop()
            self.snapshot = self._snapshot(False,"Native action setup failed: "+reason)
            return self.snapshot
        if not self._is_running():
            if self._starting and not self._initialized:
                self.snapshot = self._snapshot(False,"Waiting for native session startup")
                return self.snapshot
            self.stop()
            self.snapshot = self._snapshot(False,"Native session ended; fresh start required")
            return self.snapshot
        self._starting = False
        if not self._initialized or self._active_name(state)!=self._map_name:
            self._owns_session = False
            self.stop()
            self.snapshot = self._snapshot(False,"Active native action ownership changed")
            return self.snapshot
        try:
            poses = [("head",Pose(state.viewer_pose_location,state.viewer_pose_rotation))]
            statuses = [("head","UNKNOWN_VALIDITY")]
            candidates = (("left_hand",0),("right_hand",1))
            # Vive slot enumeration remains a candidate role mapping, not physical identity.
            if self.body_roles_enabled:
                candidates += tuple((role,index+2) for index,(role,_) in enumerate(BODY_PATHS))
            for role,index in candidates:
                try:
                    pose = Pose(state.controller_grip_location_get(self.context,index),
                                state.controller_grip_rotation_get(self.context,index))
                    poses.append((role,pose))
                    statuses.append((role,"ROLE_PATH_CANDIDATE;VALIDITY_UNKNOWN;ID_UNKNOWN"))
                except (ValueError,RuntimeError,IndexError):
                    statuses.append((role,"UNAVAILABLE"))
            simple = self.profile==CANDIDATE_PROFILES[3]
            axes={role:self._value(state,"navigate",path) for role,path in HAND_PATHS}
            menus={role:not simple and self._value(state,"menu_hold",path)>.5 for role,path in HAND_PATHS}
            nav = NavInput() if simple else NavInput(
                left_x=axes["LEFT"],right_x=axes["RIGHT"],
                left_y=self._value(state,"move_y",HAND_PATHS[0][1]),
                right_y=self._value(state,"move_y",HAND_PATHS[1][1]),
                grab_left=self._value(state,"world_grab",HAND_PATHS[0][1])>.5,
                grab_right=self._value(state,"world_grab",HAND_PATHS[1][1])>.5,
                menu_left=menus["LEFT"],menu_right=menus["RIGHT"],
                cancel=any(self._value(state,"cancel",path)>.5 for _,path in HAND_PATHS))
            aims=[]
            if not simple:
                for role,index in (("LEFT",0),("RIGHT",1)):
                    try:
                        aims.append((role,Pose(state.controller_aim_location_get(self.context,index),
                                              state.controller_aim_rotation_get(self.context,index))))
                    except (AttributeError,ValueError,RuntimeError,IndexError):
                        pass  # Missing aim cancels teleport; never invent a measured ray.
            nav_busy = not self.navigation_locked and not any(menus.values()) and (
                nav.grab_left or nav.grab_right or
                (nav.right_y if self.navigation_primary=="RIGHT" else nav.left_y)>.6)
            states = []
            for role,path in HAND_PATHS:
                self.studio_buttons[role] = self._value(state,"confirm",path)
                pressed = self.studio_buttons[role]>0.5
                if not self._trigger_down.get(role,False):
                    self._navigate(role,axes[role] if simple or menus[role] else 0)
                self._trigger_down[role] = pressed
                command = MENU_ENTRIES[self._indices[role]].command
                confirm = pressed and not nav_busy
                cancel=(self._value(state,"cancel",path)>0.5
                        if self.profile!=CANDIDATE_PROFILES[3] else False)
                states.append((role,command,confirm or (command=="CANCEL" and cancel)))
                if self.profile!=CANDIDATE_PROFILES[3] and command!="CANCEL":
                    states.append((role,"CANCEL",cancel))
            now = self._clock()
            if type(now) is not int or now<0:
                raise ValueError("Monotonic integer host timestamp required")
            if now<=self._normalizer.last_observation_ns:
                return replace(self.snapshot,events=())
            events = self._normalizer.observe(self.session,self.generation,self.profile,now,states)
            self.snapshot = self._snapshot(True,"Native poses: validity/physical IDs/hardware time UNKNOWN",
                                           poses,events,statuses,timestamp_ns=now,navigation=nav,aims=aims)
            if self.callback is not None:
                self.callback(self.snapshot)
            return self.snapshot
        except Exception as error:
            reason = str(error)
            self.stop()
            self.snapshot = self._snapshot(False,"Native polling failed: "+reason)
            return self.snapshot

    def stop(self):
        global _ACTIVE_OWNER
        active = (self._owns_session or self._starting or self._handler_added
                  or self._owned_map is not None or _ACTIVE_OWNER is self)
        if not active:
            self.snapshot = self._snapshot(False,self.snapshot.reason)
            return self.snapshot
        error = None
        if self._owns_session and self._is_running():
            try:
                result=self._module().ops.wm.xr_session_toggle()
                if "CANCELLED" in result or self._is_running():
                    raise RuntimeError("Blender did not confirm native session shutdown")
            except Exception as failure:
                # Retain ownership and active action resources for explicit retry.
                self._starting=False
                self.snapshot=self._snapshot(True,"Cleanup requires retry: "+str(failure))
                return self.snapshot
        self._starting = False
        self._owns_session = False
        if self._handler_added:
            try:
                handlers = self._module().app.handlers.xr_session_start_pre
                if self._pre_handler in handlers:
                    handlers.remove(self._pre_handler)
                self._handler_added = False
            except Exception as failure:
                error=str(failure)
        if self._owned_map is not None:
            try:
                # Some Blender lifecycle paths have already removed all XR RNA.
                if self._state() is not None:
                    if any(m.name==self._map_name for m in self._owned_state.actionmaps):
                        self._owned_state.actionmaps.remove(self._owned_state,self._owned_map)
                self._owned_map = None
                self._owned_state = None
            except Exception as failure:
                error = str(failure)
        if _ACTIVE_OWNER is self and error is None:
            _ACTIVE_OWNER = None
        self._initialized = False
        self._invalidate()
        self.snapshot = self._snapshot(False,"Stopped" if error is None else "Cleanup requires retry: "+error)
        return self.snapshot
