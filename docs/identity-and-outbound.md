# Identidade `PITAIYA-SIG-V1`, estado SQLite e consumo outbound

Este documento descreve o transporte autenticado e o estado local implementados na task `PTY-46` (capabilities OpenSpec `client-identity` e `outbound-jobs`, mudança `implement-pitaiya-sig-outbound`), seguindo a ADR-0008. Execução de CLIs/LLMs, clonagem Git, abertura de PRs e o gate de governança ficam nas tasks seguintes (PTY-47 em diante).

## Arquitetura e camadas

Os features ficam sob `src/features/`:

- `identity`:
  - `domain/`: entidades `IssuedCredentials` e `StoredCredentials`, e a porta `CredentialStore` (`typing.Protocol`).
  - `application/`: `CredentialManager` (enrollment, renovação e assinatura de requisições) e as portas `KeyGenerator`, `RequestSigner` e `ProviderGateway`.
  - `infrastructure/`: `SQLiteCredentialStore` e `HttpProviderGateway` (cliente HTTP para o `ms-provider`).
- `jobs`:
  - `domain/`: entidade `AiJob` (valida o envelope mínimo de `ai-job` v1 na fronteira) e a porta `JobStore`.
  - `application/`: `OutboundConsumer`, `UnconfiguredJobHandler` e as portas `AuthHeaders`, `JobGateway` e `JobHandler`.
  - `infrastructure/`: `SQLiteJobStore` e `GatewayClient`.

Os adapters criptográficos (`PitaiyaSigV1Signer`, `ECDSAKeyGenerator`), o banco (`Database`) e as configurações (`HubSettings`) ficam em `src/core/`, e toda fiação concreta acontece na raiz de composição `src/core/container/container.py` (`build_hub`). Domínio e aplicação não importam `sqlite3`, `httpx`, `cryptography` nem `core/`.

## Protocolo `PITAIYA-SIG-V1`

A string canônica tem seis linhas unidas por `\n` (sem `\n` ao final):

```text
PITAIYA-SIG-V1
<audience>
<METODO_HTTP_MAIUSCULO>
<path-com-query-exatamente-como-enviado>
<timestamp RFC 3339 UTC YYYY-MM-DDTHH:MM:SSZ>
<sha256 em hex minusculo dos bytes exatos do corpo>
```

A assinatura é ECDSA P-256 com SHA-256 sobre esses bytes (equivalente a `ecdsa.SignASN1` sobre `sha256.Sum256(canonical)`), serializada em ASN.1 DER e codificada em base64 padrão. Os quatro headers enviados são:

| Header | Conteúdo |
| --- | --- |
| `Pitaiya-Timestamp` | RFC 3339 em UTC sem frações de segundo |
| `Pitaiya-Certificate` | DER do certificado folha em base64 padrão |
| `Pitaiya-Signature` | Assinatura DER em base64 padrão |
| `Pitaiya-Api-Key` | `api_key` da instalação |

`tests/test_signing.py` reproduz a string canônica e verifica a assinatura do vetor oficial `vector-v1.json` (`tests/data/vector-v1.json`, copiado do testdata público do `ms-provider`) com a chave pública do próprio certificado. Renovações usam sempre a audiência `ms-provider`; chamadas ao gateway usam `AI_HUB_AUDIENCE` (padrão `ms-ai-hub`).

## Enrollment e renovação de certificado

- **Chave e CSR locais:** cada enrollment ou renovação gera um par novo de chaves ECDSA P-256; só o CSR PKCS#10 em PEM viaja. A chave privada nunca é transmitida.
- **Enrollment:** quando o SQLite não tem credenciais, `POST /v1/enrollments` envia JSON com `schema_version: 1`, `enrollment_token`, `csr`, `observer_version`, `kind: "ai-hub"` (e `cluster`, se configurado). A resposta grava chave privada (PKCS#8 PEM), certificado, cadeia, `api_key`, `expires_at` e `renew_after` na tabela `credentials` do SQLite. Se `renew_after` for omitido pelo servidor, assume `now + 5 dias`.
- **Permissões:** em sistemas POSIX o diretório criado para o banco recebe `0700` e o arquivo SQLite recebe `0600`.
- **Renovação:** `renew_if_due()` só chama `POST /v1/renewals` quando `now >= renew_after` (com certificados de 7 dias, `renew_after` cai no 5º dia). A requisição é assinada com a chave privada e o certificado **atuais** e leva o `csr` da **chave nova** no corpo `{schema_version: 1, csr}`. Em sucesso, chave privada e certificado novos são gravados juntos e a `api_key` anterior é preservada (renovação não devolve `api_key`). Falhas `401`/`403` não sobrescrevem as credenciais anteriores.
- **Dependência de servidor (`kind`):** o `ms-provider` publicado ainda rejeita campos desconhecidos no enrollment até que PTY-40 (schema `enrollment-request` com `kind`) e PTY-41 (persistência e validação de `kind` no `ms-provider`) sejam entregues. Este cliente já envia `kind: "ai-hub"` conforme especificado na PTY-40; os testes validam o fluxo completo contra servidor HTTP mock. Se o servidor responder `4xx` no enrollment, o loop trata como falha permanente e aplica backoff, sem tentar consumir jobs sem identidade.

## SQLite local

Tabela única de arquivo configurável por `AI_HUB_SQLITE_PATH` (monte um volume persistente no pod, por exemplo `/data/ai-hub.sqlite3`). Todas as operações usam conexões curtas com transação (commit no sucesso, rollback em exceção):

| Tabela | Chave | Uso |
| --- | --- | --- |
| `credentials` | `id = 1` | chave privada PEM, certificado, cadeia, `api_key`, `expires_at`, `renew_after` |
| `jobs` | `job_id` | estado (`running`, `pending_delivery`, `delivered`) e `result_json` persistido |
| `cooldowns` | `cooldown_key` | instante ISO-8601 `until` da janela de cooldown |
| `open_prs` | `(repo, url)` | conjunto de Pull Requests abertos reportados por repositório |

Portas expostas por `JobStore` para uso do gate de governança na PTY-47:

- `set_cooldown(key, until)` e `cooldown_until(key)`: leitura/escrita da janela de cooldown por chave (serviço/alerta/fingerprint). A chave e a duração são decididas pela política, não pelo transporte.
- `add_open_pr(repo, url)`, `remove_open_pr(repo, url)` e `count_open_prs(repo)`: contagem por repositório idempotente por URL (registrar o mesmo PR duas vezes conta uma vez). O loop outbound não inventa contagem a partir de jobs; a atualização ocorre quando um executor registrar ou encerrar PRs.

## Loop outbound de jobs

Entrada do worker: `uv run python -m src.main` (sinais `SIGTERM`/`SIGINT` encerram o loop com limpeza). O `/healthz` continua em `main.py` (`uv run fastapi dev main.py`), sem abrir porta de consumo para jobs.

Ordem de cada ciclo (`OutboundConsumer.run_once()`):

1. `before_cycle` (no container: garante enrollment e chama `renew_if_due()`). `401`/`403` pausam tudo; erros transitórios ou rejeições `4xx` dormem com backoff e encerram o ciclo.
2. Reenvio de resultados pendentes (`pending_results()`) antes de buscar jobs novos. Falha transitória de rede/`5xx` aplica backoff e interrompe o ciclo atual.
3. `GET` de poll (`jobs_path`) assinado com corpo vazio. Respostas aceitas: `204`/corpo vazio, `{"jobs": [...]}` ou lista JSON simples. Jobs com envelope inválido para `ai-job` v1 são logados e ignorados.
4. Para cada job válido: `store.claim(job_id)` faz `INSERT OR IGNORE` atômico — se já existir, retorna `False` e o handler **não roda**. Em job novo, chama `JobHandler.handle(job)`, grava o `ai-job-result` (forçando `schema_version: 1` e `job_id` correspondentes) em `pending_delivery` **antes** do POST e só marca `delivered` após resposta `2xx`.

`JobHandler` é um Protocol injetado por construtor; até as tasks de diagnóstico/autofix chegarem, o container usa `UnconfiguredJobHandler`, que devolve resultado `skipped` com `reason` (compatível com `ai-job-result` v1) sem invocar modelo ou Git.

### Resiliência e backoff

- Falhas de transporte (`httpx.TransportError`, timeouts, conexão recusada/queda sem resposta) e status `5xx` geram `TransientRequestError`. O backoff dorme `min(backoff_max, base * 2**attempt) * (0.5 + random())` segundos (fator de jitter entre `0.5` e `1.5`) e incrementa `attempt`. Um poll bem-sucedido reinicia `attempt`.
- Quando a entrega falha por rede/`5xx`, o `job_id` já está em `jobs` e o resultado já está salvo: nas próximas voltas o cliente reenvia **somente o POST**, nunca executa o handler de novo. Isso também vale após reinício do processo.
- `401` ou `403` em poll, entrega ou renovação levantam `RevokedInstallationError`. `run_forever` captura esse erro, registra em nível `ERROR` uma mensagem explícita (`Outbound consumption paused: installation revoked or unauthorized (HTTP 401/403)...`) e encerra o loop imediatamente, sem dormir nem repetir requisições.
- Demais `4xx` geram `PermanentRequestError`: são logados em erro sem derrubar o processo nem entrar em laço apertado. Resultados rejeitados com `4xx` continuam registrados localmente para diagnóstico.

## Variáveis de ambiente

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `AI_HUB_PROVIDER_URL` | `http://localhost:8080` | URL base do `ms-provider` |
| `AI_HUB_GATEWAY_URL` | valor de `AI_HUB_PROVIDER_URL` | URL base do gateway de jobs |
| `AI_HUB_ENROLLMENT_TOKEN` | `""` | token de uso único (obrigatório no primeiro boot, mínimo 16 caracteres) |
| `AI_HUB_CLUSTER` | omitido | identificador de cluster opcional enviado no enrollment |
| `AI_HUB_VERSION` | `0.1.0` | versão enviada em `observer_version` no enrollment |
| `AI_HUB_AUDIENCE` | `ms-ai-hub` | audiência da assinatura nos requests do gateway |
| `AI_HUB_JOBS_PATH` | `/v1/ai-jobs` | path (com query opcional) do poll |
| `AI_HUB_RESULTS_PATH` | `/v1/ai-jobs/results` | path do POST de `ai-job-result` |
| `AI_HUB_SQLITE_PATH` | `./data/ai-hub.sqlite3` | caminho do arquivo SQLite no volume do container |
| `AI_HUB_POLL_INTERVAL_SECONDS` | `5.0` | intervalo ocioso entre ciclos bem-sucedidos |
| `AI_HUB_REQUEST_TIMEOUT_SECONDS` | `30.0` | timeout HTTP dos clientes |
| `AI_HUB_BACKOFF_BASE_SECONDS` | `1.0` | base do backoff exponencial |
| `AI_HUB_BACKOFF_MAX_SECONDS` | `60.0` | teto do backoff exponencial (antes do jitter) |

## Verificação

`tests/test_signing.py`, `tests/test_credentials.py`, `tests/test_sqlite_jobs.py`, `tests/test_gateway_client.py` e `tests/test_consumer.py` usam `tmp_path` para SQLite e servidor HTTP local mock (`http.server` em `127.0.0.1` com porta efêmera), além de fakes de Protocol e `httpx.MockTransport`. Rodam em CI via `uv run pytest`, junto a `uv sync --locked`, `uv run ruff check .`, `uv run ruff format --check .` e `uv run mypy`.
