import unittest
from types import SimpleNamespace as NS
from bvr_workspatial import workspace as ws
from bvr_workspatial.native_xr import NativeXR, MENU_ENTRIES
from bvr_workspatial.capture.recorder import RecorderState


class Workspace(unittest.TestCase):
    def test_palette_coverage(self):
        for mode in ws.GROUPS:
            xr=NativeXR(None)
            xr.set_palette(mode)
            self.assertEqual({MENU_ENTRIES[i].command for i in xr._palette},ws.commands(mode))
            self.assertEqual(MENU_ENTRIES[xr._palette[-1]].command,"CANCEL")
            if mode in ("PUPPET","CAMERA","MOCAP"):
                self.assertEqual(MENU_ENTRIES[xr._palette[-2]].command,"STOP")
            for hand in ("LEFT","RIGHT"):
                xr._navigate(hand,0)
                xr._navigate(hand,-1)
                self.assertEqual(MENU_ENTRIES[xr._indices[hand]].command,"CANCEL")

    def test_switch_gate(self):
        settings=NS(mode="STAGE")
        app=NS(performer=None,recorder=NS(state=RecorderState.RECORDING),xr=True,
               job=None,interaction=NS(snapshot=NS(capture=None)),settings=lambda:settings)
        for state in (RecorderState.RECORDING,RecorderState.ARMED,RecorderState.REVIEW):
            app.recorder.state=state
            ws.switch(app,"CAMERA")
            self.assertEqual(settings.mode,"STAGE")
        app.xr=None
        app.recorder.state=RecorderState.APPLIED
        app.job=True
        ws.switch(app,"CAMERA")
        self.assertIn("Apply",app.status)
        app.job=None
        ws.switch(app,"CAMERA")
        self.assertEqual(settings.mode,"CAMERA")

    def test_neutral_after_loss(self):
        xr=NativeXR(None)
        norm=xr._normalizer
        norm.reset("a",1,xr.profile)
        def feed(t,down):
            return norm.observe("a",1,xr.profile,t,[("LEFT","EXTRUDE",down)])
        feed(1,False)
        first=feed(2,True)[0]
        xr.reset_input()
        self.assertFalse(feed(3,True))
        feed(4,False)
        self.assertGreater(feed(5,True)[0].event_id[-1],first.event_id[-1])
