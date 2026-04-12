# AI Incident Diagnosis Agent

An agent that diagnoses Kubernetes incidents the way an on-call SRE would: it
pulls Prometheus metrics, pod logs, and cluster events, grounds its reasoning in
a RAG corpus of runbooks, and produces a **cited root-cause report**. Claude
drives the investigation, and every piece of cluster and knowledge-base access
is exposed through a **Model Context Protocol (MCP)** server.

> Stack: Python · Anthropic Claude · MCP · Kubernetes · Prometheus · RAG · ChromaDB

---

## What it does

Given an alert like `HighErrorRate firing for service/orders-api`, the agent:

1. Triages the cluster (`list_pods`, `get_events`) to find the unhealthy workload.
2. Confirms with `get_pod_logs` and `query_prometheus` (real PromQL), and
   separates *the workload being broken* from *a dependency being broken*.
3. Retrieves remediation guidance from the runbook knowledge base
   (`search_runbooks`, ChromaDB vector search).
4. Emits a structured report: summary, root cause, evidence, and
   **recommendations that each cite a runbook section**.

## Architecture

```
                 ┌──────────────────────────────────────────┐
   alert  ─────► │  Agent (agent.py)                          │
                 │   • Anthropic Messages API tool-use loop   │
                 │   • MCP client (stdio)                     │
                 └───────────────┬────────────────────────────┘
                                 │  MCP protocol (tool discovery + calls)
                 ┌───────────────▼────────────────────────────┐
                 │  MCP server (mcp_server.py, FastMCP)        │
                 │  tools: query_prometheus · list_pods ·      │
                 │         get_pod_logs · get_events ·         │
                 │         search_runbooks                     │
                 └───┬──────────────┬───────────────┬──────────┘
                     │              │               │
             ┌───────▼──┐   ┌───────▼──────┐  ┌─────▼─────────┐
             │Prometheus│   │ Kubernetes   │  │  ChromaDB     │
             │ HTTP API │   │ API (RO RBAC)│  │  (runbooks)   │
             └──────────┘   └──────────────┘  └───────────────┘
```

The agent never touches Prometheus/K8s/ChromaDB directly. It talks to the MCP
server, which is the single, real protocol boundary. That is the load-bearing
sense of "powered by Claude through MCP".

## Component map

| Capability | Where it lives |
|---|---|
| Claude tool-use loop over MCP | `agent.py` (MCP client + tool-use loop) + `mcp_server.py` (FastMCP server) |
| Kubernetes deployment | `deploy/`: `Deployment`, read-only `ServiceAccount`/RBAC, chaos workloads |
| Prometheus queries | `prometheus_client.py` (PromQL over the Prometheus HTTP API) |
| Metrics, logs, and runbook retrieval | `k8s_client.py`, `rag/indexer.py`, `rag/retriever.py` |
| Root-cause reports across 6 scenarios | `scenarios/fixtures.py`, `report.py` |
| Grounded recommendations | `report.py::validate_grounding` enforces every citation was retrieved |
| Diagnosis latency measurement | `benchmark/benchmark.py` (measures the seconds; documents the baseline honestly) |

## Quickstart (mock mode, no cluster required)

```bash
pip install -e ".[dev]"
cp .env.example .env && edit .env      # set ANTHROPIC_API_KEY
make index                             # build the ChromaDB runbook index (network once)

# diagnose one fixture scenario
SCENARIO=oom_killed python -m incident_agent

# run all six and print the latency/correctness table
python benchmark/benchmark.py
```

Mock mode serves deterministic fixture data (`scenarios/fixtures.py`) so the
agent runs with no infrastructure. The only external call is to the Claude API.

> The offline unit tests (`pytest -q`) run with **no** API key and **no**
> third-party services. They cover the scenarios, chunking, RAG retrieval,
> report grounding, and MCP schema conversion.

## Live mode (against a real cluster)

```bash
make cluster        # kind + kube-prometheus-stack
make deploy         # namespace, RBAC, chromadb, agent
make chaos          # induce OOM / crashloop / imagepull failures in `default`

MOCK_MODE=false PROMETHEUS_URL=http://localhost:9090 \
  python -m incident_agent "KubePodCrashLooping on crashloop-demo"
```

## Event-driven mode (Alertmanager to Slack)

The agent also runs as a service, not just a CLI. `python -m incident_agent.webhook`
starts a FastAPI server that turns a firing alert into a delivered diagnosis:

```
 Prometheus ─fires─► Alertmanager ─webhook─► /webhook ─► diagnose() ─► Slack
                                              (agent)                  report
```

```bash
pip install -e ".[dev,serve]"
export SLACK_WEBHOOK_URL=https://hooks.slack.com/services/...   # optional; unset = run but don't post
make serve                       # starts the server on :8080

# in another shell, replay a sample Alertmanager payload
make webhook-test
```

Alertmanager routing lives in `alertmanager/alertmanager-config.yaml`; wire it up
in-cluster and firing alerts are diagnosed automatically and posted to Slack as a
Block Kit message with the root cause, recommendations, latency, and cost. The
server bounds concurrency (`MAX_CONCURRENT_DIAGNOSES`) so an alert storm can't
fork-bomb the process or run up an unbounded Claude bill.

## Self-observability

The same process exposes its own Prometheus metrics on `/metrics`, so the agent
is observable by the very Prometheus it queries for evidence:

| Metric | What it tells you |
|---|---|
| `incident_diagnosis_duration_seconds` | diagnosis latency, tracked live as a histogram |
| `incident_diagnoses_total{scenario,grounded}` | throughput and how often output was grounded |
| `incident_grounding_failures_total` | hallucinated-citation rate |
| `incident_diagnosis_tokens_total` / `incident_diagnosis_cost_usd_total` | token and estimated dollar cost per incident |
| `incident_tool_calls_total{tool}` | which MCP tools get exercised |

`deploy/agent-service.yaml` includes a `ServiceMonitor` so kube-prometheus-stack
scrapes it, and `grafana/incident-agent-dashboard.json` is an importable
dashboard for latency, cost, throughput, and grounding health.

## Failure scenarios

| Scenario | Symptom | Root cause the agent should reach |
|---|---|---|
| `oom_killed` | pods restarting, exit 137 | unbounded cache exceeds memory limit → OOMKilled |
| `crashloop_config` | CrashLoopBackOff after deploy | missing required Secret key → exit 1 on boot |
| `cpu_throttling` | p99 latency up, no errors | CPU throttled ~96% against a 500m limit |
| `image_pull` | pods Pending, no logs | image tag doesn't exist → ImagePullBackOff |
| `high_error_rate` | 5xx spike | downstream dependency down (`up=0`), not the service |
| `disk_pressure` | writes failing | PVC ~99% full, node DiskPressure |

Each scenario ships with fixture metrics, logs, events, and a matching runbook,
and hidden `expected_*` fields the benchmark scores against.

## Safety

The agent's Kubernetes access is **read-only** and **namespace-scoped** (see
`deploy/rbac.yaml`): `get/list/watch` on `pods`, `pods/log`, and `events` only.
There are no write, exec, or delete verbs, so a misbehaving or prompt-injected
agent cannot mutate the cluster.

## Project layout

```
src/incident_agent/
  agent.py            # MCP client + Claude tool-use loop  ← the core
  mcp_server.py       # FastMCP server exposing 5 tools
  prometheus_client.py / k8s_client.py   # live + mock data sources
  rag/                # chunking, ChromaDB indexer, retriever (+ keyword fallback)
  scenarios/          # 6 reproducible failure fixtures
  report.py           # report schema + grounding validation
  webhook.py          # Alertmanager webhook receiver (FastAPI)  ← event-driven front door
  notify.py           # Slack Block Kit delivery
  metrics.py          # Prometheus self-metrics
runbooks/             # the RAG corpus (6 markdown runbooks)
benchmark/            # latency + correctness harness
deploy/               # k8s manifests, RBAC, Service + ServiceMonitor, chaos workloads
alertmanager/         # example Alertmanager route + sample webhook payload
grafana/              # importable self-metrics dashboard
tests/                # offline unit tests
```

## A note on the "minutes to seconds" metric

The "seconds" half is real and measured: `benchmark/benchmark.py` times the agent
end to end, from alert to a parsed, grounded report, and it lands in single-digit
to low-double-digit seconds per scenario. The "minutes" half is a documented
estimate of the manual triage path (open Prometheus, run several PromQL queries,
`kubectl logs` across pods, grep, find the right runbook, correlate) — not a
controlled human study. The estimate and its steps are written into the benchmark
output so the comparison stays transparent: measured agent time against an
explicitly-labeled manual estimate.
