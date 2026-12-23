# CMStack working rules

Priority: LIGHTWEIGHT_FIRST > AI_NATIVE > DESIGN_FIRST > MAINTAINABILITY > FULL_STACK.

- Read PROJECT_MAP.md and cmstack.toml before editing.
- packages/cmstack, packages/cmvue and packages/sdk are framework code.
- apps/reference is user-owned application and design configuration.
- contracts/openapi.json and web/src/generated are generated; change their sources and regenerate.
- docs/p0-b-cmvue-design belongs to Antigravity. Do not edit or generate into this directory.
- Preserve genuine HTTP status codes, CSRF/origin checks, ownership, revocable sessions and database durability.
- No startup create_all, no auto migrations, no production reload or mandatory Node process.
- Every runtime dependency needs purpose and measured resource impact. Never hide PostgreSQL, Nginx, page cache or shared infrastructure from budgets.
- Linux release budgets are 150,000,000 bytes Lite and 350,000,000 bytes Standard for the full idle application cgroup. Windows measurements do not certify these.
- Do not report skipped or unavailable tests as PASS.
- Checks: Python pytest + ruff; cmstack contracts --check; pnpm typecheck/build; Playwright real HTTP flow; Linux release harness when supported.
- Production migrations require a backup and a verified recovery path. A code rollback cannot undo destructive data changes.

## Local agent workflow

- Read the application's own rules and `project-map.json` as well as the root map. Name the task, allowed paths, expected behavior and checks. One writer owns each file.
- Use `cmstack ai context search QUERY --max-files 5` from the relevant project. Keep credentials, personal records, production data, database copies and logs out of prompts, tool inputs and fixtures. Use synthetic data. Inspect excerpts before sharing them.
- Use `cmstack ai design inspect` for available components, tokens and accepted regions. Only import an approved local specification. Keep temporary styling distinct from formal visual approval.
- Preview `cmstack ai module generate request.json` in the consuming application. Add `--write` to create new source. Customize those files directly, preserve prior migrations and regenerate contracts with `cmstack contracts --sdk`.
- Capture `cmstack ai guard snapshot PATH --scope DIR` before editing and review `guard preview` with the same scope. Refresh a stale snapshot and reconcile concurrent changes. Preserve accepted files and lines in external tools too. Guard covers only operations sent through it.
- Run `cmstack ai quality check PATH...` using actual changed paths. Use `--full` for the complete registry when appropriate. Report tested behavior, files, skips, unavailable checks and remaining risks. Keep prior reports and use fresh run IDs.
- CLI and local stdio MCP share tools. Run checks only in a trusted development workspace. Test commands execute project code. Keep all Toolkit imports off the production path. Worker idle budgets are 250,000,000 bytes Lite and 450,000,000 bytes Standard with the full application cgroup included.

See [the Agent Toolkit guide](docs/AGENT-TOOLKIT.md) for commands and [the invoice example](examples/invoice-desk/README.md) for a runnable workflow.
