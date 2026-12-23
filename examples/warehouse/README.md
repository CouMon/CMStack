# cmstack-warehouse

This independently generated application owns its modules, database and frontend.

```sh
python -m venv .venv
# Activate the virtual environment for your shell.
python -m pip install --require-hashes -r requirements-lite.lock
python -m pip install --no-deps vendor/cmstack-0.2.0-py3-none-any.whl
python -m pip install --no-deps -e .
python -m pip install '.[dev]'
pnpm install
# inventory is already registered in this generated example.
cmstack contracts --sdk
cmstack migrate
cmstack account --username owner --role admin
cmstack build
cmstack dev
```

Set CM_DATABASE_URL for PostgreSQL and use requirements-standard.lock. Production
uses CM_ENV=production, an HTTPS CM_ORIGIN, Nginx and explicit verified migrations.
`cmstack build` produces dist/application.tar.gz with wheels and static files.
The runtime archive requires Python and the database, plus Nginx for public TLS.
Node is required only during development/build. Keep runtime credentials outside Git.
Use cmstack backup and cmstack restore to verify recovery into a new target.
