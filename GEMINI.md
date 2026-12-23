# Gemini workspace instructions

Read [AGENTS.md](AGENTS.md) and apply its shared workflow. Then read `PROJECT_MAP.md`, `cmstack.toml`, the generated `project-map.json` and any application rules in the task directory. Keep the application and framework ownership boundaries intact.

Use the installed `cmstack ai` CLI or its optional local stdio tools. Start with `context.search` and inspect `design.inspect` for UI work. Preview writes, keep the same scope from snapshot to patch, preserve accepted regions and regenerate contracts from source. Never supply credentials or production data. Run `quality.check` with the files actually changed and report skips and unavailable checks separately.

The [Agent Toolkit guide](docs/AGENT-TOOLKIT.md) includes a task prompt, CLI examples and the local MCP launch settings. The [independent example](examples/invoice-desk/README.md) uses a disposable database for validation.
