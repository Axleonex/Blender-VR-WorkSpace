"""Offline desktop adapter contract. No Blender imports, polling threads or persistent state."""
from dataclasses import dataclass
from pathlib import Path
from math import isfinite


@dataclass(frozen=True)
class Adapter:
    key: str
    name: str
    description: str
    target: str
    vendor: bool = False


ADAPTERS = (
    Adapter("circle", "Circle Face Copy", "LoopTools • regularize a face on a new mesh", "MESH", True),
    Adapter("flatten", "Flatten Patch Copy", "LoopTools • soften relief near a face on a new mesh", "MESH", True),
    Adapter("cue", "Simplify Cue Copy", "Simplify Curves+ • trace one open stroke in BVR ink", "GREASEPENCIL", True),
    Adapter("tracker", "Camera from Tracker", "Copy a recorded location and quaternion action to a new camera", "EMPTY"),
    Adapter("bvh", "Import BVH Take", "Load a trusted motion file as a separate animated armature", ""),
)
BY_KEY = {a.key:a for a in ADAPTERS}


def owner_issue(modules):
    conflicts = {"tracking_toolkit", "blender_xr", "mesh_xr", "freebird_xr", "clayspace"}
    for module in modules:
        name = module.rsplit(".", 1)[-1].lower()
        if name in conflicts:
            return "Disable " + name + " before using BVR XR or integrations"
    return ""


def issue(adapter, *, version, core_only, enabled, busy, modules, importer, target, vendor_error):
    if core_only:
        return "Core-only mode"
    if not enabled:
        return "Off"
    if not (5, 2) <= version[:2] < (6, 0):
        return "Requires Blender 5.2–5.x"
    conflict = owner_issue(modules)
    if conflict or busy:
        return conflict or busy
    if adapter.vendor and vendor_error:
        return vendor_error
    if adapter.key == "bvh" and not importer:
        return "Enable Blender's BVH importer"
    if adapter.target and target != adapter.target:
        return "Select " + {"EMPTY":"a recorded tracker empty", "MESH":"a mesh",
                            "GREASEPENCIL":"a Grease Pencil cue"}[adapter.target]
    return ""


def checked_bvh(filename):
    path = Path(filename)
    if path.suffix.lower() != ".bvh" or not path.is_file() or not 0 < path.stat().st_size <= 16_000_000:
        raise ValueError("Choose a trusted BVH file up to 16 MB")
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    rows = [s.strip() for s in lines if s.strip()]
    if not rows or rows[0] != "HIERARCHY" or "MOTION" not in rows:
        raise ValueError("Missing BVH hierarchy or motion")
    i = rows.index("MOTION")
    if i > 2500 or len(rows) < i+4 or not rows[i+1].startswith("Frames:") or not rows[i+2].startswith("Frame Time:"):
        raise ValueError("Invalid BVH hierarchy or timing")
    count = int(rows[i+1].split(":")[1])
    dt = float(rows[i+2].split(":")[1])
    channels = [s.split() for s in rows[:i] if s.startswith("CHANNELS ")]
    width = sum(len(c)-2 for c in channels)
    if (not 1 <= len(channels) <= 128 or not 1 <= count <= 18000 or
            count != len(rows)-i-3 or not 0 < dt <= 1 or width*count > 1_000_000 or
            any(int(c[1]) != len(c)-2 or len(c) not in (5,8) for c in channels)):
        raise ValueError("BVH exceeds motion limits or has inconsistent channels")
    for row in rows[i+3:]:
        values = row.split()
        if len(values) != width or not all(isfinite(float(v)) and abs(float(v)) <= 1e7 for v in values):
            raise ValueError("Invalid BVH motion sample")
    return str(path.resolve())
