# Blender VR WorkSpace compatibility

## Core and Extended v0.3.0 Alpha

Both editions target stock Blender 5.2+ with a shared extension ID. The desktop verification host is Windows x64, Blender 5.2.2 LTS d13f752e3b9c. Linux and other builds remain unverified. The optional adapters check for Blender 5.2 through 5.x. No separate plug-in is required for Core.

Extended bundles isolated functions from LoopTools 4.7.7 and Simplify Curves+ 1.1.2. It never registers their original UI. Its BVH adapter requires the Blender-provided io_anim_bvh operator. Its tracker adapter reads ordinary object actions shaped like Tracking Toolkit recordings. Tests use synthetic data. Real producer exports, live streams and external plug-in coexistence remain unverified. See third_party/EXTENDED-NOTICES.md inside Extended.

Extended blocks its integrations and VR startup for recognized enabled XR owners including tracking_toolkit. This check uses module names and cannot identify every renamed or third-party session owner. Stop other XR clients and live scene writers first. A Core-only toggle pauses adapters and leaves ownership safeguards in place. No edition manages external services or automatically installs dependencies.

**No runtime/device combination is physically qualified.** All eight implementations precede headset acceptance.

Native tools cover a prepared mesh face, a bounded displacement dab, a Grease Pencil cue and two object poses. Physical ray picking, brush responsiveness and recovery controls require a headset trial. A controller pose does not provide articulated finger input. Native body roles require a compatible Blender 5.3+ build and suitable devices.

Blender checks cover registration, native source changes, rig preview with synthetic inputs, Action slots, layers, NLA publication, Undo and save/reopen.

## Physical test matrix

| Required row | Candidate path | Acceptance |
|---|---|---|
| R1 | Oculus/Meta native OpenXR / Meta Link where applicable | Deferred |
| R2 | Compatible Quest/Touch, Virtual Desktop + VDXR | Deferred |
| R3 | Compatible Quest/Touch, Virtual Desktop + SteamVR | Deferred |
| R4 | Valve Index HMD/controllers + SteamVR | Deferred |
| T1 | Native head/hands/waist/feet capture, Vive body-role candidate 5.3+ | Deferred; build not installed |
| T2 | Primary Oculus family with mixed trackers and demonstrated shared alignment | Deferred |

Virtual Desktop is transport software. Test VDXR and SteamVR separately.

Blender owns the single OpenXR session. Candidate controller menus cover Touch, Index, Vive and Simple profiles. Body-role configuration explicitly refuses Blender versions below 5.3. Missing native body-role exposure cannot be replaced silently with offline import or a competing client.

Validity, physical IDs and hardware sample timestamps remain UNKNOWN when public Blender RNA does not expose them. Explicit role confirmation after session changes and a documented manual stop mode preserve that limitation. Synthetic replay is not physical tracker evidence.

Initial rigs must match the admitted 16-bone reference contract. Unsupported rigs, constraints, drivers, scales, linked sources and excessive complexity are rejected. Finger/face capture, multiple performers, synchronized audio, video rendering and arbitrary skeleton retargeting are outside this initial scope.

Missing hardware leaves the corresponding setup unverified.
