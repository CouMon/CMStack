"""Run existing Linux regression tests against a new temporary PostgreSQL cluster."""

import argparse
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
from tools.bench.linux import Run, postgres_bindir

args = argparse.Namespace(
    profile="standard",
    level="l1",
    apps=1,
    shared=False,
    minimum=False,
    pin_api=True,
    run_user="coomeng",
    base_port=37100,
)
with socket.socket() as probe:
    probe.bind(("127.0.0.1", args.base_port + 100))
run = Run(args, 1)
connection = None
result = {
    "scope": "Linux existing functional tests, isolated SQLite and PostgreSQL",
    "status": "ERROR",
}
try:
    run.verify_runtime()
    run.start_slice()
    connection, port = run.database(0)
    connection.execute("CREATE DATABASE cmstack_test")
    environment = os.environ.copy()
    environment.update(
        CM_TEST_POSTGRES_URL=f"postgresql+psycopg://cmstack_admin:{connection.info.password}@127.0.0.1:{port}/cmstack_test",
        LD_LIBRARY_PATH=run.service_environment["LD_LIBRARY_PATH"],
    )
    native = postgres_bindir(
        Path(shutil.which('pg_config'))
    )
    environment["PATH"] = str(native) + os.pathsep + environment["PATH"]
    tests = [
        "test_reference.py",
        "test_concurrency.py",
        "test_contract_security.py",
        "test_runtime_edges.py",
        "test_session_admission.py",
        "test_recovery.py",
        "test_p0c_modules.py",
    ]
    folder = Path("reports/p0c/linux-functional-final")
    folder.mkdir(parents=True, exist_ok=True)
    os.chown(folder, run.identity.pw_uid, run.identity.pw_gid)
    with (folder / "pytest.log").open("w") as log:
        completed = subprocess.run(
            [
                "runuser",
                "-u",
                args.run_user,
                "--",
                str(Path(".test-venv/bin/python").absolute()),
                "-m",
                "pytest",
                "-q",
                *["tests/" + name for name in tests],
                "--junitxml=" + str(folder / "linux-functional.xml"),
            ],
            env=environment,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    result.update(
        status="PASS" if completed.returncode == 0 else "FAIL",
        exit_code=completed.returncode,
        runtime_provenance=run.report["runtime_provenance"],
        postgres_version=connection.info.server_version,
        tests={
            str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in Path("tests").glob("*.py")
        },
        test_equipment="Separate regression venv and temporary PostgreSQL cluster, outside measured application cgroups.",
    )
finally:
    if connection is not None:
        connection.close()
    run.cleanup()
    Path("reports/p0c/linux-functional-final/result.json").write_text(
        json.dumps(result, indent=2) + "\n"
    )
print(json.dumps(result))
