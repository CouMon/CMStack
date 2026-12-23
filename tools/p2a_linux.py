"""Run only the four P1-C symlink cases on the designated Ubuntu test host."""

import argparse
import hashlib
import io
import json
import shlex
import subprocess
import sys
import zipfile
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOST = "coomeng@192.168.1.30"
CASES = [
    "test_change_guard.py::test_scope_allows_configured_paths_and_rejects_escape",
    "test_mcp_stdio.py::test_workspace_path_policy_rejects_symlink_escape",
    "test_module_generator.py::test_rejects_symlinked_destination_outside_project",
    "test_quality_design.py::test_design_bridge_rejects_symlinked_manifest_and_source_escapes",
]
WHEEL = ROOT / "dist/p2a/cmstack-0.2.3-py3-none-any.whl"

# The host only needs Python 3.11+, pytest and Pydantic. The preview wheel is
# extracted under a temporary directory and never installed into a host profile.
REMOTE = r"""
import hashlib, io, json, os, platform, subprocess, sys, tempfile, zipfile
from pathlib import Path
from xml.etree import ElementTree

def run():
    if platform.system() != 'Linux' or platform.freedesktop_os_release()['ID'] != 'ubuntu':
        return dict(status='UNVERIFIED', reason='Ubuntu required')
    with tempfile.TemporaryDirectory(prefix='cmstack-p2a-') as scratch:
        root = Path(scratch)
        with zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read())) as bundle:
            bundle.extractall(root)
        manifest = json.loads((root / 'manifest.json').read_bytes())
        for name, digest in manifest['sha256'].items():
            if hashlib.sha256((root / name).read_bytes()).hexdigest() != digest:
                return dict(status='FAIL', reason='Transfer hash mismatch')
        with zipfile.ZipFile(next(root.glob('cmstack-*.whl'))) as core:
            core.extractall(root)
        env = dict(PATH=os.environ['PATH'], HOME=scratch, TMPDIR=scratch,
                   PYTHONNOUSERSITE='1', PYTEST_DISABLE_PLUGIN_AUTOLOAD='1', PYTHONUTF8='1')
        for executable in ['python3.13', 'python3.12', 'python3.11', sys.executable]:
            try:
                probe = subprocess.run([executable, '-c', 'import sys,pytest,pydantic,cmstack; '
                    'assert sys.version_info >= (3,11) and cmstack.__version__ == "0.2.3"; '
                    'from cmstack.manifest import ModuleManifest; print(sys.version.split()[0])'],
                    env=env, cwd=root, capture_output=True)
            except FileNotFoundError:
                continue
            if probe.returncode == 0:
                break
        else:
            return dict(status='UNVERIFIED', reason='Need Python 3.11+, pytest and Pydantic 2')
        result = subprocess.run([executable, '-m', 'pytest', '--confcutdir=.', '-q',
            '--junitxml=results.xml', *manifest['cases']], cwd=root, env=env,
            capture_output=True, timeout=90)
        if not (root / 'results.xml').is_file():
            return dict(status='UNVERIFIED', reason='No test report')
        cases = {}
        for case in ElementTree.parse(root / 'results.xml').iter('testcase'):
            cases[case.get('name')] = ('FAIL' if case.find('failure') is not None or
                case.find('error') is not None else 'UNVERIFIED' if case.find('skipped') is not None
                else 'PASS')
        expected = {test.split('::')[1] for test in manifest['cases']}
        status = 'FAIL' if result.returncode or 'FAIL' in cases.values() else (
            'PASS' if set(cases) == expected and set(cases.values()) == {'PASS'} else 'UNVERIFIED')
        return dict(status=status, results=cases, python=probe.stdout.decode().strip(),
                    pytest_exit=result.returncode, ubuntu=platform.freedesktop_os_release()['VERSION_ID'])

print(json.dumps(run()))
"""


def payload():
    files = [WHEEL, *(ROOT / "tests/p1c" / case.split("::")[0] for case in CASES)]
    hashes = {file.name: hashlib.sha256(file.read_bytes()).hexdigest() for file in files}
    audit = json.loads((ROOT / "reports/p2a/wheel.json").read_bytes())
    if hashes[WHEEL.name] != audit["wheels"][WHEEL.name]["sha256"]:
        raise ValueError("Use the audited 0.2.3 wheel")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as archive:
        for file in files:
            archive.write(file, file.name)
        archive.writestr("manifest.json", json.dumps({"cases": CASES, "sha256": hashes}))
    return hashes, buf.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", type=Path, required=True, help="New local JSON evidence path")
    opts = parser.parse_args()
    compile(REMOTE, "<remote>", "exec")
    hashes, data = payload()
    report = dict(host=HOST, status="UNVERIFIED", selected=CASES, sha256=hashes, results={})
    with opts.record.open("x", encoding="utf-8") as stream:
        try:
            result = subprocess.run(
                [
                    "ssh",
                    "-T",
                    "-o",
                    "BatchMode=yes",
                    "-o",
                    "StrictHostKeyChecking=yes",
                    "-o",
                    "ConnectTimeout=6",
                    HOST,
                    "python3 -I -c " + shlex.quote(REMOTE),
                ],
                input=data,
                capture_output=True,
                timeout=120,
            )
            report["ssh_exit"] = result.returncode
            if result.returncode == 0:
                report.update(json.loads(result.stdout))
            elif b"timed out" in result.stderr.lower():
                report["reason"] = "SSH connection timed out. No test result received."
            else:
                report["reason"] = "SSH or remote interpreter unavailable"
        except (OSError, subprocess.TimeoutExpired, ValueError):
            report["reason"] = "Unable to obtain a complete remote result"
        report["checked_utc"] = datetime.now(UTC).isoformat()
        json.dump(report, stream, indent=2)
    print(report["status"], report.get("reason", report["results"]))
    return {"PASS": 0, "FAIL": 1, "UNVERIFIED": 2}[report["status"]]


if __name__ == "__main__":
    sys.exit(main())
