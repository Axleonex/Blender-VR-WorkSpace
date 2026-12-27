# Blender VR WorkSpace downloads

## v0.3.0 Alpha

Open **Releases → v0.3.0 Alpha → Assets** on GitHub. Choose **one** installer. The automatic source archives are for developers.

| File | Choose it for |
|---|---|
| `Blender-VR-WorkSpace-Core-v0.3.0.zip` | Native tools and the smallest installation |
| `Blender-VR-WorkSpace-Extended-v0.3.0.zip` | All native tools plus optional mesh, drawing and recorded motion integrations |

Compare the downloaded file with [SHA256SUMS.txt](SHA256SUMS.txt). From the downloads folder, run the appropriate command.

```powershell
# [PowerShell]
Get-FileHash -Algorithm SHA256 -LiteralPath .\Blender-VR-WorkSpace-Core-v0.3.0.zip
Get-FileHash -Algorithm SHA256 -LiteralPath .\Blender-VR-WorkSpace-Extended-v0.3.0.zip
```

Install the ZIP directly using Blender's **Install from Disk** command. Both editions use the same ID. Remove any older edition and restart Blender before switching.

[Release notes](../docs/releases/v0.3.0-alpha.md) · [User guide](../docs/USER-GUIDE.md) · [Compatibility](../docs/COMPATIBILITY.md)

Software-tested on Blender 5.2.2 LTS for Windows x64. Headset and live tracker qualification are pending.
