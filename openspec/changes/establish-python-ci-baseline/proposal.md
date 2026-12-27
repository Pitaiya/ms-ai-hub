# Proposal

## Why

O `ms-ai-hub` tem hoje apenas o esqueleto FastAPI (`main.py` com `/healthz`), sem configuração de lint, tipagem estática, testes automatizados ou pipeline de integração contínua. Sem um baseline reproduzível e verificável em CI, as próximas tarefas do épico de IA não têm como impedir regressões de estilo, tipo ou comportamento antes do merge.

## What Changes

- Configurar grupo de dependências `dev` no `pyproject.toml` (`ruff`, `mypy`, `pytest` e `httpx` para testes HTTP) e regenerar o `uv.lock` versionado.
- Padronizar configurações de `ruff` (lint com regras `E`, `F`, `I` e checagem de formato com `target-version = "py314"`), `mypy` em modo `strict` sobre `main.py` e `tests/`, e `pytest` descobrindo `tests/` com a raiz no `sys.path`.
- Adicionar um teste de unidade para o endpoint existente `GET /healthz`, cobrindo status HTTP 200 e corpo JSON `{"status": "ok"}` sem alterar `main.py`.
- Criar workflow `.github/workflows/ci.yml` em Python 3.14 com `uv`, cache do `uv`, actions fixadas por SHA de commit e passos separados para `uv sync --locked`, ruff check, ruff format check, mypy e pytest.
- Documentar os comandos de verificação no `README.md` e o desenho do baseline em `docs/baseline.md`, mantendo `service.yaml` alinhado.

**Fora do escopo:** implementar os casos de uso dos domínios `diagnostics` e `autofix` (AIRunner, clonagem Git, validação estática de diffs de correção, SQLite de estado ou consumo outbound de `ai-job`), alterar `service-manifest`, `ai-job` ou `ai-job-result` neste repositório, ou modificar o comportamento de `/healthz`.

## Capabilities

### New Capabilities

Nenhuma: esta mudança é de ferramental e CI (`skip_specs: true`), sem alteração de comportamento funcional do serviço.

### Modified Capabilities

Nenhuma.

## Impact

- **Repositório afetado diretamente:** `ms-ai-hub` (`pyproject.toml`, `uv.lock`, `tests/`, `.github/workflows/ci.yml`, `README.md`, `docs/baseline.md`); `service.yaml` teve metadados revisados e permanecem corretos. `main.py` não muda.
- **Dependências:** entram apenas dependências de desenvolvimento no grupo `dev`, não alterando as dependências de execução da imagem.
- **Decisões e repositórios relacionados:** segue a decisão de stack client-side Python 3.14 com `uv` da [ADR-0008](https://pitaiya.atlassian.net/wiki/spaces/AI/pages/9142280) e respeita a governança da [ADR-0010](https://pitaiya.atlassian.net/wiki/spaces/AI/pages/8847369) ao não introduzir automação que escreva no bloco `ai` do `service.yaml`. Os schemas `service-manifest`, `ai-job` e `ai-job-result` pertencem ao repositório `contracts` e são entregues no PR companheiro da PTY-45, sem edição neste repositório.
