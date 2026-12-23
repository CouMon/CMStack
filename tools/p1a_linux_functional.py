"""Dedicated P1-A PostgreSQL cluster; exercise installed packages on both databases."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.bench.linux import Run, postgres_bindir

root = Path.cwd()
args = SimpleNamespace(
    profile="standard",
    level="l1",
    apps=1,
    shared=False,
    minimum=False,
    pin_api=True,
    run_user="coomeng",
    base_port=48100,
)
run = Run(args, 1)
folder = root / "reports/p1a/linux-functional"
folder.mkdir(parents=True, exist_ok=True)
os.chown(folder, run.identity.pw_uid, run.identity.pw_gid)
connection = None
result = {"status": "ERROR"}
try:
    run.start_slice()
    connection, port = run.database(0)
    connection.execute("CREATE DATABASE cmstack_p1a_test")
    environment = {
        **os.environ,
        "CM_SYSTEM_APP": str(root / "system-independent"),
        "CM_P1A_POSTGRES_URL": f"postgresql+psycopg://cmstack_admin:{connection.info.password}@127.0.0.1:{port}/cmstack_p1a_test",
        "LD_LIBRARY_PATH": run.service_environment["LD_LIBRARY_PATH"],
    }
    environment.pop("PYTHONPATH", None)
    environment["PATH"] = (
        str(postgres_bindir(shutil.which("pg_config"))) + os.pathsep + environment["PATH"]
    )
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
                str(root / "tests/p1a"),
                "--confcutdir=" + str(root / "tests/p1a"),
                "-q",
                "--junitxml=" + str(folder / "tests.xml"),
            ],
            cwd=root / "system-independent",
            env=environment,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    result.update(
        status="PASS" if process.returncode == 0 else "FAIL",
        exit_code=process.returncode,
        postgres_version=connection.info.server_version,
        scope="Installed official modules; dedicated SQLite/PostgreSQL, authorization and recovery",
    )
finally:
    if connection:
        connection.close()
    run.cleanup()
    (folder / "result.json").write_text(json.dumps(result, indent=2) + "\n")
print(json.dumps(result))
