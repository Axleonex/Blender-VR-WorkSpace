# Headset testing checklist · v0.3.0 Alpha

Test one phase at a time with a disposable scene. Stop if movement is unexpected or uncomfortable. Save a copy of any work you want to keep before starting.

## Starting facts

Software checks used Blender 5.2.2 LTS d13f752e3b9c on Windows x64. No headset and runtime combination has passed physical testing. Native Vive body roles need a compatible Blender 5.3+ build.

At the start of physical acceptance record exact headset/controllers, tracker layout, host/GPU, build hash, runtime/version/manifest and candidate ZIP/source hashes. Use factory-startup scratch fixtures. Never substitute synthetic movement for a physical observation.

Use the [compatibility matrix](../COMPATIBILITY.md) to identify each test setup. Redact machine names, user paths and serial numbers before sharing a report.

## Ordered observations

| Phase | Headset task and evidence |
|---|---|
| 1 Runtime feasibility | Start/stop/restart the Blender-owned session; verify each physical hand, button edge, action ownership, stereo marker, coordinates/scene units and two viewer scales. Record unknown fields and session conflicts. |
| 2 Prepared safe edit core | Prepare a scratch object; select, preview, Apply once, Cancel, Undo. Repeat activation/release and rejected stale source cases. Check stereo feedback is legible and timers/resources clean up. |
| 3 Staging and precise controls | Three props and camera: Place/Aim/Free Grab, exact nudges, both single-controller modes, two scales and seated reach. Predeclare transform tolerances; record expected/observed values. |
| 4 Recovery and persistence | Interrupt/restart/recenter, edit source outside capture, park/resume and recover with fresh intent. Distinguish Applied from Saved; save/reopen; record actual service measurements and user continuation. |
| 5 Runtime qualification | Repeat the complete task for R1–R4 required rows; record installation/lifecycle and human usability. Unavailable rows remain pending; do not infer compatibility from profile names. |
| 6 Camera recording | Five-second translation/rotation take over an existing camera action; snapshot, second take, Review/Discard/Apply once, gaps, Undo and save/reopen. Observe either-controller commands and source preservation. |
| 7 Puppetry | Built-in admitted rig/object: neutral calibration, fresh rehearsal, selected control pass, reference/replacement pass, live preview, snapshot and recorded publication. Verify source preservation, timing/gaps and playback. |
| 8 Live VR mocap | T1/T2: demonstrate head/hands/waist/feet physical correspondence and mixed-system alignment; neutral offsets, live rig response, pose snapshot, continuous take, editable timeline, loss/rebind, Undo/save/reopen. Predeclare accuracy/drift/performance and usability limits. |

For each phase, record the edition, version, setup, duration, expected tolerances, observations and pass or fail reasons. Verify stereo feedback in both eyes. Distinguish inferred joints from measured tracker positions.

For Extended, repeat the trial with Core only enabled. Exit VR, use one optional tool, then prepare its output and return to VR. Verify the original is unchanged and controls still respond.

## Advancement and completion

Advance only when the previous phase passes. Repeat affected tests after a change. Track R1–R4 and T1–T2 separately.

Report any untested setup as unverified. Include reproduction steps and the exact installer hash when reporting a problem.
