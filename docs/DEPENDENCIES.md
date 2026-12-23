# Dependency and license review

CMStack-owned code uses MIT. Production and developer locks are reproducible inputs; optional PostgreSQL support is separate. requirements-lite.lock and requirements-standard.lock omit developer extras and the application/framework wheels, which are built separately.

Direct selections:
- Vue, Vue Router, Vite, Reka UI, openapi-typescript and openapi-fetch: MIT.
- TypeScript: Apache-2.0, build-time only.
- FastAPI, Pydantic, SQLAlchemy, Alembic, argon2-cffi: MIT.
- Starlette and Uvicorn: BSD-3-Clause.
- Psycopg: LGPL-3.0; its binary distribution includes additional libraries/notices. Retain those and review binary distribution obligations. pg8000/BSD-3-Clause remains an alternative requiring retesting.
- SQLite: public domain; PostgreSQL: PostgreSQL License.
- Nginx: BSD-2-Clause; systemd: primarily LGPL-2.1-or-later.
- pytest: MIT; Playwright: Apache-2.0; axe-core: MPL-2.0.
- Linux-only external k6 test executable: AGPL-3.0; not embedded in the application.

The current FastAPI release also installs opentelemetry-api. No exporter, telemetry service, or network reporting is configured by CMStack. This is recorded as a transitive dependency, not hidden behind the "minimal" label.

Run `tools/dependency_inventory.py` in a trusted development environment when a
fresh inventory is needed. Its generated report is local review evidence and is
intentionally excluded from the public source tree. The bundled
`THIRD_PARTY_NOTICES.txt` files and package license declarations are the public
notices shipped with this preview. They do not claim a complete vulnerability
audit or legal clearance for every platform or binary distribution.

Maintenance decisions

- Keep Vue, Router, compiler and Vite versions aligned.
- Keep browser/runtime dependencies separately visible from test tooling.
- A new runtime dependency requires purpose, alternatives, footprint measurements,
  license text and an upgrade owner.
