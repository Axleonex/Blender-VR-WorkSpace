"""Synthetic native XR RNA binding/lifecycle checks; never hardware evidence."""
import unittest
from dataclasses import FrozenInstanceError, replace
from types import SimpleNamespace
from bvr_workspatial import native_xr as native
from bvr_workspatial.native_xr import NativeXR, MENU_ENTRIES, BODY_PATHS
from bvr_workspatial.xr_adapter import CANDIDATE_PROFILES, COMMANDS
from bvr_workspatial.coordinates import Pose

class Paths(list):
    def new(self,path):
        item=SimpleNamespace(path=path)
        self.append(item)
        return item
    def remove(self,item):
        super().remove(item)

class Named(list):
    def __init__(self,factory):
        super().__init__();self.factory=factory
    def new(self,name,replace_existing):
        if replace_existing:raise AssertionError("Never replace external RNA")
        if any(x.name==name for x in self):raise ValueError("Duplicate native resource")
        value=self.factory(name);self.append(value);return value

def binding(name):
    return SimpleNamespace(name=name,profile=None,component_paths=Paths(),threshold=0)
class NativeAction(SimpleNamespace):
    """Match Blender RNA instead of silently accepting invented enum values."""
    def __setattr__(self,name,value):
        if name == "type" and value not in ("FLOAT","VECTOR2D","POSE","VIBRATION"):
            raise TypeError("Unsupported Blender XR action type: " + str(value))
        super().__setattr__(name,value)

def action(name):
    return NativeAction(name=name,type="FLOAT",user_paths=Paths(),bindings=Named(binding),
                        pose_is_controller_grip=False,pose_is_controller_aim=False)
def actionmap(name):
    return SimpleNamespace(name=name,actionmap_items=Named(action))

class Maps(list):
    def __init__(self,state):
        super().__init__();self.state=state
    def new(self,state,name,replace_existing):
        assert state is self.state and replace_existing is False
        value=actionmap(name);self.append(value);return value
    def remove(self,state,item):
        assert state is self.state
        if self.state.fail_remove:raise RuntimeError("injected remove failure")
        active=self.state.active_actionmap
        old=self[active] if 0<=active<len(self) else None
        super().remove(item)
        self.state.active_actionmap=self.index(old) if old in self else -1

class FakeState:
    def __init__(self):
        self.running=False;self.active_actionmap=-1;self.actionmaps=Maps(self)
        self.viewer_pose_location=(0,0,1.6);self.viewer_pose_rotation=(1,0,0,0)
        self.buttons={};self.calls=[];self.fail_action=None;self.fail_binding=False
        self.fail_remove=False;self.fail_stop=False;self.bad_pose_index=None
    def is_running(self,context):return self.running
    def action_set_create(self,context,amap):
        self.calls.append(("set",amap.name));return True
    def action_create(self,context,amap,item):
        self.calls.append(("action",item.name,tuple(p.path for p in item.user_paths)))
        return item.name!=self.fail_action
    def action_binding_create(self,context,amap,item,b):
        paths=tuple(p.path for p in item.user_paths)
        components=tuple(p.path for p in b.component_paths)
        self.calls.append(("binding",item.name,b.profile,paths,components))
        assert len(paths)==len(components)
        return not self.fail_binding
    def controller_pose_actions_set(self,context,amap,grip,aim):
        self.calls.append(("poses",grip,aim));return True
    def active_action_set_set(self,context,name):
        self.active_actionmap=next(i for i,m in enumerate(self.actionmaps) if m.name==name)
        return True
    def action_state_get(self,context,amap,action,path):
        return (self.buttons.get((action,path),0),0)
    def controller_grip_location_get(self,context,index):
        if index==self.bad_pose_index:return (float("nan"),0,0)
        return (float(index),0,1)
    def controller_grip_rotation_get(self,context,index):return (1,0,0,0)

class Clock:
    def __init__(self):self.value=0
    def __call__(self):self.value+=1;return self.value

class NativeXRTests(unittest.TestCase):
    def setUp(self):
        native._ACTIVE_OWNER=None
        self.state=FakeState()
        self.context=SimpleNamespace(window_manager=SimpleNamespace(xr_session_state=self.state))
        self.toggle_count=0
        def toggle():
            self.toggle_count+=1
            if self.state.running:
                if self.state.fail_stop:return {"CANCELLED"}
                self.state.running=False
            else:
                for callback in tuple(self.bpy.app.handlers.xr_session_start_pre):callback(None)
                self.state.running=True
            return {"FINISHED"}
        self.bpy=SimpleNamespace(app=SimpleNamespace(version=(5,2,2),background=False,
            handlers=SimpleNamespace(xr_session_start_pre=[])),
            ops=SimpleNamespace(wm=SimpleNamespace(xr_session_toggle=toggle)))
        self.xr=NativeXR(self.context,bpy_module=self.bpy,clock=Clock())

    def tearDown(self):
        self.state.fail_stop=False;self.state.fail_remove=False
        self.xr.stop()
        if native._ACTIVE_OWNER is not None:
            native._ACTIVE_OWNER.stop()
        native._ACTIVE_OWNER=None

    def test_start_snapshot_and_resource_cleanup(self):
        s=self.xr.start()
        self.assertTrue(s.running);self.assertEqual(self.toggle_count,1)
        self.assertEqual([r for r,_ in s.poses],["head","left_hand","right_hand"])
        self.assertEqual(s.validity,"UNKNOWN");self.assertEqual(s.physical_identity,"UNKNOWN")
        self.assertIsNone(s.hardware_time_ns)
        self.assertTrue(all(isinstance(p,Pose) for _,p in s.poses))
        self.assertEqual(len(self.state.actionmaps),1)
        self.xr.start();self.assertEqual(self.toggle_count,1)
        self.xr.stop();self.assertFalse(self.state.running)
        self.assertEqual(self.bpy.app.handlers.xr_session_start_pre,[])
        self.assertEqual(self.state.actionmaps,[])
        generation=self.xr.generation
        self.xr.stop();self.assertEqual(self.xr.generation,generation)
        self.assertEqual(self.toggle_count,2)

    def test_foreground_and_minimum_build(self):
        self.bpy.app.background=True
        self.assertFalse(self.xr.start().running);self.assertEqual(self.toggle_count,0)
        self.bpy.app.background=False;self.bpy.app.version=(5,1,0)
        self.assertFalse(self.xr.start().running);self.assertEqual(self.toggle_count,0)

    def test_running_external_session_not_stopped(self):
        self.state.running=True
        self.assertIn("conflict",self.xr.start().reason)
        self.xr.stop();self.assertTrue(self.state.running)
        self.assertEqual(self.toggle_count,0)

    def test_other_coordinator_cannot_claim_running_session(self):
        self.xr.start()
        other=NativeXR(self.context,bpy_module=self.bpy,clock=Clock())
        self.assertIn("Another BVR",other.start().reason)
        other.stop();self.assertTrue(self.state.running);self.assertEqual(self.toggle_count,1)

    def test_foreign_active_actionmap_refused_and_preserved(self):
        foreign=self.state.actionmaps.new(self.state,"foreign",False)
        self.state.active_actionmap=0
        s=self.xr.start()
        self.assertFalse(s.running);self.assertIn("Other action set",s.reason)
        self.assertEqual(self.state.actionmaps,[foreign])
        self.assertEqual(self.bpy.app.handlers.xr_session_start_pre,[])

    def test_external_action_handoff_does_not_stop_new_owner(self):
        self.xr.start()
        foreign=self.state.actionmaps.new(self.state,"foreign",False)
        self.state.active_actionmap=1
        s=self.xr.poll()
        self.assertFalse(s.running);self.assertTrue(self.state.running)
        self.assertEqual(self.state.actionmaps,[foreign]);self.assertEqual(self.toggle_count,1)

    def test_creation_failure_rolls_back_only_owned_resources(self):
        for action_name in ("grip","confirm","navigate","cancel"):
            with self.subTest(action=action_name):
                self.state.fail_action=action_name
                s=self.xr.start()
                self.assertFalse(s.running)
                self.assertEqual(self.state.actionmaps,[])
                self.assertEqual(self.bpy.app.handlers.xr_session_start_pre,[])
                self.state.fail_action=None

    def test_binding_failure_rollback(self):
        self.state.fail_binding=True
        self.assertFalse(self.xr.start().running)
        self.assertEqual(self.state.actionmaps,[])
        self.assertEqual(self.bpy.app.handlers.xr_session_start_pre,[])

    def test_shutdown_failure_retains_ownership_for_retry(self):
        self.xr.start();self.state.fail_stop=True
        s=self.xr.stop()
        self.assertTrue(s.running);self.assertIn("retry",s.reason)
        self.assertIs(native._ACTIVE_OWNER,self.xr)
        self.assertEqual(len(self.state.actionmaps),1)
        self.state.fail_stop=False
        self.assertFalse(self.xr.stop().running);self.assertIsNone(native._ACTIVE_OWNER)
        self.assertEqual(self.state.actionmaps,[])

    def test_remove_failure_retains_only_cleanup_resources(self):
        self.xr.start();self.state.fail_remove=True
        s=self.xr.stop()
        self.assertFalse(s.running);self.assertIn("retry",s.reason)
        self.assertIs(native._ACTIVE_OWNER,self.xr)
        self.state.fail_remove=False;self.xr.stop()
        self.assertIsNone(native._ACTIVE_OWNER);self.assertEqual(self.state.actionmaps,[])

    def test_normalized_either_role_edges_and_duplicate_poll(self):
        self.xr.start()
        path="/user/hand/left"
        self.state.buttons[("confirm",path)]=1
        s=self.xr.poll()
        self.assertEqual([(e.role,e.command,e.edge) for e in s.events],[("LEFT","SELECT","PRESS")])
        self.assertEqual(s.events[0].observation_ns,s.timestamp_ns)
        self.assertEqual(self.xr.poll().events,())
        self.state.buttons[("confirm",path)]=0
        self.assertEqual(self.xr.poll().events[0].edge,"RELEASE")
        self.state.buttons[("confirm","/user/hand/right")]=1
        self.assertEqual(self.xr.poll().events[0].role,"RIGHT")

    def test_held_start_and_restart_require_release(self):
        path="/user/hand/left";self.state.buttons[("confirm",path)]=1
        self.assertEqual(self.xr.start().events,())
        self.assertEqual(self.xr.poll().events,())
        self.state.buttons[("confirm",path)]=0;self.xr.poll()
        self.state.buttons[("confirm",path)]=1
        self.assertEqual(self.xr.poll().events[0].edge,"PRESS")
        self.xr.stop()
        self.assertEqual(self.xr.start().events,())

    def test_menu_navigation_selection_and_stable_generation(self):
        self.xr.start();generation=self.xr.generation
        path="/user/hand/right"
        self.state.buttons[("menu_hold",path)]=1
        self.state.buttons[("navigate",path)]=1
        s=self.xr.poll();self.assertEqual(dict(s.menu_indices)["RIGHT"],1)
        self.assertEqual(self.xr.poll().menu_entry("RIGHT").command,"PLACE")
        self.state.buttons[("navigate",path)]=0;self.xr.poll()
        self.state.buttons[("navigate",path)]=-1
        self.assertEqual(dict(self.xr.poll().menu_indices)["RIGHT"],0)
        self.xr.select_command("RIGHT","APPLY")
        self.state.buttons[("confirm",path)]=0;self.xr.poll()
        self.state.buttons[("confirm",path)]=1
        s=self.xr.poll();self.assertEqual(s.events[0].command,"APPLY")
        self.assertEqual(s.generation,generation)

    def test_menu_change_while_trigger_held_requires_fresh_press(self):
        self.xr.start();path="/user/hand/left"
        self.state.buttons[("confirm",path)]=1;self.xr.poll()
        self.xr.select_command("LEFT","UNDO")
        self.assertEqual(self.xr.poll().events,())
        self.state.buttons[("confirm",path)]=0;self.xr.poll()
        self.state.buttons[("confirm",path)]=1
        self.assertEqual(self.xr.poll().events[0].command,"UNDO")

    def test_complete_catalog_and_nudge_specs(self):
        self.assertEqual({e.command for e in MENU_ENTRIES},COMMANDS)
        nudges=[e for e in MENU_ENTRIES if e.command=="NUDGE"]
        self.assertEqual(len(nudges),12)
        self.assertEqual({(e.axis,e.direction,e.rotation) for e in nudges},
            {(axis,direction,rotation) for axis in range(3) for direction in (-1,1) for rotation in (False,True)})
        self.assertEqual({e.step_index for e in MENU_ENTRIES if e.step_index is not None},{0,1,2})

    def test_all_profiles_initialize_with_supported_digital_action_types(self):
        for profile in CANDIDATE_PROFILES:
            with self.subTest(profile=profile):
                self.xr.configure_profile(profile)
                snapshot=self.xr.start()
                self.assertTrue(snapshot.running,snapshot.reason)
                items=self.state.actionmaps[0].actionmap_items
                for item in items:
                    self.assertEqual(item.type,"POSE" if item.name in ("grip","aim") else "FLOAT")
                    if item.type=="FLOAT":
                        self.assertTrue(all(b.threshold==0.5 for b in item.bindings))
                self.xr.stop()
                self.state.calls=[]

    def test_simple_and_vive_profile_components(self):
        for profile,component in [(CANDIDATE_PROFILES[3],"/input/menu/click"),
                                  (CANDIDATE_PROFILES[2],"/input/trackpad/x")]:
            self.xr.configure_profile(profile)
            self.assertTrue(self.xr.start().running)
            nav=next(c for c in self.state.calls if c[0]=="binding" and c[1]=="navigate")
            self.assertEqual(nav[4],(component,component))
            self.xr.stop();self.state.calls=[]

    def test_body_requires_version_and_declares_ordered_paths(self):
        with self.assertRaises(ValueError):self.xr.configure_body_trackers(True)
        self.bpy.app.version=(5,3,0);self.xr.configure_body_trackers(True)
        s=self.xr.start();self.assertTrue(s.running);self.assertEqual(len(s.poses),6)
        grip=next(c for c in self.state.calls if c[0]=="action" and c[1]=="grip")
        self.assertEqual(grip[2],("/user/hand/left","/user/hand/right")+tuple(p for _,p in BODY_PATHS))
        bindings=[c for c in self.state.calls if c[0]=="binding" and c[1]=="grip"]
        self.assertEqual([len(c[3]) for c in bindings],[2,3])
        self.assertEqual(len(self.state.actionmaps[0].actionmap_items[0].user_paths),5)
        self.assertTrue(all("UNKNOWN" in status for _,status in s.role_status))

    def test_bad_pose_is_omitted_not_fabricated(self):
        self.state.bad_pose_index=1
        s=self.xr.start()
        self.assertIsNone(s.get_pose("right_hand"))
        self.assertEqual(dict(s.role_status)["right_hand"],"UNAVAILABLE")

    def test_session_end_invalidates_generation_and_cleans_resources(self):
        s=self.xr.start();generation=s.generation
        self.state.running=False
        s=self.xr.poll();self.assertFalse(s.running);self.assertGreater(s.generation,generation)
        self.assertEqual(self.state.actionmaps,[])

    def test_native_snapshot_is_deeply_immutable(self):
        s=self.xr.start()
        with self.assertRaises(FrozenInstanceError):s.poses=()
        mutable=[["head",Pose()]]
        x=replace(s,poses=mutable,events=())
        mutable[0][0]="changed"
        self.assertEqual(x.poses[0][0],"head")
        with self.assertRaises(ValueError):replace(s,validity="VALID")

    def test_callback_and_failure_cleanup(self):
        received=[];self.xr.callback=received.append
        self.xr.start();self.xr.poll()
        self.assertTrue(all(s.running for s in received))
        def fail(snapshot):raise RuntimeError("injected callback failure")
        self.xr.callback=fail
        s=self.xr.poll();self.assertFalse(s.running)
        self.assertEqual(self.state.actionmaps,[])

    def test_pending_cleanup_cannot_be_shadowed_by_restart(self):
        self.xr.start();owned=self.xr._owned_map
        self.state.fail_remove=True;self.xr.stop()
        count=self.toggle_count
        s=self.xr.start()
        self.assertIn("cleanup pending",s.reason)
        self.assertEqual(self.toggle_count,count)
        self.assertIs(self.xr._owned_map,owned)
        self.state.fail_remove=False;self.xr.stop()
        self.assertTrue(self.xr.start().running)

    def test_dedicated_cancel_still_works_when_menu_is_cancel(self):
        self.xr.start();self.xr.select_command("LEFT","CANCEL")
        self.xr.poll()
        self.state.buttons[("cancel","/user/hand/left")]=1
        self.assertEqual(self.xr.poll().events[0].command,"CANCEL")

    def test_snapshot_rejects_mutable_event_identifier(self):
        self.xr.start()
        self.state.buttons[("confirm","/user/hand/left")]=1
        s=self.xr.poll();event=s.events[0]
        with self.assertRaises(ValueError):
            replace(s,events=(replace(event,event_id=list(event.event_id)),))

    def test_invalid_polling_input_stops_owned_session(self):
        self.xr.start()
        self.state.buttons[("confirm","/user/hand/left")]=float("nan")
        self.assertFalse(self.xr.poll().running)
        self.assertEqual(self.state.actionmaps,[])

    def test_sticks_move_without_changing_menu_until_menu_is_held(self):
        self.xr.start();self.xr.poll()
        path="/user/hand/left"
        self.state.buttons[("navigate",path)]=1
        self.state.buttons[("move_y",path)]=.75
        snapshot=self.xr.poll()
        self.assertEqual(snapshot.navigation.left_x,1)
        self.assertEqual(snapshot.navigation.left_y,.75)
        self.assertEqual(dict(snapshot.menu_indices)["LEFT"],0)
        self.state.buttons[("menu_hold",path)]=1
        self.xr.poll()
        self.assertEqual(dict(self.xr.poll().menu_indices)["LEFT"],1)

    def test_grip_navigation_never_confirms_an_edit(self):
        self.xr.start();self.xr.poll()
        path="/user/hand/right"
        self.state.buttons[("world_grab",path)]=1
        self.state.buttons[("confirm",path)]=1
        self.assertFalse(self.xr.poll().events)
        self.xr.navigation_locked=True
        self.assertEqual(self.xr.poll().events[0].command,"SELECT")

    def test_navigation_action_bindings_use_known_profile_components(self):
        for profile in CANDIDATE_PROFILES[:3]:
            self.xr.configure_profile(profile);self.xr.start()
            names={call[1] for call in self.state.calls if call[0]=="action"}
            self.assertTrue({"move_y","world_grab","menu_hold"} <= names)
            self.xr.stop()

if __name__=="__main__":unittest.main()
