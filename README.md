# CMStack 0.2.3 Developer Preview 1

CMStack is a lightweight, modular full-stack framework for building Python and Vue applications. This Developer Preview combines Core 0.2.3, CMVue 0.2.10, SDK 0.1.0, ten optional official modules, the P1-C Agent Toolkit, and CMStudio for development-time editing.

> CMStack 0.2.3 Developer Preview 1 is intended for local developer evaluation. Current validation is primarily Windows-local. Linux full-application resource certification, public deployment validation, and full production certification are outside this release scope.

## Position and capabilities

- **Core** provides application assembly, configuration, persistence integration, migrations, CLI commands, and module contracts.
- **CMVue** provides the Vue component library, theme tokens, layouts, density options, and data-table primitives.
- **SDK** provides typed client access to generated API contracts.
- **Official modules** add optional capabilities that applications install and enable explicitly.
- **Agent Toolkit** supports local context search, module generation, design inspection, guarded edits, quality checks, local MCP, and repeatable efficiency trials.
- **CMStudio** is a development workbench for inspecting and editing Vue single-file components. It is not part of the ordinary business-application production runtime.

The framework, reference application, generated API contracts, design inputs, and optional modules have separate ownership boundaries. See [Architecture](docs/ARCHITECTURE.md).

## Lite and Standard

Lite is the local profile using SQLite. Standard can use PostgreSQL and requires a separately managed database service. Both profiles keep schema changes explicit through Alembic migrations. Back up production data and verify recovery before applying production migrations.

Resource targets and previous benchmark reports are not release certification. This preview makes no Linux full-application resource certification or public deployment claim.

## Install and create an application

Download the release files from the [GitHub Release](https://github.com/CouMon/CMStack/releases/tag/v0.2.3-preview.1) or [Gitee Release](https://gitee.com/CouMon/CMStack/releases/tag/v0.2.3-preview.1). Verify the source archive, install archive, and release notes with the attached `SHA256SUMS` before use. The install archive contains the Core and official module wheels plus the CMVue and SDK npm archives. Create an isolated Python 3.11+ environment, install the Core wheel, and use `cmstack create` to scaffold an application. The full Windows PowerShell procedure, including explicit migration, administrator setup, module installation, frontend build, CMStudio, and health checks, is in the [Quickstart](docs/QUICKSTART.md).

Node.js and pnpm are used for frontend development and builds. The built application serves static frontend assets through the Python application and does not require a Node.js production process.

## CMStudio and examples

CMStudio is enabled for development work and is stripped from ordinary production builds. The [CMStudio guide](docs/CMSTUDIO.md) explains canvas and component-tree navigation, source location, props editing, SFC AST write-back, guarded diff review, HMR, snapshots, version comparison, and rollback.

Runnable examples are under [`examples/`](examples/), including the invoice desk, system administration, automation studio, and warehouse applications. Each example has its own setup instructions and application-owned configuration.

## Release and limitations

- Product version: **CMStack 0.2.3 Developer Preview 1**
- Git tag: **`v0.2.3-preview.1`**
- Core 0.2.3, CMVue 0.2.10, SDK 0.1.0, official modules 0.1.0
- Developer Preview status. Not Stable, Production Ready, or Enterprise Ready.
- Linux full-application resource certification, public deployment validation, and full production certification are outside scope.

See [Release details](docs/RELEASE.md), [release notes](RELEASE_NOTES.md), and [changelog](CHANGELOG.md) for package contents, checksums, and update guidance.

## Repositories

The public repositories are [GitHub](https://github.com/CouMon/CMStack) and [Gitee](https://gitee.com/CouMon/CMStack). Both use the same cleaned source commit and `v0.2.3-preview.1` tag. The public source tree has 745 files after excluding three internal design-proposal CSS files. A comparison with the accepted RC7 source archive found no content changes in framework or application implementation files after line-ending normalization. Documentation links and release-hygiene tooling were updated for this distribution. The [GitHub Release](https://github.com/CouMon/CMStack/releases/tag/v0.2.3-preview.1) and [Gitee Release](https://gitee.com/CouMon/CMStack/releases/tag/v0.2.3-preview.1) provide the source archive, install archive, checksums, and release notes.

## License

CMStack-owned code is licensed under MIT. Third-party components remain subject to their own licenses and notices. See [`LICENSE`](LICENSE), [dependency and license notes](docs/DEPENDENCIES.md), and the bundled [third-party notices](packages/cmstack/src/cmstack/templates/THIRD_PARTY_NOTICES.txt).
