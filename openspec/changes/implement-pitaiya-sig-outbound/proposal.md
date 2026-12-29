# Proposal

## Why

O `ms-ai-hub` hoje tem apenas o esqueleto `/healthz`. Para operar dentro do cluster do cliente sem nenhuma porta de entrada, ele precisa autenticar-se junto ao `ms-provider` como instalação `kind: ai-hub`, assinar requisições em `PITAIYA-SIG-V1`, renovar o certificado antes da expiração e manter estado local durável em SQLite para não executar o mesmo job duas vezes nem perder resultados quando a rede ou o gateway oscilarem. Esta mudança cobre a task `PTY-46`.

## What Changes

- Implementar o protocolo criptográfico `PITAIYA-SIG-V1` (ECDSA P-256, assinatura ASN.1 DER em base64, timestamp RFC 3339 em UTC sem frações, SHA-256 hex do corpo e string canônica de seis linhas), validado contra o vetor público oficial `vector-v1.json`.
- Implementar enrollment em `POST /v1/enrollments` com `kind: "ai-hub"`, chave privada ECDSA P-256 gerada localmente (nunca transmitida) e CSR PKCS#10 em PEM, persistindo credenciais em SQLite com permissões restritas (`0600` no arquivo e `0700` no diretório em sistemas POSIX).
- Implementar renovação automática a partir do quinto dia (`renew_after` ou quinto dia após emissão quando ausente) em `POST /v1/renewals`, assinada com a chave e o certificado anteriores e gerando sempre um novo par de chaves, preservando a `api_key` quando a renovação não devolve outra.
- Implementar persistência SQLite embarcada para credenciais, deduplicação/claim de `job_id`, resultados aguardando entrega, janelas de cooldown por chave e contador de Pull Requests abertos por repositório (registrados por URL, sem duplicidade).
- Implementar consumidor outbound de `ai-job` e entrega de `ai-job-result` por requisições de saída assinadas em `PITAIYA-SIG-V1`: claim antes de invocar o handler injetado, gravação do resultado antes da entrega, backoff exponencial com jitter em falhas de rede ou HTTP `5xx` e pausa imediata com erro claro em log em `401`/`403` (instalação revogada ou sem permissão).
- Adicionar `cryptography` e `httpx` às dependências de execução e atualizar `uv.lock`, documentação (`docs/` e `README.md`) e `service.yaml`.

**Fora do escopo:** execução de CLIs/LLMs (`AIRunner`), clonagem de repositórios Git, abertura de Pull Requests, avaliação do gate de governança (`min(killswitch, ai.mode)`, criticidade, `allowed_alerts`, aplicação de cooldown/`max_open_prs` na decisão de executar — PTY-47) e qualquer alteração em `contracts`, `ms-provider` ou na implementação do gateway em nuvem.

## Capabilities

### New Capabilities

- `client-identity`: assinatura `PITAIYA-SIG-V1`, enrollment `kind: ai-hub`, armazenamento protegido de credenciais e renovação automática a partir do 5º dia com nova chave ECDSA P-256.
- `outbound-jobs`: persistência SQLite local de idempotência, cooldown e PRs abertos, e loop outbound de consumo de `ai-job` e entrega de `ai-job-result` resiliente a falhas transitórias e parado em revogação.

### Modified Capabilities

Nenhuma.

## Impact

- **Repositório afetado diretamente:** `ms-ai-hub` (código sob `src/`, `pyproject.toml`, `uv.lock`, `tests/`, `README.md`, `docs/` e `service.yaml` revisado; `main.py` raiz preserva `/healthz` e o worker outbound fica acessível por `python -m src.main`).
- **Decisões relacionadas:** segue [ADR-0008](https://pitaiya.atlassian.net/wiki/spaces/AI/pages/9142280) (execução client-side, `PITAIYA-SIG-V1` com `kind: ai-hub`, SQLite local e consumo outbound-first) e respeita os limites da [ADR-0010](https://pitaiya.atlassian.net/wiki/spaces/AI/pages/8847369) (campos de governança avaliados em task posterior, sem escrita automatizada no bloco `ai`).
- **Contratos e dependências externas:** consome os schemas `ai-job` e `ai-job-result` v1 já publicados no repositório `contracts` (sem alterá-los) e os endpoints `/v1/enrollments` e `/v1/renewals` do `ms-provider`. O envio de `kind` no enrollment segue a especificação da PTY-40 (`enrollment-request` com `kind` opcional) e exige PTY-40 e PTY-41 concluídas no servidor para aceite real; nesta task a validação é feita com servidor HTTP mock. Como os endpoints HTTP da fila em nuvem não são parte do contrato público versionado, URLs, paths e audiência do gateway são configuráveis por variáveis de ambiente.
