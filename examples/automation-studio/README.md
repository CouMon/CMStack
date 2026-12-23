# Automation Studio

Automation Studio 0.1.0 ships with CMStack Core 0.2.2, built-in authentication and ten official module wheels at 0.1.0. The example already has the pages, migrations and registrations for all ten modules. Install the wheels directly into a fresh virtual environment. Running `install-module` here would collide with the existing files.

## Build the example from source

Start in `examples/automation-studio` in the repository or unpacked source archive. Use Python 3.11 or later, Node.js 22.12 or later and pnpm 10.34.5. The commands below use a POSIX shell and a fresh local SQLite database. For the prebuilt archive or a smaller application, see the [Quickstart guide](../../docs/QUICKSTART.md).

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --require-hashes -r requirements-lite.lock
python -m pip install --no-deps vendor/*.whl
python -m pip install -e '.[dev]'
python -m pip check
pnpm install --frozen-lockfile
cmstack doctor
cmstack contracts --sdk
cmstack contracts --check --sdk
pnpm typecheck
cmstack build
```

In Windows PowerShell, use `py -3.11 -m venv .venv` and `.\.venv\Scripts\Activate.ps1` for the first two commands. Replace the wheel installation line with the following command so pip receives each file path.

```powershell
python -m pip install --no-deps (Get-ChildItem -LiteralPath vendor -Filter '*.whl').FullName
```

`cmstack doctor` should list eleven enabled modules including `auth`, `tasks`, `files`, `notify` and `ai`. The build writes `web/dist/`, `dist/runtime-manifest.json` and the deployable `dist/application.tar.gz`.

## Initialize and run locally

Run these commands from the same directory and environment. For Standard, install `requirements-standard.lock` in place of the Lite lock and set `CM_DATABASE_URL` to a new PostgreSQL database using the `postgresql+psycopg` driver before running `doctor` or migrating. Keep the same settings in every terminal.

```sh
cmstack migrate
cmstack migrate --check
cmstack account --username owner --role admin
cmstack serve --host 127.0.0.1 --port 8000
```

Enter a password of 12 to 128 characters when prompted. Create the account once. On subsequent starts, run `cmstack serve` from this directory. The SQLite database defaults to `.local/reference.db` and uploaded files to `.local/files/`. Preserve both when moving the application.

Open [readiness](http://127.0.0.1:8000/health/ready) and check for `{"status":"ready"}`. Sign in as `owner` at [Automation Studio](http://127.0.0.1:8000/). If you change the URL, set `CM_ORIGIN` to the exact browser origin before starting the server.

## Check the modules

1. In **Files**, upload a small UTF-8 text file, download it and compare the contents.
2. In **Persistent tasks**, queue `tasks.echo` with `{}` and zero delay. In a second terminal, activate the same environment in the application directory and run `python -m cmstack_official.tasks.cli start --once`. Choose **Refresh tasks** and check for `succeeded`.
3. In **Notifications**, create an inbox message for your own user ID from **Users**, then mark it read.
4. In **AI providers**, create a Mock provider with both budgets blank. Save a model with both prices blank and send a short prompt twice. Check for simulated token usage and an unknown cost. To try budget enforcement with Mock, create a separate provider with a token budget and set both model prices to zero. External AI calls and notification delivery are disabled by default.

For continuous processing, start the [Worker](../../docs/MODULES.md) separately. Before production migrations, back up the database and file storage and verify recovery into a new destination.
