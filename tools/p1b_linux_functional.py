"""Reuse the release harness for an isolated P1-B dual-database test cluster."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace
from xml.etree import ElementTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.bench.linux import Run, postgres_bindir


def main():
    root = Path.cwd()
    args = SimpleNamespace(profile="standard", level="l1", apps=1, shared=False,
                           minimum=False, pin_api=True, run_user="coomeng", base_port=49100)
    run = Run(args, 1)
    folder = root / "reports/p1b/linux-functional"
    folder.mkdir(parents=True, exist_ok=True)
    os.chown(folder, run.identity.pw_uid, run.identity.pw_gid)
    connection = None
    result = {"status": "ERROR", "paid_provider_calls": 0}
    try:
        test_python = root / ".test-venv/bin/python"
        site = Path(subprocess.check_output([
            test_python, "-c", "import sysconfig; print(sysconfig.get_paths()['purelib'])",
        ], text=True).strip()).resolve()
        if not site.is_relative_to((root / ".test-venv").resolve()):
            raise RuntimeError("Functional tests require the dedicated installed environment")
        wheels = sorted((root / "automation-independent/vendor").glob("*.whl"))
        if not wheels:
            raise RuntimeError("Functional test wheel provenance is missing")
        for wheel in wheels:
            with zipfile.ZipFile(wheel) as archive:
                for name in archive.namelist():
                    if name.endswith(".py") and ".dist-info/" not in name:
                        if (site / name).read_bytes() != archive.read(name):
                            raise RuntimeError("Functional test installed wheel drift: " + name)
        result["runtime_provenance"] = {
            "status": "MATCHED_INSTALLED_WHEELS",
            "wheels": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in wheels},
        }
        run.start_slice()
        connection, port = run.database(0)
        connection.execute("CREATE DATABASE cmstack_p1b_test")
        environment = {
            **os.environ,
            "CM_P1B_POSTGRES_URL": f"postgresql+psycopg://cmstack_admin:{connection.info.password}@127.0.0.1:{port}/cmstack_p1b_test",
            "LD_LIBRARY_PATH": run.service_environment["LD_LIBRARY_PATH"],
            "PYTHONPATH": str(root),
        }
        environment["PATH"] = str(postgres_bindir(shutil.which("pg_config"))) + os.pathsep + environment["PATH"]
        with (folder / "pytest.log").open("w") as log:
            process = subprocess.run([
                "runuser", "-u", "coomeng", "--", str(root / ".test-venv/bin/python"),
                "-m", "pytest", str(root / "tests/p1b"),
                "--confcutdir=" + str(root / "tests/p1b"), "-q",
                "--junitxml=" + str(folder / "tests.xml"),
            ], cwd=root, env=environment, stdout=log, stderr=subprocess.STDOUT)
        suites = ElementTree.parse(folder / "tests.xml").getroot()
        skipped = sum(int(s.get("skipped", 0)) for s in suites.iter("testsuite"))
        result.update(status="PASS" if process.returncode == 0 and not skipped else "INCOMPLETE" if process.returncode == 0 else "FAIL",
                      exit_code=process.returncode, skipped=skipped,
                      postgres_version=connection.info.server_version)
    finally:
        if connection:
            connection.close()
        run.cleanup()
        (folder / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result))
    if result["status"] != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
