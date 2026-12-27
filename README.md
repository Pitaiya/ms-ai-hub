# ms-ai-hub

Serviço client-side da Pitaiya para diagnóstico estruturado de alertas e correção automatizada de incidentes e débitos técnicos. Roda em container no ambiente do cliente, autentica-se junto ao `ms-provider` pelo protocolo `PITAIYA-SIG-V1` (`kind: ai-hub`) e consome tarefas por conexão de saída, sem exigir portas de entrada no cluster.

Consulte o [handoff](handoff/README.md) para escopo, decisões de arquitetura e limites de segurança.

## Pré-requisitos

- Python 3.14+
- [`uv`](https://docs.astral.sh/uv/)

## Executar localmente

```sh
uv sync
uv run fastapi dev main.py
```
