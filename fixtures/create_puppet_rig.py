"""Run in Blender desktop or batch to create the supported six-point fixture."""
import sys
from pathlib import Path
root=str(Path(__file__).resolve().parents[1])
if root not in sys.path:sys.path.insert(0,root)
from bvr_workspatial.puppetry.rig_adapter import create_reference_rig
if __name__=="__main__":
    obj=create_reference_rig()
    print("BVR_REFERENCE_RIG",obj.name,obj["bvr_rig_id"])
