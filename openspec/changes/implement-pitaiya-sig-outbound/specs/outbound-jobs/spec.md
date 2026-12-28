# Spec Delta

## Purpose

Define o estado local em SQLite e o loop outbound-first do `ms-ai-hub` para consumir `ai-job` e entregar `ai-job-result` por conexão de saída assinada, sem portas de entrada, garantindo idempotência por `job_id`, retenção de cooldown e contagem de PRs abertos, com resiliência a falhas transitórias e parada segura quando a instalação é revogada.

## ADDED Requirements

### Requirement: Idempotência de jobs em SQLite

O banco SQLite local SHALL registrar o claim de `job_id` antes de invocar o handler de execução e impedir que o mesmo `job_id` volte a executar em redeliveries do poll ou após reinício do processo. O resultado `ai-job-result` retornado pelo handler MUST ser persistido em SQLite antes da tentativa de entrega HTTP.

#### Scenario: Job repetido no mesmo poll e em poll posterior

- **WHEN** o gateway entrega dois jobs com o mesmo `job_id` na mesma resposta e o devolve novamente num poll seguinte
- **THEN** o handler injetado é invocado apenas uma vez para esse `job_id` e o consumidor entrega um único resultado

#### Scenario: Resultado não reexecuta handler quando entrega falha

- **WHEN** o handler já produziu resultado para um `job_id` mas o `POST` de entrega falhou com `5xx` ou erro de rede
- **THEN** num ciclo posterior o cliente reenvia o resultado persistido em `pending_results` sem chamar o handler novamente

### Requirement: Janelas de cooldown e contador de PRs abertos

A camada SQLite SHALL armazenar e consultar janelas de cooldown por chave informada (`set_cooldown`, `cooldown_until`) e manter contagem de Pull Requests abertos por repositório (`count_open_prs`) de forma idempotente por URL (`add_open_pr` repetido para o mesmo par repositório/URL conta uma única vez; `remove_open_pr` remove somente o PR indicado). Esta mudança persiste e expõe esses dados, sem implementar a política de governança que os avalia.

#### Scenario: Janela de cooldown expira por tempo

- **WHEN** um cooldown é registrado para uma chave com instante limite `until`
- **THEN** `cooldown_until` devolve `until` enquanto não houver outro valor registrado, permitindo ao avaliador de política comparar com o relógio atual

#### Scenario: Contagem de PRs por repositório é idempotente por URL

- **WHEN** o mesmo `pull_request.url` é adicionado duas vezes para o repositório `acme/payments` e outro PR diferente é adicionado para `acme/other`
- **THEN** `count_open_prs("acme/payments")` retorna `1` e `count_open_prs("acme/other")` retorna `1`

### Requirement: Poll outbound autenticado e formatos aceitos

O cliente SHALL buscar jobs por requisição HTTP de saída assinada em `PITAIYA-SIG-V1` e entregar resultados por `POST` com corpo JSON compatível com `ai-job-result` v1 e os quatro headers de assinatura. O cliente aceita em resposta de poll `204` ou corpo vazio (zero jobs), objeto `{"jobs": [...]}` ou lista JSON de jobs. URLs, paths e audiência do gateway MUST ser configuráveis por ambiente, com defaults `GET /v1/ai-jobs`, `POST /v1/ai-jobs/results` e audiência `ms-ai-hub`.

#### Scenario: Poll recebe lista ou envelope jobs

- **WHEN** o servidor de gateway responde `200` com `{"jobs": [job]}` ou diretamente `[job]` ou `204`
- **THEN** o cliente interpreta os jobs corretamente e assina cada requisição com `target` igual ao path com query efetivamente enviado

### Requirement: Backoff exponencial com jitter em falhas transitórias

Em quedas de rede (erro de transporte/timeout) ou respostas HTTP `5xx` no poll ou na entrega de resultados, o consumidor SHALL aplicar backoff exponencial limitado por um teto configurável e multiplicado por jitter (fator entre `0.5` e `1.5`) antes de tentar novamente, sem pausar permanentemente o loop. Após uma requisição bem-sucedida, o contador de tentativas de backoff MUST ser reiniciado.

#### Scenario: 5xx e falha de rede crescem exponencialmente e recuperam

- **WHEN** o poll recebe sequência `503`, `502` e falha de conexão antes de voltar a responder `200`
- **THEN** os intervalos de sleep de backoff crescem exponencialmente com jitter (para `random=0`, fatores `0.5`, `0.5*2`, `0.5*4` da base) e o consumo continua após a recuperação

### Requirement: Pausa imediata com erro claro em revogação

Quando o poll, a entrega de resultado ou a renovação de certificado receber HTTP `401` ou `403`, o consumidor MUST parar o loop de consumo imediatamente, sem aplicar backoff de retentativa, e registrar em nível `ERROR` mensagem clara informando revogação/não autorização da instalação e a pausa do consumo.

#### Scenario: Poll responde 401 ou 403

- **WHEN** o gateway responde `401` ou `403` em uma tentativa de poll
- **THEN** o loop `run_forever` termina sem fazer novas requisições de poll e registra log de erro claro mencionando revogação/`401`/`403` e a pausa do consumo

#### Scenario: Entrega de resultado responde 403

- **WHEN** o `POST` de `ai-job-result` recebe `403` de instalação revogada
- **THEN** o loop termina imediatamente sem nova entrega nem nova execução de handler e registra erro claro em log
