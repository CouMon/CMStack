# System Admin — independent application

Created by the installed Core 0.2.1 CLI, with six official module wheels installed through `cmstack install-module`. This application owns its copied Vue pages, manifests, migration branches, tokens and generated SDK. It does not import the reference application or require the framework repository at runtime.

## Build from this directory

Python 3.11+ and pnpm are build tools. Linux qualification uses Python 3.13 with patched SQLite. Activate a virtual environment, then:

```sh
python -m pip install --require-hashes -r requirements-lite.lock
python -m pip install --no-deps vendor/*.whl
python -m pip install --no-deps -e .
python -m pip install 'build>=1.2,<2'
pnpm install --frozen-lockfile
cmstack contracts --sdk
pnpm typecheck
cmstack build
```

On PowerShell, pass `Get-ChildItem vendor/*.whl` paths to pip; pip does not expand a literal wildcard on Windows. Use requirements-standard.lock for PostgreSQL. The output dist/application.tar.gz includes static assets, app/framework/module wheels, locks, manifests and migrations. It contains no credentials or reference code. App dependencies list Core only; modules are explicit wheels carried by the release.

## Ubuntu runtime

Extract the runtime archive into a new release directory outside this repository. Create and activate .venv, install the selected hashed lock, then vendor/*.whl and dist/python/*.whl with pip --no-deps. No Node process runs on the server. Run CLI commands from the extracted directory so cmstack.toml supplies application-owned paths.

For a genuinely new empty database, set CM_DATABASE_URL, keep the application unexposed, run `cmstack migrate` and `cmstack account --username owner --role admin`. The account command prompts for an initial password; no default password is shipped. Existing production databases require the verified backup/restore process before migration.

Set CM_ENV=production, CM_ORIGIN to the HTTPS origin, CM_APP_ID=system_admin and the durable database URL in a protected environment file. Run `cmstack serve --host 127.0.0.1 --port 8000 --no-access-log` under systemd as the single API process. Nginx serves web/dist, terminates TLS and forwards /api/ and /health/ using prefix ^~ so dotted API keys cannot match static-file rules.

The CMStack source delivery includes tools/deploy/render.py; use --static web/dist to generate reviewable service configurations. The renderer does not silently install services. Keep Nginx, API and all PostgreSQL processes in the application slice for complete accounting. The Ubuntu preview uses these formal CLI migration/account/serve commands in dedicated systemd units and an installed runtime archive. Application processes run as coomeng.

```sh
cmstack backup /protected/path/pre-upgrade.backup
cmstack restore /protected/path/pre-upgrade.backup --destination /new/path/recovery.db
# PostgreSQL destination is a new database NAME.
cmstack migrate --backup /protected/path/pre-upgrade.backup
```

Use the same source CM_DATABASE_URL for backup and restore; migration checks the archive and verified recovery receipt. Freeze writes during the migration window. A code rollback cannot reverse destructive data changes. Retain earlier releases and their matching backups.

## Modules and UI

Enabled: users, rbac, menus, configuration, dictionaries and audit, plus auth. Ordinary users need explicit role assignments while RBAC is enabled. Bootstrap administrators are offline-managed and protected from web mutation. This functional verification UI uses current CMVue primitives and does not establish the final visual style.

- Users: create/edit/disable/reset password/revoke sessions.
- Roles: registered permission checkboxes and multiple roles per user. Copy the user UUID from the Users list.
- Menus: labels, ordering and visibility; Refresh navigation applies changes.
- Configuration: typed defaults and values; sensitive settings use server environment references.
- Dictionaries: categories, ordered entries and enablement.
- Audit: structured events, filters, pagination and explicit bounded retention.

Use `cmstack add-module MODULE --disable` or --enable, then regenerate contracts/SDK, build and restart. Disabling preserves installed migrations/data while removing module imports/routes. Application-owned UI sources remain for later enablement.

Actual preview URLs and results are recorded in reports/p1a/FINAL_VERDICT.json in the main delivery. Local test credentials are excluded from source/runtime archives. The private preview uses a generated self-signed test certificate; production needs an operator-issued certificate.
