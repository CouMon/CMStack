# Upgrade ownership boundaries

| Layer | Owner | Upgrade operation |
|---|---|---|
| cmstack Python wheel | Framework | Replace the framework distribution only |
| @cmvue/ui, @cmstack/sdk | Framework | Upgrade pinned dependencies; rebuild static frontend |
| cmstack-reference Python wheel | Application | Rebuild user-owned API separately |
| Application pages, services, models | Application | Review application changes independently |
| Alembic revisions | Application | Append migrations; never rewrite applied history |
| baseline-tokens.json | Application/design | Explicit design change; regenerate CSS |
| OpenAPI and SDK declarations | Generated | Recreate from application Pydantic/router declarations |
| Design inputs | Application/design owner | Adopt through a separately reviewed design change and regenerate derived styles |

The CLI resolves the application factory and seed hook from cmstack.toml. Framework packages do not import the reference application during normal import. Installing a new framework wheel must not copy a template over user code.

For an upgrade: lock candidate dependencies; regenerate OpenAPI; inspect API changes; regenerate TypeScript; run both databases and browser flows; build; compare bundle and runtime budgets; deploy only after a verified backup. Keep the previous wheel/static release for compatible code rollback. Restore data when rollback requires reversing a destructive migration.

The current reference app has one explicit migration. Its destructive downgrade is intentionally refused. More versions must add upgrade-path fixtures; no historical upgrade support is claimed before such fixtures exist.

Schema ownership covers all installed models even when a runtime module is disabled. Module disable only removes its routes. Database removal is a separate reviewed migration.
