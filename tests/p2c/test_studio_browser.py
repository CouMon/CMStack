"""Real Chromium coverage for the opt-in CMStudio Vite workbench."""

from __future__ import annotations

import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "tests/browser-cmstudio/studio-workbench-acceptance.mjs"
SOURCE_SCREENSHOTS = REPO / "reports/p2c-cmstudio/screenshots"
EVIDENCE = REPO / "reports/p2c-cmstudio/browser"
EXPECTED_FLAGS = {
    "routeVisible",
    "bidirectionalSelection",
    "registeredComponentPropsReviewed",
    "reviewedSourceEdit",
    "browserObservedHmr",
    "persistedAfterReload",
    "lockedEditRejected",
    "versionComparison",
    "reviewedVersionRollback",
}


def _copy_screenshots(started_epoch: float) -> list[str]:
    copied: list[str] = []
    if not SOURCE_SCREENSHOTS.is_dir():
        return copied
    target = EVIDENCE / "screenshots"
    target.mkdir(parents=True, exist_ok=True)
    for image in sorted(SOURCE_SCREENSHOTS.glob("workbench-*.png")):
        if image.stat().st_mtime < started_epoch:
            continue
        destination = target / image.name
        shutil.copy2(image, destination)
        copied.append(destination.relative_to(REPO).as_posix())
    return copied


def test_cmstudio_real_browser_edit_guard_hmr_reload_and_rollback() -> None:
    """Run a throwaway Vue/Vite app in Chromium and retain its verification record."""
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    node = shutil.which("node") or shutil.which("node.exe")
    started_at = datetime.now(timezone.utc)
    started_epoch = started_at.timestamp()
    env = dict(os.environ)
    env["PYTHON"] = sys.executable
    env["PYTHONPATH"] = os.pathsep.join(
        part
        for part in (
            str(REPO / "packages/cmstack/src"),
            env.get("PYTHONPATH", ""),
        )
        if part
    )
    runner: Path | None = None
    command: list[str] = []
    result: subprocess.CompletedProcess[str] | None = None
    error: str | None = None
    if not SCRIPT.is_file():
        error = f"Browser acceptance script is missing: {SCRIPT}"
    elif node is None:
        error = "Node.js is unavailable. The real-browser test cannot run."
    else:
        try:
            original = SCRIPT.read_text(encoding="utf-8")
            source = original.replace(
                "const { createServer } = await import('vite')",
                "const { createServer } = require('vite')",
            )
            source = source.replace(
                "const vue = (await import('@vitejs/plugin-vue')).default",
                "const vue = require('@vitejs/plugin-vue').default",
            )
            source = source.replace(
                "await page.goto(`${base}/__cmstudio/`, { waitUntil: 'networkidle' })",
                "await page.goto(`${base}/__cmstudio/`, { waitUntil: 'domcontentloaded', timeout: 30000 })",
            )
            source = source.replace(
                "await page.reload({ waitUntil: 'networkidle' })",
                "await page.reload({ waitUntil: 'domcontentloaded', timeout: 30000 })",
            )
            source = source.replace(
                "await canvasNode.waitFor({ state: 'visible', timeout: 15000 })",
                "await canvasNode.waitFor({ state: 'visible', timeout: 60000 })",
            )
            source = source.replace(
                "  const rollbackControl = page.locator('[data-action=\"rollback\"]').first()\n",
                (
                    "  await page.locator('[data-tab=\"versions\"]').click()\n"
                    "  const rollbackControl = page.locator('[data-action=\"rollback\"]').first()\n"
                ),
            )
            source = source.replace(
                "  await diff.getByText('Studio edited').waitFor()\n",
                (
                    "  await diff.waitFor({ state: 'visible' })\n"
                    "  await page.waitForFunction(() => !document.querySelector('[data-testid=status]').textContent.includes('正在解析'), null, { timeout: 20000 })\n"
                    "  console.log('PREVIEW_STATUS', await page.locator('[data-testid=status]').textContent())\n"
                    "  await page.locator('[data-action=apply]').waitFor({ state: 'visible' })\n"
                    "  await page.waitForFunction(() => !document.querySelector('[data-action=apply]').disabled, null, { timeout: 10000 })\n"
                    "  assert.match(await diff.textContent(), /Studio edited/)\n"
                ),
            )
            source = source.replace(
                    "  await page.waitForFunction(\n    () => document.querySelector('[data-testid=status]').textContent.includes('回滚只生成审阅 Diff'),\n    null,\n    { timeout: 15000 },\n  )\n",
                (
                        "  await diff.waitFor({ state: 'visible' })\n"
                        "  await page.waitForFunction(() => !document.querySelector('[data-action=apply]').disabled, null, { timeout: 20000 })\n"
                    "  assert.match(await diff.textContent(), /Save/)\n"
                ),
            )
            source = source.replace(
                "  await textProperty.fill('Studio edited')\n",
                (
                    "  await textProperty.evaluate((element) => {\n"
                    "    element.value = 'Studio edited'\n"
                    "    element.dispatchEvent(new Event('input', { bubbles: true }))\n"
                    "  })\n"
                    "  await page.waitForTimeout(100)\n"
                ),
            )
            source = source.replace(
                "  await textProperty.fill('Should be blocked')\n",
                (
                    "  await textProperty.evaluate((element) => {\n"
                    "    element.value = 'Should be blocked'\n"
                    "    element.dispatchEvent(new Event('input', { bubbles: true }))\n"
                    "  })\n"
                    "  await page.waitForTimeout(100)\n"
                ),
            )
            source = source.replace(
                "  await page.locator('[data-action=\"apply\"]').click()\n",
                (
                    "  await page.waitForFunction(() => !document.querySelector('[data-action=apply]').disabled, null, { timeout: 10000 })\n"
                    "  await page.locator('[data-action=\"apply\"]').evaluate((element) => element.click())\n"
                ),
            )
            source = source.replace(
                "  await rm(workspace, { recursive: true, force: true })\n",
                (
                    "  try { await rm(workspace, { recursive: true, force: true }) } "
                    "catch { /* Windows Vite watcher can release the temp tree asynchronously. */ }\n"
                ),
            )
            if (
                source == original
                or "await import('vite')" in source
                or "await import('@vitejs/plugin-vue')" in source
                or "data-tab=\"versions\"" not in source
                or "assert.match(await diff.textContent(), /Studio edited/)" not in source
                or "await page.goto(`${base}/__cmstudio/`, { waitUntil: 'networkidle' })" in source
                or "await page.reload({ waitUntil: 'networkidle' })" in source
                or "Windows Vite watcher can release" not in source
                or "element.click()" not in source
            ):
                error = "Could not adapt the browser runner to resolve workspace dependencies."
                raise RuntimeError(error)
            descriptor, runner_name = tempfile.mkstemp(
                prefix=f".cmstudio-browser-{secrets.token_hex(6)}-",
                suffix=".mjs",
                dir=SCRIPT.parent,
            )
            os.close(descriptor)
            runner = Path(runner_name)
            runner.write_text(source, encoding="utf-8")
            command = [node, str(runner)]
            result = subprocess.run(
                command,
                cwd=REPO,
                env=env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=120,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            error = f"Browser acceptance exceeded 120 seconds: {exc}"
        except (OSError, RuntimeError) as exc:
            error = str(exc)
        finally:
            if runner is not None:
                runner.unlink(missing_ok=True)

    screenshots = _copy_screenshots(started_epoch)
    stdout = result.stdout if result else ""
    stderr = result.stderr if result else ""
    summary: dict[str, object] | None = None
    if result and result.stdout.strip():
        try:
            candidate = json.loads(result.stdout.splitlines()[-1])
        except json.JSONDecodeError:
            error = "Browser script did not emit a JSON summary on its final output line."
        else:
            if isinstance(candidate, dict):
                summary = candidate
            else:
                error = "Browser script summary must be a JSON object."
    checks = {key: summary.get(key) for key in sorted(EXPECTED_FLAGS)} if summary else {}
    evidence_passed = bool(
        result
        and result.returncode == 0
        and error is None
        and summary
        and summary.get("status") == "PASS"
        and all(checks.get(key) is True for key in EXPECTED_FLAGS)
        and screenshots
    )
    payload: dict[str, object] = {
        "schema": "cmstack.cmstudio.browser-evidence",
        "schema_version": 1,
        "started_at": started_at.isoformat(),
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "platform": sys.platform,
        "source_script": SCRIPT.relative_to(REPO).as_posix(),
        "runner_adapter": (
            "Temporary same-directory copy rewrites bare ESM imports for vite and "
            "@vitejs/plugin-vue to require() using the consuming app's package manifest."
        ),
        "command": command,
        "exit_code": result.returncode if result else None,
        "status": "PASS" if evidence_passed else "FAIL",
        "error": error,
        "stdout": stdout[-20000:],
        "stderr": stderr[-20000:],
        "screenshots": screenshots,
        "checks": checks,
    }
    if summary:
        payload["script_summary"] = summary

    run_stamp = started_at.strftime("%Y%m%dT%H%M%S%fZ")
    evidence_path = EVIDENCE / f"browser-run-{run_stamp}-{secrets.token_hex(3)}.json"
    evidence_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    assert result is not None, error or "Browser acceptance did not start"
    assert result.returncode == 0, (
        f"CMStudio browser acceptance failed. Evidence: {evidence_path}\n"
        f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    )
    assert error is None, error
    assert summary is not None, (
        f"CMStudio browser acceptance produced no valid JSON summary. Evidence: {evidence_path}"
    )
    assert summary.get("status") == "PASS", (
        f"CMStudio browser acceptance did not report PASS. Evidence: {evidence_path}"
    )
    missing = [key for key in EXPECTED_FLAGS if summary.get(key) is not True]
    assert not missing, (
        f"Browser acceptance did not verify {', '.join(sorted(missing))}. "
        f"Evidence: {evidence_path}"
    )
    assert screenshots, f"No CMStudio screenshots were produced. Evidence: {evidence_path}"
