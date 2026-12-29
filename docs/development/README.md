# Development tools and demos

[Developer documentation](../README.md) · [Checkout setup](../../README.md#prepare-a-development-checkout) · [Code quality](../CODE_QUALITY.md)

| Task | Authoritative guide |
| --- | --- |
| Run backend (`pytest`), Playwright, lint, typecheck, and contract checks | [Running tests runbook](running-tests.md) |
| Look up build, installation, contract-generation or fixture scripts | [Application script reference](scripts.md) |
| Generate, verify, run or resume a synthetic workspace | [Demo workspace](demo-workspace.md) |
| Run read-only browser acceptance against that demo | [Demo browser tests](demo-browser-tests.md) |
| Use shared hosted intent, outcome or bounded-read types | [Hosted contract rules](../platform/hosted-contracts.md) |
| Discover, initialize or package owning schema resources | [Schema resource guide](../database/schema-resources.md) |
| Run a structured full-codebase audit | [Full codebase review playbook](codebase-review-playbook.md) |
| Build and qualify hosted infrastructure | [Hosting operations handbook](../hosting/operations/README.md) |

Commands retain their documented working directory, normally `application/`, even
though these guides live under `docs/`. Application READMEs provide directory-purpose
and navigation only; they do not duplicate command or policy descriptions.
