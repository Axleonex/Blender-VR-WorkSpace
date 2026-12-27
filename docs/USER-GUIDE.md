# Blender VR WorkSpace user guide

## v0.3.0 Alpha installation

The native extension is implemented for software verification and subsequent headset acceptance. No runtime/device row has passed physical qualification.

In Blender 5.2+, use Preferences → Add-ons → Install from Disk, choose the numbered candidate ZIP, select User Default as the repository and enable Blender VR WorkSpace. In a factory-startup scratch scene, open the 3D View sidebar → Blender VR WorkSpace. Avoid using valuable scenes for acceptance trials.

The Blender 5.2.2 desktop build has passed native source transactions, animation publication, Undo, registration/teardown and save/reopen checks. Body tracking is conditional on Blender 5.3+ and exposed tracker roles.

## Choose an edition in 0.3.0

Install **one** of `Blender-VR-WorkSpace-Core-v0.3.0.zip` or `Blender-VR-WorkSpace-Extended-v0.3.0.zip`. Both register as `bvr_workspatial`. To change editions, save your work, exit VR, remove the prior extension, restart Blender and install the other ZIP. Verify the edition label in the sidebar. The created objects use ordinary Blender data.

Core provides all three native workspaces. Extended adds five desktop actions under **Object → Blender VR WorkSpace Integrations**. To enable them, open **3D View → Sidebar → Blender VR WorkSpace → Integration Manager**, clear **Core only** and check the desired tools. These choices are temporary. To pause every adapter, check **Core only**. You can still use native preparation and review.

## Try Extended

Use a disposable scene in Object Mode. Exit VR, finish or cancel previews and resolve any parked edits or pending takes. Disable competing XR add-ons before starting. The tools report the new object by name and preserve the input. Select the output in the Outliner. Undo removes the new work. Use **Adjust Last Operation** (F9) after a successful action to change its options.

| Action | Input and result |
|---|---|
| Flatten Patch Copy | On the factory cube, click once to flatten nearby connected vertices toward the active face plane. Adjust radius and strength. This is a local sculpt operation. |
| Circle Face Copy | Select a face on an irregular plain mesh in Edit Mode, return to Object Mode and run the tool. It spaces the corners around a circle without adding vertices. A regular square can already match. |
| Simplify Cue Copy | Select a Grease Pencil cue with one visible open stroke of 3–512 points on an untransformed layer. Redundant points are removed in a new BVR ink drawing. The original style stays on the source. |
| Camera from Tracker | Finish recording, disable the recorder and select an unparented quaternion empty with an active keyed location and rotation action. Copy its seven channels to a new camera. The scene camera stays unchanged. Check axis orientation before filming. |
| Import BVH Take | Enable Blender’s Motion Capture BVH importer. Choose a trusted exported BVH file, for example from SlimeVR. Adjust scale in the file selector. The result is a separate animated armature starting at the current frame or frame 1, whichever is later. |

To continue in VR, select the new mesh or camera and **Prepare Selected Working Set** in the corresponding workflow. Imported BVH rigs are for offline inspection and editing. They do not change the reference rig or count as live tracking. Extended does not start Tracking Toolkit, SlimeVR or a network receiver.

Mesh tools work on base geometry in local units. They omit modifiers, constraints and animation from the result and require a mesh without shape keys or modifiers. The limit is 10,000 vertices and 60,000 face corners. Set face index to -1 for the active face or fallback face 0. If no change is possible, try another face or an irregular mesh. A BVH import accepts up to 16 MB, 128 channel groups, 18,000 frames and one million channel values. A recording needs one keyframe strip, no active NLA tracks, constraints or drivers, and up to 18,000 keys per channel.

## Start a shot in 0.3.0

Open a scratch file. In the sidebar choose **Shape & Dress → Stage and shape**, then **Create Shot Fixture**. This adds three props, a camera, a floor and two markers. The two cubes share one mesh and the third prop is a grid for testing the brush. Only the three props and camera are selected for preparation. Alternatively, append an asset locally with Blender’s Asset Browser, select its plain editable mesh and make it active. Linked and constrained assets are outside this trial.

**Prepare Selected Working Set** runs outside VR. Re-prepare after switching workflows. The controller menu contains tools for the prepared workflow and shortcuts that explain the desktop step for other modules. Returning to desktop does not automatically publish a take. A pending mesh change needs an explicit Apply or Cancel. A live module switch during recording is rejected.

| Task | Desktop | In VR |
|---|---|---|
| Extrude a face | Activate a prepared cube. Set a zero-based face index and signed local distance. Choose Preview extrusion. | Choose Extrude face. Aim the controller at the prepared mesh and press the trigger. |
| Sculpt one dab | Activate the grid, set a local radius and depth, and choose Preview dab. | Choose Sculpt dab. Aim at the grid and press once. The brush displaces nearby vertices along the hit normal. |
| Grease Pencil cue | Make a prepared mesh active to anchor the drawing. Set the desired timeline frame before entry. | Choose Draw cue. Hold the trigger and move the controller. Release to finish the line. Apply creates a separate editable drawing at that frame. |
| Two object poses | Select one plain mesh. Choose **Animate & Frame → Two poses** and Prepare. Set Desktop offset and Pose A, change the offset and choose Pose B. | Hold the trigger on Pose A, move or rotate the controller and release. Repeat for B. Each drag is relative to the original mesh pose. Exit VR with both poses staged. |

**Review the orange guides.** Enable viewport overlays on desktop. Extrusion and brush guides are previews of the affected region. The cue tip sits 15 cm along local controller −Z. Points closer than 3 mm are filtered and the line stops at 512 points. Shape tools act on a private copy for mesh changes. Cancel leaves the original alone. Apply commits one operation. After releasing an authoring trigger, the hand menu selects Apply, the remaining pose or Exit as appropriate. Confirm after returning the trigger to neutral. An ordinary Place or Free Grab still applies on release. Do not confuse these two workflows.

**Apply two poses on desktop.** The result is a separate muted NLA track with linear location and rotation keys at frames 1 and 25. Enable the track deliberately to audition it. A new track does not replace the original Action. Save to a separate file. Undo reverses one applied operation. Changing the source, frame or tracking origin can invalidate a preview.

**Recovery.** Use Cancel for a preview or Stop for recording. With Touch, Y on the left or B on the right stops a running recording into temporary review. During arming the same shortcut disarms by discarding. The simple profile uses menu commands. Reconfirm roles and calibrate after a session change. Save only after applying results. Temporary previews disappear on cancellation or a disrupted session. The screenshot-independent headset checks in the [hardware handoff](execution/HARDWARE-HANDOFF.md) remain pending.

The limits are 32 prepared targets, 10,000 vertices per mesh, 2,048 affected vertices per dab, one face per extrusion and one independent drawing per cue. This edition does not offer a continuous sculpt brush, a full in-headset Asset Browser or unrestricted mesh editing. No additional tracking add-on is bundled.

## Staging

1. Create the Staging Fixture, or select up to 32 admitted local editable objects. Linked data, unsupported constraints/drivers and excessive source complexity are rejected.
2. Select Staging and a controller profile, then Prepare Selected Working Set outside VR.
3. Enter VR. Role confirmations reset for every new session; check which physical controller corresponds to each role before editing.
4. Use the controller menu to select Place, Aim camera or Free Grab. A controller ray selects from the prepared cached working set.
5. Select/Grab establishes fresh intent and a temporary preview. Place preserves rotation; Aim preserves position; Free Grab changes both.
6. Precision and axis nudges adjust the preview using declared translation/rotation steps. Manipulation gain is distinct from viewer scale.
7. Apply, or release the owning grab where applicable, commits once through the undoable gateway. Cancel writes no source. Undo restores the prior source.
8. Park retains one preview; Resume requires current source identity and fresh intent. Exit VR restores owned resources.

### Navigation

Default Touch/Index/Vive controls:

| Input | Action |
|---|---|
| Left stick / trackpad | Head-relative forward/back and strafe, on the horizontal plane |
| Right stick left/right | Snap turn once; return to center before the next turn |
| Right stick forward, hold | Aim a straight teleport ray; green destination ring means a valid target |
| Return right stick to center | Teleport to the last valid destination; pushing backward cancels |
| Either grip, hold | Grab the world and drag it in three dimensions; release to stop |
| Either stick/trackpad click, hold | Menu mode for that hand; horizontal input cycles commands |
| Trigger | Confirm selected command / existing held Select edit |
| Y (left Touch) or B (right Touch) | Cancel |

The sidebar offers navigation enable/disable, speed (default 1.5 m/s), turn angle
(default 30 degrees), and turn/teleport hand. Selecting Left swaps the sticks'
movement and turn/teleport functions. Both grips retain world grab.
Vive uses trackpad axes/click and squeeze click; Index uses squeeze force.
Simple controllers retain their original select/menu interaction and do not
provide these stick/grip locomotion controls.

Navigation is locked during an active edit, camera calibration, armed/recording
take, calibrated rig session or take replay. Stop/review and exit/re-prepare to
clear calibration before relocating. Menu input remains available while locked.
Release sticks and grips to neutral after menu mode, cancellation or a lock.
Changing the viewer origin invalidates stale editing intent; a new edit requires
a fresh trigger press. Movement never edits source objects or source animation.

Teleport accepts upward-facing scene surfaces (normal Z >= 0.5), within 20 scaled
metres. A geometry miss may use the navigation floor; obstructing geometry is
not bypassed. World grab translates the viewer; it does not resize the scene.
Smooth movement and world grab do not perform collision avoidance. Use a scratch
scene for the first human trial. Comfort, speed/scale and all runtime/controller
bindings still require physical qualification.

These controls use Blender's existing XR navigation transform model and public
controller component paths, adapted into the shared XR coordinator. They do not
launch a second VR Scene Inspection or Tracking Toolkit action set. Both hand
menus retain all semantic commands; either-hand usability remains a physical
acceptance item.

Relevant source edits, file load, Undo/redo, origin/session changes and detectable input loss invalidate capture. Stillness cannot prove loss when native validity is UNKNOWN.

## Camera recording

Select one admitted camera, choose Camera Recording and Prepare outside VR. After Enter VR, verify the chosen hand, explicitly accept Manual stop for UNKNOWN validity, and Calibrate the controller-to-camera offset.

Rehearse, Arm, Start, perform, Stop, then Review. The preview does not change the XR viewpoint or key the source camera. Camera capture uses bounded duration/sample/memory budgets; reaching a limit stops into Review. Native host observation times are not hardware sample timestamps.

Snap Pose creates a reviewed versioned snapshot. Discard deletes temporary take state. Exit VR before Apply Take. Publication creates separate editable animation and retains raw data. This records camera transforms; it does not render a video or record audio.

## Puppetry

Choose Puppetry and either an admitted object or the built-in Reference Rig. Prepare before entering VR so owned preview resources are allocated outside capture.

For the rig, Calibrate, select Head/Left Hand/Right Hand control, then **rehearse a fresh observed frame after any control change before Arm**. The selected physical controller can perform different rig controls in separate passes; it does not turn a hand-only performance into measured full-body capture.

Stop and Review a pass. Use Reviewed Take as Reference (controller Park menu), choose another control, Rehearse and record the replacement pass. Reference Replay (controller Resume menu) plays through the owned preview. Combined publication retains both original takes, clocks and metadata and does not interpolate across gap segments.

## Live VR tracker motion capture

The supported initial rig is the explicit 16-bone reference fixture. Arbitrary Rigify, Mixamo or constrained production rigs require an additional admitted adapter and are not automatically accepted.

Choose Live VR Mocap, create/select the Reference Rig and Prepare. On a qualified 5.3+ body-role candidate, confirm head, left/right hand, waist and left/right foot correspondence for the current session. All required roles must be present before calibration/arming. No stable physical tracker ID is fabricated when Blender exposes none.

Calibrate from the current neutral pose and attachment offsets; Rehearse live motion, Snap Pose or Arm → Start → Stop → Review. Raw six-role observations are retained separately from solved rig channels. Elbows, knees, spine and other inferred joints are solver output. Reference-fixture proportions are not claims about measured performer dimensions. Mixed-runtime alignment and drift require real trials.

Missing required poses, changed roles/origin/calibration/source or overload suspend capture and require fresh intent. UNKNOWN per-device validity requires explicit manual stop mode; this cannot detect every physical tracking failure.

## Editable animation and persistence

Apply Take runs outside VR, revalidates the target and creates new Actions with slots/layers and muted NLA tracks. Earlier action links and NLA remain intact. Select the new action in the Action Editor, or unmute/enable its NLA tracks and choose the intended blending arrangement, to play the take on the timeline. Gaps are split into separate segments rather than bridged.

Each published channel/segment may have its own Action/track; publication is one undoable operation. New Actions retain raw take JSON, including reference-pass originals. Duplicate publication is rejected, including after save/reopen.

Applied to scene and Saved to file are separate states. Temporary previews/buffers are not permanent animation. Exit VR, Apply, then Save Blender File. Save confirmation depends on the actual Blender save result. File load/Undo invalidates old live authority; prepare and calibrate again.

## Acceptance sequence

All eight implementations and software checks precede physical trials. Follow [the phase-by-phase handoff](execution/HARDWARE-HANDOFF.md). Runtime compatibility, stereo readability, controller reach, seated use, accuracy, tracker attachment/calibration and comfort remain unverified until those observations pass.
