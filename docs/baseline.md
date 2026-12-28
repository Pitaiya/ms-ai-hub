# Baseline do projeto e CI

## Python e dependências

O projeto exige Python 3.14 (`requires-python` no `pyproject.toml`) e usa `uv` com lockfile (`uv.lock`) versionado. As dependências de execução (`fastapi` e `langchain`) ficam em `[project]`. As de desenvolvimento (`ruff`, `mypy`, `pytest` e `httpx`) ficam em `[dependency-groups]` `dev`, que o `uv sync` instala por padrão sem misturá-las ao pacote de produção.

## Verificações estáticas e testes

- **Ruff:** lint (`ruff check .`) e checagem de formatação (`ruff format --check .`) com `target-version = "py314"`.
- **Mypy:** `strict = true`, aplicado a `main.py` e a `tests/` (`uv run mypy`).
- **Pytest:** descobre os testes em `tests/` e adiciona a raiz ao `sys.path` (`pythonpath = ["."]`) para importar os módulos do serviço diretamente.

O ponto de entrada HTTP é `main.py`, que expõe `GET /healthz` para verificação de vida do processo. A lógica de diagnóstico e de auto-correção é especificada separadamente antes de entrar no código, e o comportamento de cada domínio vive em `openspec/specs/`.

## Integração contínua

O workflow `.github/workflows/ci.yml` roda em pull requests e em push para `main`, com `permissions: contents: read`. Ele usa `actions/checkout` e `astral-sh/setup-uv` fixados por SHA de commit (o comentário ao lado indica a tag), `version` do `uv` alinhada ao `uv.lock` e cache do `uv` pela chave do lockfile. Depois de `uv sync --locked`, o job roda as cinco verificações da seção anterior como passos separados, para que a falha aponte direto a ferramenta que quebrou.

A mudança OpenSpec `establish-python-ci-baseline` registra a proposta deste baseline, arquivada após a entrega.
