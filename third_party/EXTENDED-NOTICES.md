# Blender VR WorkSpace Extended third-party sources

Extended includes seven functions in `integrations/vendor.py`. The source comes from the Blender add-ons v4.1.0 snapshot. See [the lock](extended.lock.json) for blob identities and function names. Both upstream files use GPL-2.0-or-later. The combined distribution uses GPL-3.0-or-later. The full GPL text is in [LICENSE](../LICENSE).

- [LoopTools 4.7.7](https://github.com/blender/blender-addons/blob/v4.1.0/mesh_looptools.py), Bart Crouch and Vladimir Spivak, copyright 2011–2023 Blender Foundation. Circle projection, minimum fit, regular spacing and flatten projection.
- [Simplify Curves+ 1.1.2](https://github.com/blender/blender-addons/blob/v4.1.0/curve_simplify.py), testscreenings and Michael Soluyanov, copyright 2010–2022 Blender Foundation. Altitude, iteration and Ramer–Douglas–Peucker simplification.

2026-12-27 modifications by Blender VR WorkSpace contributors include extracting the functions into one module, consolidating imports and omitting all upstream registration, UI, assets and preferences. Blender VR WorkSpace provides input selection, validation, masking, outputs and undo. No external add-on is enabled on your behalf.

## Other references and boundaries

The stock Blender BVH importer is called only on demand. SlimeVR Server can supply an exported file. Tracking Toolkit's recorded object location and quaternion channels are read through Blender, with the recorder disabled. No code or assets from either project are included. The original protocol audit lock remains independent of this newer recorded-data comparison.

The [earlier integration survey](https://github.com/dedzedofficial/Blender-XR/tree/8c4753967c951115a822d609e7509c2b8d0c92dd) identified other XR controls. Mesh XR and Freebird are excluded to avoid competing session controls. Clayspace needs a patched host. The Amarillo receiver can write to a live rig and Space Calibrator acts outside Blender. No code, branding or redistribution rights from those projects are assumed.
