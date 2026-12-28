# ms-ai-hub

Serviço client-side da Pitaiya para diagnóstico estruturado de alertas e correção automatizada de incidentes e débitos técnicos. Roda em container no ambiente do cliente, autentica-se junto ao `ms-provider` pelo protocolo `PITAIYA-SIG-V1` (`kind: ai-hub`) e consome tarefas por conexão de saída, sem exigir portas de entrada no cluster.

Consulte o [handoff](handoff/README.md) para escopo, decisões de arquitetura e limites de segurança.

## Arquitetura

O código de domínio segue **Feature-Based Architecture + Clean Architecture + Dependency Injection** na raiz de composição (`core/container/`), organizado em `src/features/<feature>/{domain,application,infrastructure,presentation}` além de `src/shared/` e `src/core/`. Interfaces (portas) são declaradas com `typing.Protocol` (sem pacote externo), injetadas por construtor, e o design aplica **SOLID** em todas as camadas. Regras e árvore completa em [docs/architecture.md](docs/architecture.md).

## Pré-requisitos

- Python 3.14+
- [`uv`](https://docs.astral.sh/uv/)

## Executar localmente

```sh
uv sync
uv run fastapi dev main.py
```

## Verificar

O lockfile `uv.lock` é versionado e as dependências de desenvolvimento ficam no grupo `dev` do `pyproject.toml` (`ruff`, `mypy`, `pytest` e `httpx` para os testes HTTP).

```sh
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest
```

A CI (`.github/workflows/ci.yml`) roda esses mesmos passos com Python 3.14 e `uv` em pull requests e em push para `main`, com actions fixadas por SHA de commit. O desenho do baseline está em [docs/baseline.md](docs/baseline.md), e a proposta OpenSpec correspondente é a mudança `establish-python-ci-baseline` (em `openspec/changes/`, arquivada após o merge).
