# Design

## Context

Ver `proposal.md` — Why. O repositório já declara `requires-python = ">=3.14"`, dependências `fastapi[standard]` e `langchain` e `uv.lock`. O `main.py` expõe apenas `app = FastAPI(...)` e `GET /healthz`. A ADR-0008 fixa Python 3.14 com `uv` para o container client-side e exige qualidade verificável em CI antes das fases de diagnóstico e auto-fix. Este desenho não contraria a ADR-0008 nem a ADR-0010.

## Goals / Non-Goals

**Goals:**
- Um único comando por verificação, reproduzível localmente via `uv run` e idêntico ao que roda na CI.
- Checagem estática estrita desde o primeiro módulo para que os domínios futuros nasçam tipados.
- Feedback de CI rápido e com causa isolada por passo.

**Non-Goals:**
- Cobertura mínima obrigatória neste estágio ou empacotamento Docker da imagem de produção (são decisões de etapas posteriores de entrega).
- Criar uma estrutura de pacotes (`src/`) antes da existência dos módulos de domínio.

## Decisions

1. **Layout plano (`main.py` na raiz, `tests/` em subpasta) com `pythonpath = ["."]` no pytest.**
   - Por quê: mantém o ponto de entrada `uv run fastapi dev main.py` inalterado e permite `from main import app` nos testes sem mover arquivos existentes.
   - Alternativas consideradas: mover para `src/ms_ai_hub/` (quebraria o comando documentado no README e adicionaria churn sem necessidade) ou `tests/__init__.py` com `PYTHONPATH` manual (depende de variável de ambiente externa).

2. **Dependências de desenvolvimento em `[dependency-groups]` `dev` do `pyproject.toml`, com `uv.lock` único.**
   - Por quê: `uv sync` instala o grupo `dev` por padrão para desenvolvimento e CI, e separa dependências de teste/lint do conjunto de produção.
   - Alternativas consideradas: extras opcionais `[project.optional-dependencies]` (exigem `uv sync --extra dev` em todo lugar) ou requirements separados (foge do fluxo nativo do `uv`).

3. **Ruff para lint e formatação, Mypy em modo `strict` e Pytest sem plugin de cobertura neste momento.**
   - Por quê: cobre exatamente as ferramentas exigidas pelo critério de aceite da tarefa, com configuração concentrada no `pyproject.toml`.
   - Alternativas consideradas: adicionar `black` + `flake8` (duplicam o que o `ruff` já cobre em uma ferramenta só) ou `pytest-cov` agora (sem requisito de cobertura definido para este baseline).

4. **CI com `astral-sh/setup-uv` pinado por commit SHA, `version` do `uv` explícita e `uv sync --locked`.**
   - Por quê: fixar SHA evita quebrar a CI por retag de action de terceiros; fixar `version` do `uv` garante que a resolução do lockfile no CI usa a mesma versão usada para gerá-lo; `--locked` falha se `uv.lock` estiver desatualizado em relação ao `pyproject.toml`. Actions seguem `permissions: contents: read` e `persist-credentials: false` no checkout.
   - Alternativas consideradas: `pip install uv` em runner com `actions/setup-python` (adicciona passo extra sem pin de integridade equivalente).

## Risks / Trade-offs

- [Dependências de execução amarradas apenas por `>=` deixam o lockfile oscilar quando regenerado] → Mitigação: CI usa exclusivamente `uv sync --locked` e o `uv.lock` versionado é a referência.
- [Layout plano pode misturar módulos quando os domínios crescerem] → Mitigação: os pacotes `diagnostics` e `autofix` devem entrar em pacotes próprios na mudança OpenSpec que os especificar, sem migrar `main.py` agora.
