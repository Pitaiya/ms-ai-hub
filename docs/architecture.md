# Arquitetura e organização de pacotes

O `ms-ai-hub` segue **Feature-Based Architecture + Clean Architecture + Dependency Injection (na composição)**. Esta regra é obrigatória para todo código de domínio, aplicação ou infraestrutura novo (como os features `diagnostics` e `autofix`). A fiação concreta vive em `core/container` (`src/core/container/container.py`): o worker outbound roda por `src/main.py` (`python -m src.main`) e `main.py` na raiz mantém o `/healthz` HTTP.

## Estrutura de diretórios

```text
src/
├── features/
│   ├── users/
│   │   ├── domain/
│   │   │   ├── entities/
│   │   │   ├── repositories/
│   │   │   └── exceptions/
│   │   │
│   │   ├── application/
│   │   │   ├── use_cases/
│   │   │   ├── dto/
│   │   │   └── services/
│   │   │
│   │   ├── infrastructure/
│   │   │   ├── persistence/
│   │   │   ├── repositories/
│   │   │   └── external_services/
│   │   │
│   │   └── presentation/
│   │       ├── controllers/
│   │       ├── schemas/
│   │       └── routes/
│   │
│   └── products/
│       ├── domain/
│       ├── application/
│       ├── infrastructure/
│       └── presentation/
│
├── shared/
│   ├── domain/
│   ├── application/
│   ├── infrastructure/
│   └── presentation/
│
├── core/
│   ├── config/
│   ├── database/
│   ├── security/
│   └── container/
│
└── main.py
```

`users` e `products` no diagrama ilustram dois features quaisquer; no `ms-ai-hub`, os pacotes sob `src/features/` são os domínios do serviço (ex.: `diagnostics` e `autofix`). Um módulo só vai para `shared/` quando for de fato reutilizado por mais de um feature — não antecipe `shared/` para código de um único domínio.

## Responsabilidade das camadas e regra de dependência

- **`domain/`:** entidades, exceções de domínio e contratos de repositório (Protocols). Regra de negócio pura: não importa FastAPI, SQLAlchemy/SQLite, SDKs de LLM ou qualquer módulo de `infrastructure/` ou `presentation/`.
- **`application/`:** casos de uso (`use_cases/`), objetos de entrada/saída (`dto/`) e serviços de aplicação (`services/`). Orquestra entidades e depende apenas de `domain/` e de contratos Protocol — nunca de implementações concretas de infraestrutura.
- **`infrastructure/`:** implementações concretas de persistência (`persistence/`, `repositories/`) e clientes externos (`external_services/`, como CLIs headless, LangChain, Git ou APIs HTTP). Implementa os Protocols definidos nas camadas internas.
- **`presentation/`:** rotas (`routes/`), controllers (`controllers/`) e schemas HTTP/Pydantic (`schemas/`). Traduz entrada/saída HTTP e chama casos de uso da `application/`; não contém regra de negócio.
- **`core/`:** configuração (`config/`), banco de dados (`database/`), segurança (`security/`) e composição (`container/`). O `core/container/` é a **raiz de composição (composition root)**: o único lugar que instancia adapters concretos e os injeta nos casos de uso.
- **Regra de dependência da Clean Architecture:** as setas apontam sempre para dentro — `presentation` e `infrastructure` dependem de `application` e `domain`; `application` depende apenas de `domain`; `domain` não depende de nenhuma camada externa.

## Interfaces com Protocol

Python não possui palavra-chave nativa de `interface`. Por isso, toda abstração (portas de repositório, `AIRunner`, clientes Git, filas e serviços externos) é declarada com **`Protocol`** do pacote padrão `typing` (`from typing import Protocol`), sem adicionar dependência externa.

- Os Protocols ficam na camada que os consome (`domain/repositories/` ou `application/`), nunca em `infrastructure/`.
- O `mypy` (em modo `strict`) verifica conformidade estrutural e substituição em tempo de checagem estática; testes podem passar fakes simples que implementam os mesmos métodos, sem herança obrigatória da implementação concreta.

Exemplo:

```python
"""Repository Protocol port for diagnostic reports."""

from typing import Protocol


class ReportRepository(Protocol):
    def find(self, fingerprint: str) -> str | None:
        """Define the lookup port for a report by fingerprint; None when not yet reported."""
        ...

    def save(self, fingerprint: str, report: str) -> None:
        """Define the persistence port that stores a report deduplicated by fingerprint."""
        ...
```

```python
"""Use case for fetching a previously stored diagnostic report."""

from ..dto.report import ReportOutput
from ...domain.repositories.report_repository import ReportRepository


class GetReportUseCase:
    def __init__(self, repository: ReportRepository) -> None:
        """Inject the ReportRepository port so the use case never imports infrastructure."""
        self._repository = repository  # injeção por construtor

    def execute(self, fingerprint: str) -> ReportOutput | None:
        """Return the stored report wrapped in ReportOutput, or None if absent."""
        report = self._repository.find(fingerprint)
        return None if report is None else ReportOutput(report=report)
```

A instanciação de `SQLiteReportRepository` (ou de qualquer outro adapter) acontece somente em `core/container/`, que monta o caso de uso e o entrega à camada `presentation/` via dependency injection do FastAPI (`Depends`). Casos de uso nunca chamam construtores de classes de `infrastructure/` diretamente.

## Aplicação de SOLID

Todos os cinco princípios SOLID são requisito na revisão de código do `ms-ai-hub`:

- **S — Single Responsibility Principle (SRP):** cada classe e módulo tem um único motivo para mudar, delimitado pela sua camada. Entidades mudam por regra de negócio; casos de uso mudam por fluxo da aplicação; repositórios mudam por persistência; controllers mudam por contrato HTTP. Não misture acesso a dados ou chamada de LLM dentro de um caso de uso ou controller.
- **O — Open/Closed Principle (OCP):** casos de uso e serviços ficam abertos a extensão e fechados para modificação: adicionar um novo adapter (por exemplo, um novo provedor de `AIRunner` ou outro backend de persistência) significa criar uma nova classe que implementa o Protocol existente e registrá-la em `core/container/`, sem editar o caso de uso.
- **L — Liskov Substitution Principle (LSP):** qualquer implementação concreta ou fake de um Protocol deve poder substituir outra sem alterar o comportamento esperado pelo consumidor nem violar o contrato de tipos, exceções de domínio ou pré/pós-condições declaradas pela porta. Nunca lance exceções inesperadas de infraestrutura crua para cima: converta-as nas exceções de domínio definidas em `domain/exceptions/`.
- **I — Interface Segregation Principle (ISP):** prefira vários Protocols pequenos e específicos à necessidade de quem os usa (segregação de portas de leitura/escrita, portas separadas para execução de IA, Git e armazenamento) em vez de um Protocol monolítico que force implementações a declarar métodos que não usam.
- **D — Dependency Inversion Principle (DIP):** módulos de alto nível (`application` e `domain`) dependem de abstrações (`Protocol`), e módulos de baixo nível (`infrastructure`) dependem dessas abstrações — nunca o inverso. Toda dependência entra por injeção (preferencialmente via `__init__`), com a fiação centralizada na raiz de composição (`core/container/`).

## Docstrings obrigatórias (arquivos, pacotes e funções)

Esta regra vale para **toda tarefa de IA ou humana** e deve ser verificada antes de commitar (também está registrada em `AGENTS.md` e em `openspec/config.yaml`):

- **Todo arquivo `.py`:** deve começar com uma docstring de módulo (antes dos imports) explicando o que o módulo oferece e por que ele existe.
- **Todo pacote (`__init__.py`):** deve conter uma docstring de pacote descrevendo a responsabilidade do pacote e sua camada/papel na arquitetura. Não crie nem deixe `__init__.py` vazio.
- **Toda função e método:** deve ter docstring explicando **como funciona e por que existe** (mecanismo e motivo, não apenas repetir o nome). Aplica-se a `__init__`, métodos privados (`_foo`), métodos de `Protocol` (docstring acima do corpo `...`), funções aninhadas/callbacks e a helpers e testes em `tests/`. Ao alterar o comportamento de uma função, atualize a docstring no mesmo commit.
- **Estilo:** docstrings de código em inglês, curtas, entre `"""..."""`, com linhas de no máximo 100 caracteres (limite do Ruff). Documentação em `docs/` e artefatos OpenSpec continuam em português (pt-BR).
