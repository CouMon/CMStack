# invoice-desk

Invoice Desk is a working CMStack application generated from [invoices.request.json](invoices.request.json). It includes a list and form, owner-scoped CRUD, optimistic updates, typed client helpers and an explicit migration. Administrators can create, edit and delete their own invoices. Users can read their own records.

## Due dates in the 0.2.3 preview

Set an optional **Due date** and choose **Overdue only** to see your unpaid invoices due before today in UTC. A date due today, a paid invoice or a blank date is excluded. Clearing the date sends `null`. A partial update without `due_date` preserves it. The API accepts calendar dates as `YYYY-MM-DD`. The server applies ownership and the filter before pagination.

Existing databases need the explicit `0003_due_date` migration. Existing rows keep their values and receive a null date. Back up and verify recovery before migrating production data. The original request is the scaffold input only. This custom change lives in the app sources. Do not regenerate the module over them.

## Run the example

Start here with a fresh Python 3.11+ environment, Node and pnpm. Use a development database. The default is a local SQLite file under `.local`. Choose an unused username for a new local account. The account command prompts for a password.

```sh
python -m venv .venv
# Activate the virtual environment for your shell.
python -m pip install --require-hashes -r requirements-lite.lock
python -m pip install --no-deps vendor/cmstack-0.2.3-py3-none-any.whl
python -m pip install -e '.[dev]'
pnpm install --frozen-lockfile
cmstack contracts --check --sdk
cmstack migrate
cmstack migrate --check
cmstack account --username owner --role admin
cmstack build
cmstack serve --host 127.0.0.1 --port 8000 --static web/dist
```

Open `http://127.0.0.1:8000/` and sign in. Select **Invoices**, enter an invoice number, customer and an integer amount in cents. Save, edit the memo, reload and confirm the update, then delete the record. The heading reads **Invoice register**. It was edited through Change Guard and recorded as an accepted line in `design/accepted-regions.json` for this demonstration.

## Reproduce the preview

Use the [Quickstart guide](../../docs/QUICKSTART.md) for a fresh local installation and the [Agent Toolkit guide](../../docs/AGENT-TOOLKIT.md) for guarded edits and quality checks. Build in a clean copy when replaying this example so local evaluation files remain separate from source files.

Run `python -m pytest`, `cmstack contracts --check --sdk` and `pnpm typecheck` from this installed example. The integrated check starts a loopback server and uses synthetic disposable accounts for Chromium at 360, 768 and 1280 px. No interactive account or paid model is required. The heading lock demonstrates change protection and does not imply visual approval.

## Distribution

Set CM_DATABASE_URL for PostgreSQL and use requirements-standard.lock. Production
uses CM_ENV=production, an HTTPS CM_ORIGIN, Nginx and explicit verified migrations.
No license is assigned to this application by default. Choose an SPDX license
with `cmstack create --license MIT` only when you have authority to do so, then
add the matching application license text. This is separate from CMStack Core's
license and from third-party component licenses. Update the supplied root
THIRD_PARTY_NOTICES.txt whenever your selected components change. `cmstack build`
includes that file in dist/application.tar.gz when present, and reports clearly
when it is absent. Review component wheel license metadata and frontend notices
before publishing the runtime archive.

`cmstack build` produces dist/application.tar.gz with wheels and static files.
The runtime archive requires Python and the database, plus Nginx for public TLS.
Node is required only during development/build. Keep runtime credentials outside Git.
Use cmstack backup and cmstack restore to verify recovery into a new target.
