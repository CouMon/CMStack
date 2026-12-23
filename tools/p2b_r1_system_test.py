"""Provision a disposable System Admin SQLite app and run its R1 browser spec."""

from __future__ import annotations

import argparse
import atexit
import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "examples/system-admin"
PYTHON = APP / ".venv/Scripts/python.exe"
EVIDENCE = (
    ROOT
    / "reports/p2b-r1/system-final-20261217"
    / f"run-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:8]}"
)
USERNAME = "r1-admin"
PASSWORD = "R1-Synthetic-Admin-Password!"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def ready(url: str, timeout: float = 40) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url + "/health/ready", timeout=1) as response:
                return response.status == 200
        except (OSError, urllib.error.URLError, http.client.HTTPException):
            time.sleep(0.2)
    return False


def record_cleanup_state(
    result_path: Path,
    result: dict[str, object],
    temporary_directory: Path,
    database: Path,
    credentials_file: Path,
    process_state: dict[str, object],
) -> None:
    database_exists = database.is_file()
    temporary_directory_exists = temporary_directory.exists()
    credentials_exist = credentials_file.exists()
    server_terminated = process_state.get("api_server_terminated")
    result.update(
        runner_pid=os.getpid(),
        temporary_directory=str(temporary_directory),
        temporary_directory_exists=temporary_directory_exists,
        database_path=str(database),
        database_removed=not database_exists,
        database_size_bytes_after_cleanup=(database.stat().st_size if database_exists else 0),
        temporary_credentials_removed=not credentials_exist,
        api_server_pid=process_state.get("api_server_pid"),
        api_server_terminated=server_terminated,
        api_server_exit_code=process_state.get("api_server_exit_code"),
        api_server_stop_tree_exit_code=process_state.get("api_server_stop_tree_exit_code"),
        cleanup_status="failed" if temporary_directory_exists else "removed",
    )
    if (
        temporary_directory_exists
        or database_exists
        or credentials_exist
        or server_terminated is False
    ):
        result["status"] = "FAIL"
        result["cleanup_failure"] = {
            "temporary_directory_retained": temporary_directory_exists,
            "synthetic_credentials_retained": credentials_exist,
            "synthetic_database_retained": database_exists,
            "api_server_still_running": server_terminated is False,
        }
    try:
        result_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    except OSError as exc:
        print(f"Could not write final cleanup report: {exc}", file=sys.stderr)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--hold-for-runtime", action="store_true")
    parser.add_argument("--test-grep", help="Run only Playwright tests matching this title expression")
    parser.add_argument("--hold-for-resource-audit", action="store_true")
    parser.add_argument(
        "--static-dir",
        type=Path,
        help="Serve an isolated production dist instead of the app web/dist",
    )
    arguments = parser.parse_args()
    if arguments.static_dir is not None and not arguments.static_dir.is_dir():
        raise SystemExit(f"Static directory does not exist: {arguments.static_dir}")
    if not PYTHON.is_file():
        raise SystemExit(f"Application Python environment is missing: {PYTHON}")
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    result: dict[str, object] = {
        "status": "RUNNING",
        "scope": "System Admin browser R1 against fresh disposable SQLite and synthetic account",
        "database": "Temporary SQLite file outside the project; removed after test run",
        "trace": "off",
        "commands": [],
    }
    log_path = EVIDENCE / "browser-r1.log"
    result_path = EVIDENCE / "browser-r1-result.json"
    with tempfile.TemporaryDirectory(prefix="cmstack-system-admin-r1-") as temporary:
        temporary_directory = Path(temporary)
        database = temporary_directory / "system-admin.sqlite"
        credentials_file = temporary_directory / "synthetic-browser-credentials.json"
        runtime_done = temporary_directory / "runtime-measurement.done"
        resource_audit_done = temporary_directory / "browser-resource-audit.done"
        process_state: dict[str, object] = {
            "api_server_pid": None,
            "api_server_terminated": None,
            "api_server_exit_code": None,
        }
        atexit.register(
            record_cleanup_state,
            result_path,
            result,
            temporary_directory,
            database,
            credentials_file,
            process_state,
        )
        port = free_port()
        base_url = f"http://127.0.0.1:{port}"
        environment = os.environ.copy()
        environment.update(
            {
                "CM_ENV": "test",
                "CM_DATABASE_URL": f"sqlite:///{database.as_posix()}",
                "CM_SQLITE_JOURNAL": "DELETE",
                "CM_ORIGIN": base_url,
                "CM_APP_ID": "system_admin_r1",
                "CM_ACCOUNT_PASSWORD": PASSWORD,
                "CM_MODULES": "auth,users,rbac,menus,configuration,dictionaries,audit",
            }
        )
        credentials_file.write_text(
            json.dumps({"username": USERNAME, "password": PASSWORD}) + "\n",
            encoding="utf-8",
        )
        for key in ("PYTHONPATH", "CM_WEB_CREDENTIALS", "CM_SECRET_KEY"):
            environment.pop(key, None)

        with log_path.open("w", encoding="utf-8") as log:
            commands = [
                [str(PYTHON), "-m", "cmstack.cli", "migrate"],
                [
                    str(PYTHON),
                    "-m",
                    "cmstack.cli",
                    "account",
                    "--username",
                    USERNAME,
                    "--role",
                    "admin",
                ],
            ]
            for command in commands:
                result["commands"].append(command)
                try:
                    process = subprocess.run(
                        command,
                        cwd=APP,
                        env=environment,
                        stdin=subprocess.DEVNULL,
                        stdout=log,
                        stderr=subprocess.STDOUT,
                        check=False,
                        timeout=120,
                    )
                except subprocess.TimeoutExpired:
                    result.update(
                        status="FAIL",
                        failure=f"Provisioning command exceeded its 120-second limit: {command!r}",
                        database_removal="TemporaryDirectory cleanup in finally",
                        temporary_credentials_removal="TemporaryDirectory cleanup in finally",
                    )
                    result_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
                    return 124
                log.flush()
                if process.returncode:
                    result.update(
                        status="FAIL",
                        failure=f"Provisioning command exited {process.returncode}",
                    )
                    result_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
                    return process.returncode

            result["database_exists_after_migrations"] = database.is_file()
            port = free_port()
            base_url = f"http://127.0.0.1:{port}"
            environment["CM_ORIGIN"] = base_url
            environment["CM_WEB_URL"] = base_url
            environment["CM_WEB_USERNAME"] = USERNAME
            environment["CM_WEB_PASSWORD"] = PASSWORD
            environment["CM_WEB_EVIDENCE"] = str(EVIDENCE)
            environment["CM_WEB_REPORT"] = str(EVIDENCE / "browser-r1-playwright.json")
            server_command = [
                str(PYTHON),
                "-m",
                "cmstack.cli",
                "serve",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--no-access-log",
            ]
            if arguments.static_dir is not None:
                server_command.extend(["--static", str(arguments.static_dir.resolve())])
            result["static_dir"] = (
                str(arguments.static_dir.resolve())
                if arguments.static_dir is not None
                else "web/dist (application config)"
            )
            result["commands"].append(server_command)
            server = subprocess.Popen(
                server_command,
                cwd=APP,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
            process_state["api_server_pid"] = server.pid
            config_file = ROOT / f".p2b-r1-playwright-{os.getpid()}.config.mjs"
            try:
                if not ready(base_url):
                    result.update(status="FAIL", failure="Fresh SQLite app did not become ready")
                else:
                    config_file.write_text(
                        """
import { defineConfig } from '@playwright/test'
export default defineConfig({
  testDir: './tests/browser-system',
  testMatch: process.env.CM_WEB_TEST_GREP ? 'system-admin*.spec.ts' : 'system-admin-r1.spec.ts',
  workers: 1,
  retries: 0,
  outputDir: process.env.CM_WEB_EVIDENCE + '/playwright-output',
  reporter: [
    ['list'],
    ['json', { outputFile: process.env.CM_WEB_REPORT }],
  ],
  use: {
    channel: 'chromium',
    baseURL: process.env.CM_WEB_URL,
    actionTimeout: 10_000,
    navigationTimeout: 15_000,
    trace: 'off',
  },
})
""".strip()
                        + "\n",
                        encoding="utf-8",
                    )
                    browser_command = [
                        shutil.which("pnpm.cmd" if os.name == "nt" else "pnpm") or "pnpm",
                        "exec",
                        "playwright",
                        "test",
                        "--config",
                        str(config_file),
                        "--trace=off",
                    ]
                    if arguments.test_grep:
                        browser_command.extend(["--grep", arguments.test_grep])
                    result["commands"].append(browser_command)
                    browser_environment = environment.copy()
                    browser_environment["CM_WEB_BASE_URL"] = base_url
                    if arguments.test_grep:
                        browser_environment["CM_WEB_TEST_GREP"] = arguments.test_grep
                    browser_environment.pop("CM_ORIGIN", None)
                    try:
                        process = subprocess.run(
                            browser_command,
                            cwd=ROOT,
                            env=browser_environment,
                            stdin=subprocess.DEVNULL,
                            stdout=log,
                            stderr=subprocess.STDOUT,
                            check=False,
                            timeout=900,
                        )
                        exit_code = process.returncode
                    except subprocess.TimeoutExpired:
                        exit_code = 124
                        result.update(
                            status="FAIL",
                            failure="Playwright command exceeded its 900-second runner limit",
                        )
                    log.flush()
                    result.update(
                        status="PASS" if exit_code == 0 else "FAIL",
                        exit_code=exit_code,
                        playwright_exit_code=exit_code,
                        base_url=base_url,
                        server_pid=server.pid,
                        server_lifetime="Browser run plus up to 300 seconds for runtime measurement",
                        database_removal=(
                            "Exact synthetic SQLite file unlinked after runtime sampling; "
                            "temporary directory cleanup verified"
                        ),
                    )
                    result_path.write_text(
                        json.dumps(result, indent=2) + "\n",
                        encoding="utf-8",
                    )
                    if arguments.hold_for_runtime or arguments.hold_for_resource_audit:
                        hold_kind = "runtime" if arguments.hold_for_runtime else "resource_audit"
                        completion_marker = (
                            runtime_done if arguments.hold_for_runtime else resource_audit_done
                        )
                        details = {
                            f"{hold_kind}_base_url": base_url,
                            "credentials_file": str(credentials_file),
                            f"{hold_kind}_completion_marker": str(completion_marker),
                            "result_file": str(result_path),
                        }
                        print(json.dumps(details), flush=True)
                        deadline = time.monotonic() + 300
                        while time.monotonic() < deadline and not completion_marker.exists():
                            time.sleep(0.5)
                        if arguments.hold_for_runtime:
                            result["runtime_measurement_completed"] = completion_marker.exists()
                        else:
                            result["resource_audit_completed"] = completion_marker.exists()
            finally:
                config_file.unlink(missing_ok=True)
                if os.name == "nt" and server.poll() is None:
                    try:
                        stop_tree = subprocess.run(
                            ["taskkill", "/PID", str(server.pid), "/T", "/F"],
                            stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT,
                            check=False,
                            timeout=10,
                            text=True,
                        )
                        process_state["api_server_stop_tree_exit_code"] = stop_tree.returncode
                        if stop_tree.returncode:
                            process_state["api_server_stop_tree_output"] = stop_tree.stdout.strip()
                    except (OSError, subprocess.TimeoutExpired) as exc:
                        process_state["api_server_stop_tree_error"] = str(exc)
                elif server.poll() is None:
                    server.terminate()
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait(timeout=10)
                process_state["api_server_terminated"] = server.poll() is not None
                process_state["api_server_exit_code"] = server.returncode
                try:
                    credentials_file.unlink(missing_ok=True)
                except OSError as exc:
                    result["credential_cleanup_error"] = str(exc)
                    result["status"] = "FAIL"
                try:
                    database.unlink(missing_ok=True)
                except OSError as exc:
                    result["database_cleanup_error"] = str(exc)
                    result["status"] = "FAIL"
                log.flush()
        # The atexit finalizer records state after TemporaryDirectory cleanup,
        # including early provisioning returns from inside the context.
    print(json.dumps({"result_file": str(result_path), "status": result["status"]}), flush=True)
    result_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return int(result.get("exit_code", 1 if result["status"] == "FAIL" else 0))


if __name__ == "__main__":
    sys.exit(main())
