"""Blender VR WorkSpace: Blender-owned spatial staging and performance capture."""
bl_info = {
    "name": "Blender VR WorkSpace", "author": "Blender VR WorkSpace contributors",
    "version": (0, 3, 0), "blender": (5, 2, 0),
    "location": "3D View > Sidebar > Blender VR WorkSpace",
    "description": "Spatial staging, camera takes, puppetry and live tracker rig capture",
    "category": "3D View",
}
EDITION = "Extended"  # Fixed by the edition builder.
_registered = False
_optional = None
integration_error = ""

def register():
    global _registered
    if _registered:
        return
    from . import blender_gateway, ui
    from .capture import take_gateway
    completed = []
    try:
        for module in (blender_gateway, take_gateway, ui):
            module.register()
            completed.append(module)
        _registered = True
        global _optional, integration_error
        integration_error = ""
        if EDITION == "Extended":
            try:
                from . import integrations
                integrations.register()
                _optional = integrations
            except Exception as exc:
                integration_error = str(exc) or type(exc).__name__
    except Exception:
        for module in reversed(completed):
            module.unregister()
        raise

def unregister():
    global _registered
    from . import app, blender_gateway, ui
    from .capture import take_gateway
    global _optional
    if _optional:
        _optional.unregister()
        _optional = None
    app.shutdown()
    for module in (ui, take_gateway, blender_gateway):
        module.unregister()
    _registered = False
