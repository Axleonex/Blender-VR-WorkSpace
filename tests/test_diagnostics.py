import unittest
from bvr_workspatial.diagnostics import *

class DiagnosticsTests(unittest.TestCase):
    def test_bounded_records(self):
        d=Diagnostics(3)
        for n in range(100):d.record("x"*100,n,"failure"*100)
        self.assertEqual(len(d.records),3)
        self.assertEqual(d.records[0].seconds,97)
        self.assertEqual(len(d.records[-1].signal),80)
        self.assertEqual(len(d.records[-1].failure),160)
        with self.assertRaises(ValueError):d.record("x",float("nan"))

    def test_sustained_recovery_hysteresis(self):
        # Synthetic test-only thresholds, not proposed production values.
        m=OverloadMonitor(OverloadSettings(0.02,0.01,2,"synthetic","unittest"))
        self.assertEqual(m.observe(0.015,0),"NORMAL")
        self.assertEqual(m.observe(0.02,1),"ENTER")
        self.assertEqual(m.observe(0.01,2),"OVERLOADED")
        self.assertEqual(m.observe(0.015,3),"OVERLOADED")
        self.assertEqual(m.observe(0.01,4),"OVERLOADED")
        self.assertEqual(m.observe(0.01,5.9),"OVERLOADED")
        self.assertEqual(m.observe(0.01,6),"RECOVERED")
        with self.assertRaises(ValueError):m.observe(0,5)

    def test_immutable_provenance(self):
        with self.assertRaises(ValueError):OverloadSettings(2,1,1,["mutable"],"reference")

    def test_measurement_provenance_required(self):
        with self.assertRaises(ValueError):OverloadSettings(1,1,1,"tuple","trial")
        with self.assertRaises(ValueError):OverloadSettings(2,1,1,"","")
        with self.assertRaises(ValueError):OverloadSettings(float("inf"),1,1,"a","b")

if __name__=="__main__":unittest.main()
