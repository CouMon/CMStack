# Application working rules

Read cmstack.toml, PROJECT_MAP.md and project-map.json first.

- Search only the task scope with `cmstack ai context search QUERY`. Exclude credentials and production data.
- Inspect `cmstack ai design inspect` before UI changes. Preserve accepted regions even in external editors.
- Preview `cmstack ai module generate spec.json` before adding `--write`. Edit application-owned source.
- Use `cmstack ai guard snapshot` and `guard preview` with a narrow `--scope`. Direct edits bypass Guard.
- Generate contracts and TypeScript from Pydantic with `cmstack contracts --sdk`. Do not edit generated files.
- Keep ownership, permission, CSRF, revocable sessions and FULL database durability.
- Explicit migrations only. Production changes require a backup and verified recovery.
- Production runs static files plus one API and its database. Node is a build tool.
- Keep Lite idle/peak under 150/250 MB, Standard under 350/500 MB, full cgroup accounting.
- Run `cmstack ai quality check PATH...` for changed files. Report skips. Use `--full` for all checks.
- Verify `cmstack doctor`, `cmstack contracts --check --sdk`, pytest and `cmstack build` for release.
