# CMStack architecture

CMStack 0.2.3 Developer Preview is organized as a Python framework with an
independently generated application, a Vue component package, a typed
TypeScript SDK, optional modules, and development-only tooling.

## Core and application boundary

CMStack Core provides the `cmstack` CLI, application factory integration,
settings, module discovery, database setup, authentication primitives, and
framework services. The framework is distributed separately from a generated
application. The generated application owns its API routes, business modules,
database migrations, web pages, design tokens, and generated API artifacts.

The reference application in the source repository is an example of that
boundary. Its configuration selects the application factory, account creation
entry point, frontend paths, API contracts, and enabled modules.

## Request and persistence stack

- **FastAPI** serves HTTP routes and API contracts.
- **SQLAlchemy** maps models and manages database access.
- **SQLite** is the default local database for the generated quickstart.
- **PostgreSQL** is an optional Standard database choice.
- **Alembic** stores schema migrations. Applications apply migrations explicitly.

An application chooses its enabled modules through manifests. Core validates
the module dependency graph and database compatibility before assembling the
application. Module packages may contribute Python models, routers, migrations,
permissions, task handlers, and frontend assets. A module is installed into an
application and registered there rather than changing Core.

## CMVue and SDK

CMVue 0.2.10 is the Vue component package, published as `@cmvue/ui`. It provides
the UI primitives, themes, tokens, layout patterns, and data table described in
[CMVue](CMVUE.md).

The TypeScript SDK is distributed as `@cmstack/sdk` at version 0.1.0. Generated
OpenAPI and TypeScript contracts belong to the application. Regenerate them
from the application API source with the CLI instead of hand-editing generated
files.

## Agent Toolkit and CMStudio

The P1-C Agent Toolkit is a development capability exposed through the
`cmstack ai` CLI. It includes local context search, module generation,
Change Guard, quality checks, Design Bridge, and an optional local stdio MCP
adapter. It operates on an application workspace and is not a hosted AI service.

CMStudio is the integrated Vue development workbench. It uses a Vite development
plugin and the Agent Toolkit's editing safeguards to inspect components, locate
source, preview changes, review a diff, and observe HMR. It is enabled only for
development. Standard production builds skip the development plugin and its
editor endpoints and markers.

## Lite and Standard

Lite uses SQLite and the smaller dependency set for local development and
evaluation. Standard supports a PostgreSQL-backed deployment configuration.
Both profiles include the Core API and a static frontend build. Node.js and pnpm
are used to develop or build the frontend. Serving built static assets does not
require a resident Node.js process.

Low resource use is a design goal. Resource figures are not a certification
claim for this Developer Preview. This release does not provide Linux
full-application resource certification.

## Production build separation

The application owns the production build. It generates frontend assets and
packages the application with its selected Python dependencies and migrations.
CMStudio must remain a development-only Vite plugin. Generated application
packages are separate from the framework source package, and third-party
notices must travel with the code that uses those dependencies.

## Release scope

CMStack 0.2.3 Developer Preview 1 is intended for local developer evaluation. Current validation is primarily Windows-local. Linux full-application resource certification, public deployment validation, and full production certification are outside this release scope.
