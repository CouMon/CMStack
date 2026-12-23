# Application working rules

Read cmstack.toml, PROJECT_MAP.md and project-map.json first.

- Application modules, migrations and design belong to this project.
- Generate contracts and TypeScript from Pydantic with cmstack contracts --sdk.
- Do not edit generated files directly.
- Keep ownership, permission, CSRF, revocable sessions and FULL database durability.
- Explicit migrations only. Production changes require a backup and verified recovery.
- Production runs static files plus one API and its database. Node is a build tool.
- Keep Lite idle/peak under 150/250 MB, Standard under 350/500 MB, full cgroup accounting.
- Run cmstack doctor, cmstack contracts --check --sdk, pytest and cmstack build.
