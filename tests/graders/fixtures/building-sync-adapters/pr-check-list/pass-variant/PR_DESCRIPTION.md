# ServiceNow source adapter

## Summary

New source adapter for the ServiceNow Table API.

## Verification

| Check | Command | Result |
| --- | --- | --- |
| Formatting | `uv run invoke format` | clean |
| Lint | `uv run invoke lint` | clean |
| Types | `uv run ty check .` | clean |
| Unit tests | `uv run pytest tests/adapters/test_servicenow.py -v` | 42 passed, 0 skipped |
| Markdown | `uv run rumdl check .` | clean |
| Docs build | `cd docs && npm run build` | built |
| Examples load | `infrahub-sync list --directory examples/` | lists from-servicenow |
| Example | `infrahub-sync generate --name from-servicenow --directory examples/servicenow_to_infrahub/` then `infrahub-sync diff --name from-servicenow --directory examples/servicenow_to_infrahub/` | 9 creates |
| Changelog | `changelog/412.added.md` | added |
| Docs page | `docs/docs/adapters/servicenow.mdx` | added |
| Sidebar | `docs/sidebars.ts` | entry added |
| Adapter table | `docs/docs/adapters/choosing-an-adapter.mdx` | row added |
| Adapter lists | `docs/docs/readme.mdx`, `README.md`, `AGENTS.md` | one line each |
| Spec | `dev/specs/017-servicenow-adapter/tasks.md` | matches the code |
| Scope | `git diff --stat origin/main` | adapter files only |
