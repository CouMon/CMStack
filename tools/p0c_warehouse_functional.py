"""Run the independent generated app tests using the existing native PG setup."""

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.bench.linux import Run, postgres_bindir

root = Path.cwd()
args = argparse.Namespace(
    profile="standard",
    level="l1",
    apps=1,
    shared=False,
    minimum=False,
    pin_api=True,
    run_user="coomeng",
    base_port=38100,
)
run = Run(args, 1)
connection = None
folder = root / "reports/p0c/warehouse-functional"
folder.mkdir(parents=True, exist_ok=True)
os.chown(folder, run.identity.pw_uid, run.identity.pw_gid)
result = {
    "status": "ERROR",
    "scope": "Independent wheel application SQLite and PostgreSQL functional/recovery tests",
}
try:
    run.start_slice()
    connection, port = run.database(0)
    connection.execute("CREATE DATABASE warehouse_test")
    env = {
        **os.environ,
        "CM_WAREHOUSE_TEST_POSTGRES_URL": f"postgresql+psycopg://cmstack_admin:{connection.info.password}@127.0.0.1:{port}/warehouse_test",
        "LD_LIBRARY_PATH": run.service_environment["LD_LIBRARY_PATH"],
        "PYTHONPATH": str((root / "warehouse-independent").resolve()),
    }
    native = postgres_bindir(shutil.which("pg_config"))
    env["PATH"] = str(native) + os.pathsep + env["PATH"]
    with (folder / "pytest.log").open("w") as log:
        process = subprocess.run(
            [
                "runuser",
                "-u",
                "coomeng",
                "--",
                str(root / ".test-venv/bin/python"),
                "-m",
                "pytest",
                "-q",
                str(root / "warehouse-tests"),
                "--junitxml=" + str(folder / "tests.xml"),
            ],
            cwd=root / "warehouse-independent",
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    result.update(
        status="PASS" if process.returncode == 0 else "FAIL",
        exit_code=process.returncode,
        postgres_version=connection.info.server_version,
    )
finally:
    if connection:
        connection.close()
    run.cleanup()
    (folder / "result.json").write_text(json.dumps(result, indent=2) + "\n")
print(json.dumps(result))
