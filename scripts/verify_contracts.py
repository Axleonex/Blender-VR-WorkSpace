"""Run every provisional pure suite; never substitute these for native gates."""
import hashlib
import json
import pathlib
import re
import subprocess
import sys
import uuid


def source_identity(root):
    digest = hashlib.sha256()
    inventory = {}
    for directory in ("bvr_workspatial", "tests", "probes", "scripts"):
        for p in sorted((root / directory).rglob("*.py")):
            if "__pycache__" in p.parts:
                continue
            payload = p.read_bytes()
            compile(payload, str(p), "exec")
            relative = p.relative_to(root).as_posix()
            inventory[relative] = hashlib.sha256(payload).hexdigest()
            digest.update(relative.encode() + b"\\0" + payload)
    return digest.hexdigest(), inventory


def run(root):
    root = pathlib.Path(root).resolve()
    identity, sources = source_identity(root)
    suites = []
    for rel in ("tests", "tests/capture", "tests/mocap", "tests/puppetry"):
        directory = root / rel
        if not directory.is_dir():
            raise ValueError("Missing planned pure suite " + rel)
        command = [sys.executable, "-m", "unittest", "discover", "-s", rel, "-v"]
        result = subprocess.run(command, cwd=root, text=True, capture_output=True)
        output = result.stdout + result.stderr
        match = re.search(r"Ran (\d+) tests?", output)
        count = int(match.group(1)) if match else 0
        suites.append({"suite": rel, "command": command, "exit_code": result.returncode,
                       "tests": count, "passed": result.returncode == 0 and count > 0,
                       "output": output})
    identity_after, _ = source_identity(root)
    report = {"schema": 1, "run_id": "bvr-workspatial-20261010-01",
              "python": sys.version, "source_sha256": identity,
              "source_stable_during_checks": identity == identity_after,
              "source_files": sources, "suites": suites,
              "total_tests": sum(s["tests"] for s in suites),
              "passed": identity == identity_after and all(s["passed"] for s in suites),
              "native_blender_verified": False, "hardware_verified": False}
    destination = root / "docs/evidence/software"
    destination.mkdir(parents=True, exist_ok=True)
    previous = destination / "RESULTS.json"
    runs = destination / "runs"
    runs.mkdir(exist_ok=True)
    if previous.exists():
        old = json.loads(previous.read_text())
        old_id = old.get("verification_attempt_id", str(uuid.uuid4()))
        archive = runs / (old_id + ".json")
        if not archive.exists():
            archive.write_text(json.dumps(old, indent=2) + "\n")
    report["verification_attempt_id"] = str(uuid.uuid4())
    (runs / (report["verification_attempt_id"] + ".json")).write_text(
        json.dumps(report, indent=2) + "\n")
    previous.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: v for k, v in report.items()
                      if k not in ("source_files", "suites")}, indent=2))
    for suite in suites:
        print(suite["suite"], suite["tests"], "PASS" if suite["passed"] else "FAIL")
        if not suite["passed"]:
            print(suite["output"])
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(run(pathlib.Path(__file__).parents[1]))
