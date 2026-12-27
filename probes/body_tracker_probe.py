"""Read-only body-role requirements, not a body tracker implementation."""
import bpy
import json

REQUIRED_ROLES = ("head", "left_hand", "right_hand", "waist",
                  "left_foot", "right_foot")


def report():
    return {
        "version": bpy.app.version_string,
        "build_hash": bpy.app.build_hash.decode(),
        "upstream_vive_candidate_version_met": bpy.app.version >= (5, 3, 0),
        "roles": {r: {"pose": "UNVERIFIED", "physical_identity": "UNKNOWN",
                      "validity": "UNKNOWN", "user_confirmed_binding": False}
                  for r in REQUIRED_ROLES},
        "native_body_role_exposure": "UNVERIFIED",
        "mixed_tracking_space": "UNVERIFIED",
        "warning": "No session created; version/API presence is not device evidence.",
        "trial": ["Identify physical device for each role independently",
                  "Observe all six poses in one Blender-owned session",
                  "Confirm shared origin, floor, forward and metric units",
                  "Disconnect/reconnect, reassign role, restart session",
                  "Record actual exposed validity/identity fields or UNKNOWN"]
    }


if __name__ == "__main__":
    print("BVR_BODY_REQUIREMENTS " + json.dumps(report(), sort_keys=True))
