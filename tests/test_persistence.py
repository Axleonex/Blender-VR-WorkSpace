import unittest
from bvr_workspatial.persistence import *

class PersistenceTests(unittest.TestCase):
    def test_apply_save_later_edit_and_dirty_authority(self):
        p=Persistence("r0");self.assertEqual(p.snapshot.status,PersistenceStatus.UNSAVED)
        p.source_changed("r1",applied=True)
        self.assertEqual(p.snapshot.status,PersistenceStatus.APPLIED)
        t=p.begin_save("/tmp/scratch.blend")
        self.assertTrue(p.finish_save(t,True,False))
        self.assertEqual(p.snapshot.status,PersistenceStatus.SAVED)
        p.observe_blender_dirty(True)
        self.assertEqual(p.snapshot.status,PersistenceStatus.APPLIED)
        p.source_changed("r2")
        self.assertEqual(p.snapshot.status,PersistenceStatus.UNSAVED)
        # Undo to saved content only confirms when Blender dirty authority agrees.
        p.source_changed("r1",blender_dirty=False)
        self.assertEqual(p.snapshot.status,PersistenceStatus.SAVED)

    def test_failed_cancelled_and_stale_save(self):
        p=Persistence("r0")
        for success,dirty in [(False,True),(True,True)]:
            t=p.begin_save("/tmp/scratch.blend")
            self.assertFalse(p.finish_save(t,success,dirty))
            self.assertEqual(p.snapshot.status,PersistenceStatus.UNSAVED)
        t=p.begin_save("/tmp/scratch.blend")
        p.source_changed("r1")
        self.assertFalse(p.finish_save(t,True,False))
        self.assertFalse(p.finish_save(t,True,False))
        self.assertEqual(p.snapshot.status,PersistenceStatus.UNSAVED)

    def test_immutable_revision_required(self):
        with self.assertRaises(ValueError):Persistence(["mutable"])
        p=Persistence("r0")
        with self.assertRaises(ValueError):p.source_changed(["mutable"])
        with self.assertRaises(ValueError):p.file_loaded(["mutable"],"/tmp/a",False)

    def test_boundary_untitled_pending_and_load(self):
        p=Persistence("r0")
        with self.assertRaises(ValueError):p.begin_save("")
        with self.assertRaises(ValueError):p.begin_save("/tmp/a",immersive=True)
        t=p.begin_save("/tmp/a")
        with self.assertRaises(ValueError):p.begin_save("/tmp/b")
        p.file_loaded("loaded","/tmp/loaded.blend",False)
        self.assertFalse(p.finish_save(t,True,False))
        self.assertEqual(p.snapshot.status,PersistenceStatus.SAVED)

if __name__=="__main__":unittest.main()
