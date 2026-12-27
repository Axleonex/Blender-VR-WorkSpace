"""Reproducible local packaging. Contract bundles are NOT installable addons."""
import argparse
import ast
import hashlib
import json
import pathlib
import tomllib
import zipfile

PACKAGE = "bvr_workspatial"


def source_files(root):
    root = pathlib.Path(root).resolve()
    base = root / PACKAGE
    if not base.is_dir() or base.is_symlink():
        raise ValueError("Missing real package directory")
    files = []
    for p in sorted(base.rglob("*")):
        if p.is_symlink():
            raise ValueError("Symlink refused: " + str(p))
        if p.is_file() and p.suffix in (".py", ".toml"):
            if "__pycache__" in p.parts:
                continue
            if root not in p.resolve().parents:
                raise ValueError("Path leaves workspace")
            if p.suffix == ".py":
                compile(p.read_bytes(), str(p), "exec")
            files.append(p)
    return files


def fingerprint(root, files):
    root = pathlib.Path(root).resolve()
    return fingerprint_entries((p.relative_to(root).as_posix(),p.read_bytes()) for p in files)


def fingerprint_entries(entries):
    # Keep the existing project separator identical for staged files and ZIP payloads.
    digest = hashlib.sha256()
    for name,payload in entries:
        digest.update(name.encode() + b"\\0")
        digest.update(payload)
    return digest.hexdigest()


def write_zip(output, entries):
    output = pathlib.Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        raise FileExistsError("Refusing to overwrite archive: " + str(output))
    with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, payload in sorted(entries):
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, payload)
    return hashlib.sha256(output.read_bytes()).hexdigest()


def require_expansion_evidence(root, state, source_hash):
    """An expanded ZIP may only carry a qualified label for observed results."""
    record = state.get("expansion") or {}
    if record.get("qualified_source_sha256") != source_hash:
        raise ValueError("Missing or stale expansion source evidence")
    expected = ("R1","R2","R3","R4","T1","T2","X1","X2","X4",
                "SHAPE","ANIMATE","REHEARSE","INTEGRATED")
    base = (root / "docs/evidence/expansion").resolve()
    if root not in base.parents:
        raise ValueError("Evidence must remain inside workspace")
    for key in expected:
        row = record.get("acceptance",{}).get(key,{})
        path = (root / row.get("evidence","")).resolve()
        if (row.get("passed") is not True or row.get("source_sha256") != source_hash
                or not row.get("operator") or not row.get("configuration")
                or base not in path.parents or not path.is_file() or not path.stat().st_size
                or row.get("evidence_sha256") != hashlib.sha256(path.read_bytes()).hexdigest()):
            raise ValueError("Unverified expansion evidence: " + key)


def edition_sources(root, files, edition):
    if edition not in ("Core", "Extended"):
        raise ValueError("Unknown edition")
    entries = {}
    for path in files:
        name = path.relative_to(root / PACKAGE).as_posix()
        if edition == "Core" and name.startswith("integrations/"):
            continue
        data = path.read_bytes()
        if edition == "Core":
            if name == "__init__.py":
                data = data.replace(b'EDITION = "Extended"', b'EDITION = "Core"')
            elif name == "blender_manifest.toml":
                data = data.replace(b'Blender VR WorkSpace Extended', b'Blender VR WorkSpace Core').replace(
                    b'Import motion files and save', b'Save')
        entries[name] = data
    if "workspace.py" in entries:
        if f'EDITION = "{edition}"'.encode() not in entries["__init__.py"]:
            raise ValueError("Edition marker mismatch")
        if edition == "Extended":
            for part in ("__init__", "manager", "actions", "vendor"):
                if f"integrations/{part}.py" not in entries:
                    raise ValueError("Missing integration module " + part)
            lock = json.loads((root / "third_party/extended.lock.json").read_bytes())
            if hashlib.sha256(entries["integrations/vendor.py"]).hexdigest() != lock["vendor_sha256"]:
                raise ValueError("Third-party source differs from the lock")
    return entries, fingerprint_entries((PACKAGE+"/"+k,v) for k,v in entries.items())


def build(root, output, contracts_only=False, qualified=False, staging=False, edition="Core"):
    root = pathlib.Path(root).resolve()
    output = pathlib.Path(output).resolve()
    if root not in output.parents:
        raise ValueError("Output must remain inside workspace")
    files = source_files(root)
    sources, source_hash = edition_sources(root, files, edition)
    if contracts_only:
        entries = [(PACKAGE + "/" + name, payload) for name, payload in sources.items()
                   if name.endswith(".py")]
        entries.append(("README.txt", (
            "Blender VR WorkSpace provisional contract source bundle.\\n"
            "NOT an installable Blender addon or a qualified VR release.\\n"
            "Native XR, transactions, rig preview and hardware gates remain pending.\\n"
            "Source fingerprint: " + source_hash + "\\n").replace("\\n", "\n").encode()))
    else:
        # A public checkout can build an alpha without private trial records.
        state = {}
        if qualified:
            tracker = root / "docs/execution/STATE.json"
            if not tracker.is_file():
                raise ValueError("Qualified packaging requires a local acceptance record")
            state = json.loads(tracker.read_bytes())
        last_phase = 5 if staging else 8
        if qualified and not all(
                state["phases"].get(str(i), {}).get("gate_passed", False)
                for i in range(1, last_phase + 1)):
            raise ValueError("Qualified packaging requires all eight actual gates"
                             if not staging else "Qualified staging requires five actual gates")
        if qualified and state.get("qualified_source_sha256") != source_hash:
            raise ValueError("Qualification evidence must match this source fingerprint")
        if qualified and (root / PACKAGE / "workspace.py").is_file():
            if staging:
                raise ValueError("An expanded extension cannot use staging-only qualification")
            require_expansion_evidence(root,state,source_hash)
        module_tree = ast.parse((root / PACKAGE / "__init__.py").read_text())
        functions = {node.name for node in module_tree.body if isinstance(
            node, (ast.FunctionDef, ast.AsyncFunctionDef))}
        if not {"register", "unregister"} <= functions:
            raise ValueError("Native addon shell not implemented; use --contracts-only")
        manifest_path = root / PACKAGE / "blender_manifest.toml"
        manifest = tomllib.loads(manifest_path.read_text())
        if manifest.get("id") != PACKAGE or manifest.get("type") != "add-on":
            raise ValueError("Wrong addon manifest identity")
        if not manifest.get("license") or not manifest.get("blender_version_min"):
            raise ValueError("Manifest provenance/minimum missing")
        for required in ("LICENSE", "README.md", "docs/USER-GUIDE.md",
                         "docs/COMPATIBILITY.md", "docs/execution/HARDWARE-HANDOFF.md"):
            if not (root / required).is_file():
                raise ValueError("Missing distribution document: " + required)
        # A Blender extension archive has the manifest and module at its root.
        entries = list(sources.items())
        if edition == "Extended":
            for name in ("third_party/extended.lock.json","third_party/EXTENDED-NOTICES.md"):
                entries.append((name, (root / name).read_bytes()))
        if qualified and state.get("editions",{}).get(edition,{}).get("qualified_source_sha256") != source_hash:
            raise ValueError("Missing edition qualification")
        # The final developer section links to files outside the installed extension.
        readme = (root / "README.md").read_text(encoding="utf-8")
        readme = readme.partition("<!-- repository-only -->")[0].rstrip() + "\n"
        entries.append(("README.md", readme.encode()))
        entries += [(name, (root / name).read_bytes()) for name in (
            "LICENSE", "docs/USER-GUIDE.md", "docs/COMPATIBILITY.md")]
        for name in ("docs/execution/HARDWARE-HANDOFF.md",):
            entries.append((name, (root / name).read_bytes()))
        entries.append(("SOURCE-MANIFEST.json", json.dumps({
            "package_source_sha256": source_hash,
            "hardware_qualified": qualified,
            "edition": edition,
            "files": {name:hashlib.sha256(payload).hexdigest() for name,payload in sources.items()}
        }, indent=2).encode()))
        lock = root / "third_party/tracking-toolkit.lock.json"
        if lock.exists():
            entries.append(("third_party/tracking-toolkit.lock.json", lock.read_bytes()))
        license_path = root / "third_party/tracking-toolkit-LICENSE.txt"
        if license_path.exists():
            entries.append(("third_party/tracking-toolkit-LICENSE.txt", license_path.read_bytes()))
    artifact_hash = write_zip(output, entries)
    return {"kind": ("provisional-contract-source" if contracts_only else
                     ("qualified-" if qualified else "unqualified-candidate-") +
                     ("staging-addon" if staging else "expanded-addon")),
            "source_sha256": source_hash, "archive_sha256": artifact_hash,
            "source_file_count": len(sources), "path": str(output), "edition": edition,
            "hardware_qualified": qualified and not contracts_only}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", default=str(pathlib.Path(__file__).parents[1]))
    parser.add_argument("--output", required=True)
    parser.add_argument("--contracts-only", action="store_true")
    parser.add_argument("--qualified", action="store_true")
    parser.add_argument("--staging", action="store_true")
    parser.add_argument("--edition", choices=("Core","Extended"), default="Core")
    args = parser.parse_args()
    print(json.dumps(build(args.workspace, args.output, args.contracts_only, args.qualified, args.staging, args.edition), indent=2))


if __name__ == "__main__":
    main()
