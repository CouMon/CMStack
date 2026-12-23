# Agent Toolkit

The CMStack Agent Toolkit is a set of local development tools available through
the `cmstack ai` command. It does not require an AI provider, online model
service, vector database, resident agent process, or new production runtime
dependency. It can also expose selected handlers through a local stdio MCP
adapter.

CMStack 0.2.3 Developer Preview 1 is intended for local developer evaluation. Current validation is primarily Windows-local. Linux full-application resource certification, public deployment validation, and full production certification are outside this release scope.

## Context Engine

The Context Engine indexes eligible project maps, module manifests, contracts,
component registries, and source files. It supports status, indexing, and
bounded search. Search results include paths and excerpts for review. Inspect
those excerpts before passing them to any coding model. Redaction and path
filtering help reduce exposure, but they are not a reason to include secrets,
production records, database copies, or logs in source or prompts.

```powershell
cmstack ai context status
cmstack ai context index
cmstack ai context search "invoice amount_cents" --max-files 5
```

## Module Generator

The Module Generator creates application-owned module source from a declaration.
It previews by default. Review the planned files before using `--write`. The
generated application code and migrations belong to the application and should
be maintained there.

```powershell
cmstack ai module generate invoices.request.json
cmstack ai module generate invoices.request.json --write
cmstack contracts --sdk
```

## Change Guard

Change Guard captures a scoped source snapshot, previews a proposed complete
file, and reports a diff before writing. It rejects stale snapshots, targets
outside the selected scope, and edits overlapping locked accepted regions.
Review the diff and Guard result before applying a proposal. Shells, editors,
generators, or other agents can write files directly and bypass Guard, so
inspect the full task diff after external changes.

## Quality Engine

Quality checks select repository checks from the actual changed paths or the
full registry. Review the structured result. Skipped, unavailable, or empty
test collections remain unverified and must not be reported as a pass.

```powershell
cmstack ai quality check web/src/pages/Example.vue
cmstack ai quality check --full
```

## Design Bridge

The Design Bridge inspects component exports, source declarations, design
tokens, layout metadata, pages, and accepted regions for the configured
workspace. It can import an approved local design specification. Importing a
specification does not apply CSS or establish visual approval.

```powershell
cmstack ai design inspect
```

CMStudio uses the Design Bridge metadata to identify registered components,
props, source locations, and tokens for its development-time editor.

## Local MCP

The optional stdio MCP adapter exposes the same local handlers over
newline-delimited JSON-RPC through standard input and output. It opens no
network listener. Configure each client with a unique server name and the
intended workspace. The adapter still executes local project commands for
quality checks and lab runs. Only use it with a trusted development workspace.

## AI Coding Efficiency Lab

The Efficiency Lab records local task trials, context size, elapsed time,
changed-file hashes, and explicitly configured check results. It does not
contact a model provider. Results are evidence for the recorded task and checks
only. Unknown inputs and unverified acceptance remain unverified.

## Codex and Gemini boundaries

Codex and Gemini can use the local CLI or optional stdio MCP integration. Their
project guidance should define the allowed files, expected behavior, and
required checks. Read the relevant `AGENTS.md`, project map, and application
configuration before work. Keep credentials and sensitive data out of prompts,
fixtures, reports, and generated context. A client connection does not establish
that every model, plugin, or client version is compatible or authenticated.
This preview does not include AI client authentication testing or paid model
calls.

## License

The Agent Toolkit is part of CMStack, which is declared under MIT. Third-party
packages retain their own licenses. See the root `LICENSE`, `docs/DEPENDENCIES.md`,
and the shipped third-party notices.
