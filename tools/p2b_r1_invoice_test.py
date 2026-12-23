"""Run the Invoice Desk browser suite against an isolated SQLite/API instance."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from shutil import copyfile

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "examples/invoice-desk"
EVIDENCE_ROOT = ROOT / "reports/p2b-r1/invoice-desk"
USERNAME = "invoice-r1-admin"
EXPECTED_VIEWPORTS = (360, 390, 768, 1280, 1440, 1920)
EXPECTED_CASE_COUNT = 9
DEFAULT_TEST_FILE = APP / "tests/browser/invoices.spec.ts"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def root_playwright_runtime() -> dict[str, str]:
    node = shutil.which("node.exe" if os.name == "nt" else "node") or "node"
    resolved = subprocess.run(
        [node, "-p", "require.resolve('@playwright/test')"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if resolved.returncode != 0:
        raise RuntimeError("Repository-root @playwright/test could not be resolved.")
    module_path = Path(resolved.stdout.strip()).resolve(strict=True)
    node_modules = (ROOT / "node_modules").resolve(strict=True)
    try:
        module_relative = module_path.relative_to(node_modules).as_posix()
    except ValueError as error:
        raise RuntimeError("Playwright resolved outside repository-root node_modules.") from error
    manifest = json.loads((module_path.parent / "package.json").read_text(encoding="utf-8"))
    return {
        "package": "@playwright/test",
        "version": str(manifest["version"]),
        "module_path": (Path("node_modules") / module_relative).as_posix(),
        "browser_channel": "chromium",
        "runner_cwd": ".",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--static-dir",
        type=Path,
        required=True,
        help="Path to an isolated, already-built static directory. This runner never builds.",
    )
    parser.add_argument(
        "--hold-for-runtime",
        action="store_true",
        help="Keep the same synthetic SQLite/API service available for up to 300 seconds.",
    )
    parser.add_argument(
        "--hold-for-resource-audit",
        action="store_true",
        help="Keep the synthetic service available for a bounded browser resource audit.",
    )
    parser.add_argument(
        "--test-file",
        type=Path,
        help="Run one spec under tests/browser instead of the default nine-case invoice suite.",
    )
    parser.add_argument(
        "--expected-case-count",
        type=int,
        help="Expected Playwright case count; required with --test-file.",
    )
    arguments = parser.parse_args()
    test_file = (arguments.test_file or DEFAULT_TEST_FILE).resolve(strict=True)
    browser_test_root = (APP / "tests/browser").resolve(strict=True)
    try:
        test_file.relative_to(browser_test_root)
    except ValueError as error:
        raise SystemExit(f"Test file must remain inside {browser_test_root}: {test_file}") from error
    if (
        not test_file.is_file()
        or test_file.suffix != ".ts"
        or not test_file.name.endswith(".spec.ts")
    ):
        raise SystemExit(f"Test file must be an existing .spec.ts file: {test_file}")
    if arguments.test_file is not None and arguments.expected_case_count is None:
        raise SystemExit("--expected-case-count is required with --test-file.")
    expected_case_count = (
        arguments.expected_case_count
        if arguments.expected_case_count is not None
        else EXPECTED_CASE_COUNT
    )
    if expected_case_count < 1:
        raise SystemExit("--expected-case-count must be positive.")
    if arguments.test_file is None and expected_case_count != EXPECTED_CASE_COUNT:
        raise SystemExit(f"Default invoice suite has a fixed expected count of {EXPECTED_CASE_COUNT}.")
    static_dir = arguments.static_dir.resolve(strict=True)
    if not static_dir.is_dir():
        raise SystemExit(f"Static path is not a directory: {static_dir}")
    app_dist = (APP / "web/dist").resolve()
    if static_dir == app_dist:
        raise SystemExit("Pass an isolated static directory, not the application's web/dist.")
    if not (static_dir / "index.html").is_file():
        raise SystemExit(f"Static directory has no index.html: {static_dir}")

    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]
    evidence_dir = EVIDENCE_ROOT / f"run-{run_id}"
    output_dir = evidence_dir / "playwright-output"
    screenshots_dir = evidence_dir / "screenshots"
    evidence_dir.mkdir(parents=True, exist_ok=False)
    screenshots_dir.mkdir()
    result_path = evidence_dir / "result.json"
    playwright_report = evidence_dir / "playwright.json"
    result: dict[str, object] = {
        "status": "RUNNING",
        "run_id": run_id,
        "scope": "Invoice Desk six-width browser suite against synthetic account and temporary SQLite",
        "static_dir": str(static_dir),
        "database": "System temporary SQLite file, removed after run",
        "credentials": "Synthetic account and temporary credentials file, removed after run",
        "screenshots_dir": str(screenshots_dir),
        "playwright_report": str(playwright_report),
        "trace": "off",
        "workers": 1,
        "test_file": test_file.relative_to(ROOT).as_posix(),
        "expected_case_count": expected_case_count,
        "commands": [],
        "browser_runtime": root_playwright_runtime(),
        "test_source_sha256_before": hashlib.sha256(test_file.read_bytes()).hexdigest(),
    }
    static_files = sorted(path for path in static_dir.rglob("*") if path.is_file())
    result["static_build_identity"] = {
        "manifest_path": "index.html script entry and recursively imported JavaScript modules",
        "manifest_sha256": hashlib.sha256((static_dir / "index.html").read_bytes()).hexdigest(),
        "files": [
            {
                "path": path.relative_to(static_dir).as_posix(),
                "bytes": path.stat().st_size,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            }
            for path in static_files
        ],
    }

    with tempfile.TemporaryDirectory(prefix="cmstack-invoice-r1-") as temporary:
        temporary_dir = Path(temporary)
        database = temporary_dir / "invoice.sqlite"
        credentials_file = temporary_dir / "synthetic-browser-credentials.json"
        runtime_done = temporary_dir / "runtime-measurement.done"
        resource_audit_done = temporary_dir / "browser-resource-audit.done"
        password = secrets.token_urlsafe(32)
        credentials_file.write_text(
            json.dumps({"username": USERNAME, "password": password}) + "\n",
            encoding="utf-8",
        )
        port = free_port()
        base_url = f"http://127.0.0.1:{port}"
        environment = {key: value for key, value in os.environ.items() if not key.startswith("CM_")}
        environment.update(
            {
                "CM_ENV": "test",
                "CM_DATABASE_URL": f"sqlite:///{database.as_posix()}",
                "CM_SQLITE_JOURNAL": "DELETE",
                "CM_ORIGIN": base_url,
                "CM_ACCOUNT_PASSWORD": password,
                "CM_WEB_CREDENTIALS": str(credentials_file),
                "CM_WEB_EVIDENCE": str(screenshots_dir),
                "CM_WEB_REPORT": str(playwright_report),
                "CM_WEB_STATIC_DIR": str(static_dir),
                "PYTHONPATH": os.pathsep.join(
                    (str(APP / "src"), str(ROOT / "packages/cmstack/src"))
                ),
            }
        )
        result["base_url"] = base_url

        def run_command(
            command: list[str], *, timeout: int = 120
        ) -> subprocess.CompletedProcess[str]:
            result["commands"].append(command)
            return subprocess.run(
                command,
                cwd=APP,
                env=environment,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                check=False,
            )

        migration_command = [sys.executable, "-m", "cmstack.cli", "migrate"]
        migrated = run_command(migration_command)
        if migrated.returncode != 0:
            result.update(status="FAIL", failure="Temporary database migration failed")
            result_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
            print(json.dumps({"status": result["status"], "result_file": str(result_path)}))
            return migrated.returncode

        account_command = [
            sys.executable,
            "-m",
            "cmstack.cli",
            "account",
            "--username",
            USERNAME,
            "--role",
            "admin",
        ]
        account = run_command(account_command)
        if account.returncode != 0:
            result.update(status="FAIL", failure="Synthetic account provisioning failed")
            result_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
            print(json.dumps({"status": result["status"], "result_file": str(result_path)}))
            return account.returncode

        port = free_port()
        base_url = f"http://127.0.0.1:{port}"
        environment["CM_ORIGIN"] = base_url
        environment["CM_WEB_URL"] = base_url
        result["base_url"] = base_url
        server_command = [
            sys.executable,
            "-m",
            "cmstack.cli",
            "serve",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--static",
            str(static_dir),
            "--no-access-log",
        ]
        result["commands"].append(server_command)
        server_log = (temporary_dir / "server-output.txt").open("w", encoding="utf-8")
        server = subprocess.Popen(
            server_command,
            cwd=APP,
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=server_log,
            stderr=subprocess.STDOUT,
        )
        config_path = ROOT / f".p2b-r1-invoice-playwright-{os.getpid()}.config.mjs"
        test_package_dir = Path(
            tempfile.mkdtemp(prefix=".p2b-r1-invoice-tests-", dir=ROOT / "tests/browser")
        )
        test_copy = test_package_dir / test_file.name
        copyfile(test_file, test_copy)
        result["browser_runtime"]["test_spec_dir"] = test_package_dir.relative_to(ROOT).as_posix()
        config_source = (
            f"""
import {{ defineConfig }} from '@playwright/test'
export default defineConfig({{
  testDir: {json.dumps(str(test_package_dir))},
  testMatch: {json.dumps('**/' + test_file.name)},
  outputDir: {json.dumps(str(output_dir))},
  workers: 1,
  retries: 0,
  reporter: [
    ['list'],
    ['json', {{ outputFile: process.env.CM_WEB_REPORT }}],
  ],
  use: {{ browserName: 'chromium', channel: 'chromium', baseURL: process.env.CM_WEB_URL, trace: 'off', screenshot: 'off', video: 'off' }},
}})
""".strip()
            + "\n"
        )
        try:
            deadline = time.monotonic() + 40
            ready = False
            while time.monotonic() < deadline and server.poll() is None:
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                        import urllib.request

                        with urllib.request.urlopen(
                            base_url + "/health/ready", timeout=1
                        ) as response:
                            ready = response.status == 200
                    if ready:
                        break
                except OSError:
                    time.sleep(0.2)
            if not ready:
                result.update(status="FAIL", failure="Isolated app did not become ready")
                result_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
                print(json.dumps({"status": result["status"], "result_file": str(result_path)}))
                return 1

            config_path.write_text(config_source, encoding="utf-8")
            browser_command = [
                shutil.which("pnpm.cmd" if os.name == "nt" else "pnpm") or "pnpm",
                "exec",
                "playwright",
                "test",
                "--config",
                str(config_path),
                "--trace=off",
            ]
            result["commands"].append(browser_command)
            browser_environment = environment.copy()
            browser_environment.pop("CM_ORIGIN", None)
            browser_run = subprocess.run(
                browser_command,
                cwd=ROOT,
                env=browser_environment,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=900,
                check=False,
            )
            result["browser_exit_code"] = browser_run.returncode
            result["browser_stdout"] = browser_run.stdout[-6000:]
            result["browser_stderr"] = browser_run.stderr[-6000:]
            report_ok = False
            if playwright_report.is_file():
                browser_json = json.loads(playwright_report.read_text(encoding="utf-8"))
                stats = browser_json.get("stats", {})
                cases: dict[str, bool] = {}

                def collect_cases(suites: list[dict[str, object]]) -> None:
                    for suite in suites:
                        for spec in suite.get("specs", []):
                            cases[str(spec.get("title"))] = bool(spec.get("ok"))
                        collect_cases(suite.get("suites", []))

                collect_cases(browser_json.get("suites", []))
                expected_cases = (
                    {
                        "Direct invoice route survives session restore",
                        "Hard navigation to invoices survives authenticated session restore",
                        "Invoice register navigation works in all five layouts",
                        *(
                            f"Invoice workflow and layout at {width}px"
                            for width in EXPECTED_VIEWPORTS
                        ),
                    }
                    if arguments.test_file is None
                    else set(cases)
                )
                result["playwright_stats"] = stats
                result["cases"] = cases
                report_ok = (
                    browser_run.returncode == 0
                    and cases == {name: True for name in expected_cases}
                    and len(cases) == expected_case_count
                    and stats.get("expected") == expected_case_count
                    and all(stats.get(key) == 0 for key in ("skipped", "unexpected", "flaky"))
                )
            result["status"] = "PASS" if report_ok else "FAIL"
            result["database_exists_during_run"] = database.is_file()
            result["runtime_server_pid"] = server.pid
            result_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")

            if (arguments.hold_for_runtime or arguments.hold_for_resource_audit) and report_ok:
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
                result_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        except subprocess.TimeoutExpired:
            result.update(status="FAIL", failure="Isolated Playwright run timed out")
        finally:
            cleanup: dict[str, object] = {}
            try:
                config_path.unlink(missing_ok=True)
                cleanup["temporary_playwright_config_removed"] = not config_path.exists()
            except OSError as error:
                cleanup["temporary_playwright_config_removed"] = False
                cleanup["temporary_playwright_config_error"] = str(error)
            try:
                shutil.rmtree(test_package_dir)
                cleanup["temporary_test_copy_removed"] = not test_package_dir.exists()
            except OSError as error:
                cleanup["temporary_test_copy_removed"] = False
                cleanup["temporary_test_copy_error"] = str(error)
            if os.name == "nt":
                tree_shutdown = subprocess.run(
                    ["taskkill.exe", "/PID", str(server.pid), "/T", "/F"],
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    check=False,
                )
                cleanup["api_process_tree_shutdown_exit_code"] = tree_shutdown.returncode
                cleanup["api_process_tree_shutdown_output"] = (
                    tree_shutdown.stdout + tree_shutdown.stderr
                )[-1000:]
            else:
                server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=10)
            result["api_subprocess_exit_code"] = server.returncode
            cleanup["api_process_exited"] = server.poll() is not None
            result["cleanup"] = cleanup
            try:
                credentials_file.unlink(missing_ok=True)
                result["temporary_credentials_unlinked"] = not credentials_file.exists()
            except OSError:
                result["temporary_credentials_unlinked"] = False
            server_log.close()

    result["database_removed"] = not database.exists()
    result["temporary_credentials_removed"] = result.get(
        "temporary_credentials_unlinked", not credentials_file.exists()
    )
    result["test_source_sha256_after"] = hashlib.sha256(test_file.read_bytes()).hexdigest()
    cleanup_results = result.get("cleanup", {})
    if isinstance(cleanup_results, dict):
        cleanup_results["temporary_database_directory_removed"] = not temporary_dir.exists()
        cleanup_results["temporary_database_removed"] = not database.exists()
        cleanup_results["temporary_credentials_removed"] = not credentials_file.exists()
        result["cleanup"] = cleanup_results
        if not all(value for key, value in cleanup_results.items() if key.endswith("_removed") or key == "api_process_exited"):
            result["status"] = "FAIL"
            result["failure"] = "One or more isolated test resources were not cleaned up"
    result_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": result["status"], "result_file": str(result_path)}))
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
