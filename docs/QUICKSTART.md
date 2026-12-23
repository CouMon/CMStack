# CMStack 0.2.3 Developer Preview 1 quickstart

This guide uses the Windows-local release bundle and a fresh application
directory. It assumes Python 3.11 or newer, Node.js, and pnpm 10.34.5 are
available. Keep the evaluation database and credentials local.

> CMStack 0.2.3 Developer Preview 1 is intended for local developer evaluation. Current validation is primarily Windows-local. Linux full-application resource certification, public deployment validation, and full production certification are outside this release scope.

## 1. Prepare the release files and Python environment

Extract the install archive. The examples below assume its contents are in an
`install` directory and that the command prompt is in the directory containing
that folder.

```powershell
$release = (Resolve-Path .\install).Path
$evaluation = Join-Path (Get-Location) "cmstack-evaluation"
New-Item -ItemType Directory -Force $evaluation | Out-Null
py -3.11 -m venv (Join-Path $evaluation ".venv")
$python = Join-Path $evaluation ".venv\Scripts\python.exe"
& $python -m pip install (Join-Path $release "cmstack-0.2.3-py3-none-any.whl")
```

## 2. Create an application and install official modules

Create an empty application directory. The Core wheel carries the frontend
package archives into the generated application.

```powershell
$app = Join-Path $evaluation "my-app"
& $python -m cmstack.cli create $app --name my-app `
  --framework-wheel (Join-Path $release "cmstack-0.2.3-py3-none-any.whl") `
  --cmvue-package (Join-Path $release "cmvue-ui-0.2.10.tgz") `
  --sdk-package (Join-Path $release "cmstack-sdk-0.1.0.tgz")
Set-Location $app
```

Install any desired official module wheels from the release directory. The
example below installs the complete set. The tasks module precedes notify
because notify declares it as a dependency.

```powershell
$moduleOrder = @(
  "ai", "audit", "configuration", "dictionaries", "files", "menus",
  "rbac", "tasks", "notify", "users"
)
foreach ($module in $moduleOrder) {
  $wheel = Get-ChildItem (Join-Path $release "cmstack_module_$module-*.whl") |
    Select-Object -First 1
  if (-not $wheel) { throw "Missing module wheel: $module" }
  & $python -m cmstack.cli install-module $wheel.FullName
  if ($LASTEXITCODE -ne 0) { throw "Module installation failed: $module" }
}
```

## 3. Initialize SQLite and create an administrator

The default database URL is a workspace-local SQLite file. Create its parent
directory, then apply the generated Alembic migrations explicitly.

```powershell
New-Item -ItemType Directory -Force .local | Out-Null
& $python -m cmstack.cli migrate
& $python -m cmstack.cli account --username owner --role admin
```

The account command prompts for a password when `CM_ACCOUNT_PASSWORD` is not
set. Use a unique local evaluation password.

## 4. Build and run the frontend and API

The generated app uses the vendored CMVue and SDK archives. Install frontend
dependencies and build the static assets before starting the API.

```powershell
pnpm install
pnpm build
& $python -m cmstack.cli dev
```

The development server listens on `127.0.0.1:8000` by default. In another
PowerShell window, check readiness.

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health/ready
```

The API process serves the built frontend when its configured `web/dist`
directory exists. Stop the local server with Ctrl+C.

## 5. Open CMStudio during development

CMStudio is an opt-in Vite development plugin. The generated Vite configuration
does not enable it automatically. Follow [CMStudio setup and use](CMSTUDIO.md)
to add the plugin to the development configuration and start the frontend HMR
server. Review each source diff before applying it. CMStudio is not included in
ordinary production builds.

## See also

- [Architecture](ARCHITECTURE.md)
- [CMVue](CMVUE.md)
- [Official modules](MODULES.md)
- [Release details and limitations](RELEASE.md)
