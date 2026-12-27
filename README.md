# Blender VR WorkSpace

**Studio preview 0.4.0-alpha.1 · Blender 5.2+ · GPL-3.0-or-later**

The local Studio preview adds a controller palette for Grease Pencil, mesh brushes, modeling, keys, camera and bone takes, materials, OBJ placement and versioned project saves. Start with **Create Studio Lantern → Enter Studio VR** in the 3D View sidebar. See [Studio instructions and limits](docs/USER-GUIDE.md). The published 0.3.0 Alpha is the baseline for the original workflows below.

Stage a scene, draw a cue, block out movement and record a camera or puppet take in Blender. Blender VR WorkSpace uses Blender's OpenXR session. You prepare objects on the desktop, work with them in VR and review takes before applying them to the scene.

**Test on a scratch scene.** Desktop checks passed on Windows x64 with Blender 5.2.2 LTS. Headset controls, stereo feedback, comfort and live tracker accuracy still need physical testing.

## Install one edition

For the experimental build choose `Blender-VR-WorkSpace-Core-0.4.0-alpha.1.zip` or `Blender-VR-WorkSpace-Extended-0.4.0-alpha.1.zip` from the local build output. Both include Studio. Only Extended includes the optional integrations. Neither edition has completed headset testing.

In the **v0.3.0 Alpha** GitHub release, choose one of the two extension ZIPs. Leave it zipped. Use **Blender Preferences → Install from Disk** and select the file. GitHub's automatic source archives do not install as extensions.

| Choose | Download | Includes |
|---|---|---|
| Core | `Blender-VR-WorkSpace-Core-v0.3.0.zip` | All native workflows, with no integration modules |
| Extended | `Blender-VR-WorkSpace-Extended-v0.3.0.zip` | Core plus five optional desktop tools |

Both editions register as `bvr_workspatial`. Save your work, remove the previous edition and restart Blender before switching.

## Try a shot

1. In a new file, open **3D View → Sidebar → Blender VR WorkSpace**.
2. Choose **Shape & Dress → Stage and shape → Create Shot Fixture**.
3. Click **Prepare Selected Working Set**. Preview an extrusion on a cube and cancel it. Try again, apply it and check Undo.
4. Follow the [walkthrough](docs/USER-GUIDE.md) to prepare the other workflows or start a headset trial.

| Workspace | Tasks |
|---|---|
| Shape & Dress | Place, aim or grab props. Extrude one face, sculpt a local dab or draw a Grease Pencil cue. |
| Animate & Frame | Set two editable poses or record camera movement. Review the take before adding it to the timeline. |
| Rehearse & Capture | Rehearse object or reference-rig puppetry. Try experimental six-role motion capture on supported hardware. |

In **Extended**, open **Integration Manager**, clear **Core only** and enable individual tools. Round a face, flatten a patch, simplify a cue, copy a recorded tracker action to a camera or import a BVH file. These tools run on the desktop between sessions. External recording software is separate.

See [compatibility and limitations](docs/COMPATIBILITY.md) and the [headset checklist](docs/execution/HARDWARE-HANDOFF.md). Native Vive body roles require a compatible Blender 5.3+ build and devices. The motion checks used synthetic input.

## License

Blender VR WorkSpace is distributed under the [GNU GPL](LICENSE), version 3 or later. Extended contains selected functions from LoopTools and Simplify Curves+. Its ZIP includes the source, notices and pinned file identities.

<!-- repository-only -->
## Release and development

[Downloads and checksums](dist/README.md) · [Alpha release notes](docs/releases/v0.3.0-alpha.md) · [Third-party notices](third_party/EXTENDED-NOTICES.md)

From a clean checkout, use Python 3.11+ with a writable project directory. The following commands run the Python tests and build both installers. The builder refuses to overwrite an existing ZIP.

```powershell
# [PowerShell]
python -B scripts/verify_contracts.py
python -B scripts/package_addon.py --edition Core --output dist/Blender-VR-WorkSpace-Core-0.4.0-alpha.1.zip
python -B scripts/package_addon.py --edition Extended --output dist/Blender-VR-WorkSpace-Extended-0.4.0-alpha.1.zip
```

Blender checks use the scripts in `scripts/`. Run only in an isolated factory profile. The foreground scripts save scratch files and exit Blender automatically.
<!-- /repository-only -->
