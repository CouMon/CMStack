"""Compatibility checks of lightweight reference auth in separate test equipment."""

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
    base_port=49100,
)
run = Run(args, 1)
folder = root / "reports/p1a/linux-core-compatibility"
folder.mkdir(parents=True, exist_ok=True)
os.chown(folder, run.identity.pw_uid, run.identity.pw_gid)
connection = None
result = {"status": "ERROR"}
try:
    run.start_slice()
    connection, port = run.database(0)
    connection.execute("CREATE DATABASE cmstack_test")
    env = {
        **os.environ,
        "CM_TEST_POSTGRES_URL": f"postgresql+psycopg://cmstack_admin:{connection.info.password}@127.0.0.1:{port}/cmstack_test",
        "LD_LIBRARY_PATH": run.service_environment["LD_LIBRARY_PATH"],
    }
    env.pop("PYTHONPATH", None)
    env["PATH"] = str(postgres_bindir(shutil.which("pg_config"))) + os.pathsep + env["PATH"]
    with (folder / "pytest.log").open("w") as log:
        result_code = subprocess.run(
            [
                "runuser",
                "-u",
                "coomeng",
                "--",
                str(root / ".reference-test-venv/bin/python"),
                "-m",
                "pytest",
                "tests",
                "-q",
                "--junitxml=" + str(folder / "tests.xml"),
            ],
            cwd=root / "reference-check",
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        ).returncode
    result = {
        "status": "PASS" if result_code == 0 else "FAIL",
        "exit_code": result_code,
        "postgres_version": connection.info.server_version,
        "scope": "Six existing lightweight auth/security/concurrency/recovery suites, SQLite and PostgreSQL; separate reference wheel environment",
    }
finally:
    if connection:
        connection.close()
    run.cleanup()
    (folder / "result.json").write_text(json.dumps(result, indent=2) + "\n")
print(json.dumps(result))
