# Spec Delta

## Purpose

Define a identidade criptográfica do `ms-ai-hub` como instalação `kind: ai-hub`: assinatura `PITAIYA-SIG-V1` idêntica à referência do `ms-provider`, enrollment inicial, armazenamento protegido em SQLite e renovação automática a partir do quinto dia com chave ECDSA P-256 nova.

## ADDED Requirements

### Requirement: Assinatura PITAIYA-SIG-V1 canônica

O cliente SHALL assinar com ECDSA P-256/SHA-256 (ASN.1 DER em base64) a string canônica `PITAIYA-SIG-V1`, audience, método maiúsculo, target, timestamp e hash SHA-256 hex do corpo unidos por `\n` sem `\n` final, enviando os headers `Pitaiya-Timestamp`, `Pitaiya-Certificate` (DER em base64), `Pitaiya-Signature` e `Pitaiya-Api-Key`.

#### Scenario: Verificação contra o vetor oficial

- **WHEN** o cliente monta a string canônica a partir do `vector-v1.json` oficial (audience `ms-vigilant`, método `POST`, target `/v1/batches`, body `{"schema_version":1}` e timestamp do vetor)
- **THEN** o timestamp tem formato RFC 3339 UTC sem frações, o `target` inclui path e query exatos, e a assinatura `Pitaiya-Signature` do vetor verifica com a chave pública ECDSA P-256 do certificado em `Pitaiya-Certificate`

#### Scenario: Corpo ou target alterados não verificam

- **WHEN** uma requisição assinada tem o corpo ou o `target` alterado antes da verificação
- **THEN** a verificação da assinatura ECDSA com a chave pública do certificado falha

### Requirement: Enrollment inicial como kind ai-hub

Sem credenciais locais, o cliente SHALL gerar chave ECDSA P-256 e CSR PKCS#10 PEM locais e chamar `POST /v1/enrollments` com `schema_version: 1`, `enrollment_token`, `csr`, `observer_version` e `kind: "ai-hub"` (nunca enviando a chave privada). MUST persistir chave, certificado, cadeia, `api_key`, `expires_at` e `renew_after` em SQLite, com permissão POSIX `0700` no diretório e `0600` no arquivo.

#### Scenario: Primeiro boot gera e grava credenciais

- **WHEN** o cliente inicia com banco SQLite vazio e um `enrollment_token` válido
- **THEN** envia enrollment com `kind: "ai-hub"` e CSR de chave P-256 nova, grava as credenciais no SQLite com permissões restritas e não precisa refazer enrollment ao reabrir o mesmo banco

#### Scenario: Reabertura do banco reutiliza credenciais

- **WHEN** o banco SQLite já contém credenciais e o cliente é reiniciado
- **THEN** carrega chave privada, certificado e `api_key` persistidos sem emitir novo `POST /v1/enrollments`

### Requirement: Renovação automática a partir do 5º dia

Quando `now >= renew_after` (do servidor, ou quinto dia após emissão se omitido), o cliente SHALL gerar chave ECDSA P-256 nova e chamar `POST /v1/renewals` com `schema_version: 1` e novo `csr`, assinado com a chave e o certificado atuais e audience `ms-provider`. MUST gravar chave privada e certificado novos de forma consistente e preservar `api_key` quando a resposta não trouxer outra.

#### Scenario: Antes do quinto dia não renova

- **WHEN** o relógio local está antes de `renew_after`
- **THEN** `renew_if_due()` retorna falso e nenhuma requisição de renovação é enviada

#### Scenario: No quinto dia rotaciona chave e certificado

- **WHEN** o relógio local atinge `renew_after`
- **THEN** o cliente gera chave P-256 diferente da anterior, envia `POST /v1/renewals` com assinatura válida da chave antiga, grava a nova chave privada correspondente ao novo certificado e mantém a mesma `api_key`

#### Scenario: Revogação durante a renovação

- **WHEN** `POST /v1/renewals` responde `401` ou `403`
- **THEN** o cliente sinaliza revogação da instalação para o consumidor, que pausa o consumo e registra erro claro em log
