# Design

## Context

O `ms-ai-hub` roda em container no cluster do cliente (Python 3.14, `uv`, FastAPI, LangChain), sem banco externo e sem `Ingress`. A CA do `ms-provider` emite certificados ECDSA P-256 de 7 dias e exige chave nova a cada renovação; a `api_key` é devolvida apenas no enrollment. O `ms-provider` verifica a assinatura sobre a string canônica `PITAIYA-SIG-V1\n<audience>\n<method>\n<target>\n<timestamp>\n<sha256-hex(body)>`, com assinatura ECDSA/SHA-256 em DER codificada em base64, certificado folha em DER base64 no header e janela de relógio de 5 minutos. O projeto exige Feature-Based + Clean Architecture + DI em `core/container/`, portas com `typing.Protocol`, `mypy` strict e SOLID.

## Goals / Non-Goals

**Goals:**

- Paridade bit a bit da string canônica e do formato de headers com `PITAIYA-SIG-V1`, comprovada pelo vetor oficial.
- Credenciais e estado de jobs duráveis em um único arquivo SQLite em volume do container, com permissão `0600` e diretório `0700`.
- Execução de handler exatamente uma vez por `job_id` perante redeliveries e reinícios, com reentrega do `ai-job-result` persistido quando o POST falha por rede/`5xx`.
- Resiliência a falhas transitórias (backoff exponencial com jitter) e parada segura com log claro em `401`/`403`.

**Non-Goals:**

- Executar `AIRunner` ou LLMs, clonar repositórios, gerar patches ou abrir PRs.
- Decidir política de governança (modo efetivo, criticidade, alertas permitidos, bloqueio por cooldown ou teto de PRs) — apenas persistir/consultar cooldown e contadores que a PTY-47 usará.
- Implementar o gateway de fila ou modificar schemas compartilhados.

## Decisions

1. **Portas em `application`/`domain` e adapters em `infrastructure` e `core/security`:** Protocols `KeyGenerator`, `RequestSigner` e `ProviderGateway` em `identity/application/`; `CredentialStore` em `identity/domain/repositories/`; `JobStore` em `jobs/domain/repositories/`; `JobGateway` e `JobHandler` em `jobs/application/`. Implementações concretas (`cryptography`, `httpx`, `sqlite3`) ficam nos adapters e a fiação só ocorre em `core/container/`. Domínio e aplicação não importam SQLite, `httpx`, `cryptography` ou `core/`.
2. **Chave privada e credenciais no SQLite protegido:** a chave privada fica em PKCS#8 PEM dentro da tabela de credenciais do mesmo arquivo SQLite (volume do pod), evitando dois locais para sincronizar. O helper de conexão cria o diretório com `0700` e ajusta o arquivo para `0600` em POSIX antes de abrir conexões subsequentes. Cada operação abre conexão curta (`sqlite3` stdlib) para evitar problemas de concorrência entre threads.
3. **Claim antes do handler, resultado persistido antes da entrega:** tabela `jobs` com `job_id` como `PRIMARY KEY` e estados (`running`, `pending_delivery`, `delivered`). `INSERT OR IGNORE` atômico faz `claim()` devolver `True` só na primeira vez. O handler roda uma vez; o resultado é salvo em `pending_delivery` antes do POST. Falha transitória na entrega retenta somente o POST a partir de `pending_results()`, nunca o handler. Resultados pendentes são reenviados no início do ciclo seguinte.
4. **Endpoints de jobs configuráveis:** base URL e paths de poll/entrega e audiência vêm de env (`AI_HUB_GATEWAY_URL`, `AI_HUB_JOBS_PATH` padrão `/v1/ai-jobs`, `AI_HUB_RESULTS_PATH` padrão `/v1/ai-jobs/results`, `AI_HUB_AUDIENCE` padrão `ms-ai-hub`). O `target` assinado é exatamente a string path+query passada ao cliente HTTP. Poll aceita `204`/corpo vazio, `{"jobs": [...]}` ou lista JSON simples. Entrega é `POST` com o JSON `ai-job-result` serializado canonicamente e enviado em bytes (`content=`), garantindo que o hash do corpo assinado corresponda aos bytes no fio.
5. **Assinatura ECDSA sem pré-hash duplicado:** `canonical_message` devolve os seis bytes de linhas unidos por `\n` sem `\n` final. `cryptography` `private_key.sign(canonical, ec.ECDSA(hashes.SHA256()))` aplica SHA-256 sobre o canônico uma única vez, equivalente ao `ecdsa.SignASN1` sobre `sha256.Sum256(canonical)` do `ms-provider`. O `target` usa `path` com query (`RequestURI`), método em maiúsculas e timestamp UTC `%Y-%m-%dT%H:%M:%SZ`.
6. **Loop sem threads extras:** `OutboundConsumer.run_forever(stop_event)` chama `renew_if_due()` (via callback `before_cycle` injetado) e depois executa `run_once()`. Assim renovação e consumo compartilham a mesma sequência e um `401`/`403` em renovação, poll ou entrega pausa tudo com uma única regra de log claro. O intervalo ocioso usa `stop_event.wait()` e o backoff usa função `sleep` injetada, com `random_value` injetado para testes determinísticos (fator de jitter `0.5 + random_value()` sobre `min(max_backoff, base * 2**attempt)`).

## Risks / Trade-offs

- **Enrollment com `kind` ainda não aceito pelo `ms-provider` em produção:** PTY-40 (`contracts`) e PTY-41 (`ms-provider`) estão em aberto; o cliente já envia `kind: "ai-hub"` conforme a especificação da PTY-40 e testa contra mock HTTP. Sem PTY-40/41 mergeados, o servidor atual responderia `400` (`DisallowUnknownFields`), comportamento que é reportado como falha de enrollment sem loop infinito.
- **Crash entre `claim()` e gravação do resultado:** o job permanece registrado como `running` e não executa de novo (at-most-once). É a escolha deliberada para cumprir "um job já processado não roda duas vezes" sem repetir efeitos colaterais de IA.
- **Retry de resultado `4xx` definitivo:** `4xx` fora `401`/`403` é logado como erro sem pausar o consumidor nem descartar silenciosamente o resultado; o resultado segue pendente para diagnóstico sem derrubar o loop.
