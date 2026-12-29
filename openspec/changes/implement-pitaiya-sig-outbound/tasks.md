# Tasks

## 1. Dependências, configuração e segurança

- [x] 1.1 Adicionar `cryptography` e `httpx` às dependências de execução em `pyproject.toml`, incluir `src` no `files` do `mypy` e regenerar `uv.lock`; verificar `uv sync --locked` em Python 3.14
- [x] 1.2 Implementar `canonical_message` e assinatura `PITAIYA-SIG-V1` e geração de chave P-256/CSR em `core/security/`, e `HubSettings` por variáveis de ambiente em `core/config/`; verificar com teste do vetor oficial `vector-v1.json`

## 2. Identidade e ciclo de certificado

- [x] 2.1 Implementar entidades, exceções e Protocols (`CredentialStore`, `KeyGenerator`, `RequestSigner`, `ProviderGateway`) nas camadas internas de `identity`, sem importar infraestrutura
- [x] 2.2 Implementar `CredentialManager` (enrollment `kind: ai-hub`, reutilização no banco, renovação a partir do 5º dia com chave nova assinada pela chave antiga) e adapters `SQLiteCredentialStore`, `ProviderGateway` HTTP e crypto; verificar com `mypy` strict e testes com servidor HTTP mock e SQLite temporário

## 3. SQLite de jobs e consumidor outbound

- [x] 3.1 Implementar `Database` SQLite em `core/database/` (diretório `0700`, arquivo `0600`, schema compartilhado) e `SQLiteJobStore` (`claim` atômico, resultados pendentes, cooldowns, PRs abertos por repositório/URL); verificar deduplicação após reabertura do banco nos testes
- [x] 3.2 Implementar `GatewayClient` HTTP assinado (poll e entrega, normalização de envelope de poll, mapeamento `5xx`/rede vs `401`/`403`) e `OutboundConsumer` (claim antes do handler, resultado persistido antes de entregar, backoff exponencial com jitter, pausa em revogação) e fiação em `core/container/` e entrada `python -m src.main` (`src/main.py`); verificar com testes de integração em servidor HTTP mock e SQLite temporário

## 4. Documentação e verificação completa

- [x] 4.1 Criar `docs/identity-and-outbound.md` (ou documento equivalente em `docs/`) com protocolo, tabelas SQLite, variáveis de ambiente, limites e dependência PTY-40/41; atualizar `README.md`, revisar `service.yaml` e `handoff/README.md` sem publicar conteúdo privado
- [x] 4.2 Executar em Python 3.14/uv: `uv sync --locked`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy` e `uv run pytest` todos passando; rodar `openspec validate implement-pitaiya-sig-outbound --strict` sem erros
