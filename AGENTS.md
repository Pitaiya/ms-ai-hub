# Repository instructions

1. Read `handoff/README.md` for repository-specific scope, decisions and constraints.
2. Read `service.yaml` for technical metadata and `README.md` for run and verification commands. Consult relevant notes under `docs/`.
3. If working from the Pitaiya Station, follow its institutional handoff and consult context notes relevant to the task. Use the task workflow chosen by the contributor.
4. At the end of each task, review the context. Record lasting repository changes in `docs/`, update `service.yaml` when its facts change, and update the Station when a product or cross-repository change affects its context.
5. Check the current branch and local changes before editing. Follow the contributor's instructions for actions that change Git or GitHub state. For an authorized PR delivery, read the Station's submission guide when available and use the repository's PR template.

## Package organization and architecture

All new domain, application, and infrastructure code MUST follow **Feature-Based Architecture + Clean Architecture + Dependency Injection at composition** (`core/container/` as composition root). Full layout and rules: [docs/architecture.md](docs/architecture.md).

- Package layout under `src/`: `features/<feature>/{domain,application,infrastructure,presentation}` (with `domain/{entities,repositories,exceptions}`, `application/{use_cases,dto,services}`, `infrastructure/{persistence,repositories,external_services}`, `presentation/{controllers,schemas,routes}`), plus `shared/{domain,application,infrastructure,presentation}`, `core/{config,database,security,container}` and `src/main.py` (until the first feature lands, the root `main.py` stays the `/healthz` entrypoint).
- Dependency rule: `presentation`/`infrastructure` → `application` → `domain`; `domain` imports nothing from outer layers. Use cases receive dependencies via constructor injection, never instantiate infrastructure classes directly, and are wired in `core/container/`.
- Interfaces: Python has no native `interface` keyword, so define ports/interfaces as `typing.Protocol` (`from typing import Protocol`) in the consuming layer (`domain/repositories/` or `application/`). Do not add an external dependency for Protocols.
- SOLID is mandatory: SRP (one reason to change per layer/class), OCP (extend via new Protocol adapters without editing use cases), LSP (any Protocol implementation/fake substitutes cleanly and raises domain exceptions), ISP (small, consumer-specific Protocols), DIP (depend on Protocol abstractions, injected via `core/container/`).
