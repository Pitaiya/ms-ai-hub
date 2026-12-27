# Tasks

## 1. Configuração do projeto e lockfile

- [x] 1.1 Configurar grupo `dev` (`ruff`, `mypy`, `pytest`, `httpx`) e `[tool.ruff]`, `[tool.mypy]`, `[tool.pytest.ini_options]` em `pyproject.toml` e regenerar `uv.lock`; verificar com `uv sync --locked` em Python 3.14
- [x] 1.2 Revisar `service.yaml` e atualizar `README.md` e `docs/baseline.md` com as verificações; verificar revisando que a stack em `service.yaml` continua `python`, `fastapi` e `langchain` e que o `service.yaml` passa no schema `service-manifest` do `contracts`

## 2. Testes e verificação estática

- [x] 2.1 Criar `tests/test_main.py` testando `GET /healthz` via `TestClient`; verificar com `uv run pytest` passando
- [x] 2.2 Executar as checagens estáticas completas; verificar `uv run ruff check .`, `uv run ruff format --check .` e `uv run mypy` sem erros

## 3. Workflow de CI

- [x] 3.1 Criar `.github/workflows/ci.yml` com actions fixadas por SHA, `uv` 0.14.0, Python 3.14 e passos separados para `uv sync --locked`, ruff check, ruff format check, mypy e pytest; verificar que os mesmos comandos passam localmente e que o YAML é válido

## Workflow follow-up

- Confirmar a CI verde no PR do `ms-ai-hub` após push e revisão.
- Arquivar esta mudança (`openspec archive establish-python-ci-baseline`) após o merge, conforme o fluxo de entrega do repositório.
