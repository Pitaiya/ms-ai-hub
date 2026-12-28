# Handoff do ms-ai-hub

## Escopo

Concentra os fluxos de inteligência artificial executados no ambiente do cliente, organizados em dois domínios internos:

- **`diagnostics`**: diagnostica alertas encaminhados em modo fire-and-forget, cruzando evidências sanitizadas de erro 500, avaliação determinística de criticidade, runbooks, documentos de contexto, grafo de serviços e leitura pontual de arquivos citados em stack traces. Quando identifica falha estrutural de código ou arquitetura com alta confiança, reporta débito deduplicado por `fingerprint` (`origin: diagnostic`).
- **`autofix`**: gera patches mínimos validados estaticamente e abre Pull Requests diretamente a partir do container do cliente para alertas cobertos (`ai.mode: autofix`) e para novos débitos `high` ou `critical` encaminhados pelo `ms-debt-manager`.

## Decisões

- **Execução client-side e container autossuficiente ([ADR-0008](https://pitaiya.atlassian.net/wiki/spaces/AI/pages/9142280)):** roda no cluster do cliente sem banco externo, mantendo apenas SQLite local (em volume do pod) para estado de certificado, idempotência de jobs, janelas de cooldown e teto de Pull Requests abertos por repositório.
- **Identidade e transporte outbound-first:** realiza enrollment e renovação de certificado ECDSA P-256 junto ao `ms-provider` como instalação `kind: ai-hub`, assinando requisições com `PITAIYA-SIG-V1` e consumindo tarefas de dentro para fora (sem Ingress público no cluster).
- **Governança declarativa e killswitch ([ADR-0010](https://pitaiya.atlassian.net/wiki/spaces/AI/pages/8847369)):** antes de invocar qualquer modelo, calcula deterministicamente `min(killswitch_organizacao, service.yaml:ai.mode)` na ordem `off < diagnose < autofix` (padrão `diagnose`), além de validar criticidade mínima efetiva, alertas elegíveis e cooldown.
- **Orquestração single-pass econômica:** cada domínio realiza pré-coleta determinística em Python, uma única invocação estruturada ao `AIRunner` e pós-validação estática em código, evitando múltiplos agentes conversacionais que multiplicam custo e latência.
- **Adapter `AIRunner` e isolamento de privilégios:** suporta as CLIs headless `Claude Code`, `Codex CLI` e `Gemini CLI`, com fallback via LangChain usando a chave de API do cliente. O subprocesso da CLI roda sem `GIT_TOKEN`, sem chaves privadas da Pitaiya e sem shell arbitrário, restrito a leitura e edição no diretório temporário do job.
- **Git client-side e validação estática de diffs:** o orquestrador Python clona o repositório, remove credenciais remotas antes de acionar o `AIRunner`, valida sintaxe/AST, limita quantidade de linhas/arquivos e bloqueia alterações em `.github/`, `Dockerfile*`, `compose*`, `.env*`, chaves e no bloco `ai` do `service.yaml` antes de abrir o Pull Request.
- **Contratos compartilhados:** os envelopes `ai-job`, `ai-job-result` e o bloco `ai` do `service-manifest` vivem no repositório `contracts`.
- **Organização de pacotes e SOLID:** todo código de domínio segue Feature-Based Architecture + Clean Architecture + Dependency Injection na composição (`core/container/`), com interfaces declaradas via `typing.Protocol` e aplicação explícita de SOLID. A árvore obrigatória sob `src/` e as regras de camadas estão em [docs/architecture.md](../docs/architecture.md).
- **Especificação com OpenSpec:** o comportamento vive em `openspec/specs/` e evolui por propostas em `openspec/changes/` (`/openspec-explore`, `/openspec-propose`, `/openspec-apply-change`, `/openspec-archive-change`).
- **Repositório público:** confirme antes de publicar qualquer trecho derivado de fontes privadas (`contracts`, `ecossystem-station` ou Confluence).

## Backlog e referências

- Épico do serviço no Jira: [PTY-38](https://pitaiya.atlassian.net/browse/PTY-38) (`PTY-45` a `PTY-50`).
- Requisitos funcionais e não funcionais: [Requisitos do observer (ML) e do ms-ai-hub](https://pitaiya.atlassian.net/wiki/spaces/AI/pages/9240785).
- Contexto na Station: `context/ecosystem.md`, `context/observability.md` e `context/technical-debt.md`.

## Onde começar

Leia `openspec/config.yaml`, `service.yaml` e as tasks de [PTY-38](https://pitaiya.atlassian.net/browse/PTY-38). O healthcheck `/healthz` fica em `main.py`; o loop outbound de jobs e manutenção de credenciais entra por `python -m src.main` (`build_hub` em `src/core/container/container.py`). Protocolo, tabelas SQLite e variáveis de ambiente estão em [docs/identity-and-outbound.md](../docs/identity-and-outbound.md).
