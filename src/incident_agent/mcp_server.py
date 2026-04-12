"""MCP server: the single protocol boundary between Claude and the cluster.

The agent never imports the Prometheus/K8s/RAG clients directly. It connects to
this server as an MCP client, discovers these tools over the protocol, and
Claude calls them by name. That is what "powered by Claude through MCP" means
here: MCP is the real, load-bearing interface, not a label.

Run standalone (stdio transport):

    python -m incident_agent.mcp_server

The agent (agent.py) launches exactly this command as a subprocess.
"""
from __future__ import annotations

import json

from mcp.server.fastmcp import FastMCP

from incident_agent.config import load_settings
from incident_agent.k8s_client import K8sClient
from incident_agent.prometheus_client import PrometheusClient
from incident_agent.rag import RunbookRetriever

settings = load_settings()
prom = PrometheusClient(settings)
k8s = K8sClient(settings)
retriever = RunbookRetriever(settings)

mcp = FastMCP("incident-diagnosis")


@mcp.tool()
def query_prometheus(promql: str) -> str:
    """Run an instant PromQL query against Prometheus and return matching series.

    Use this to inspect resource usage, restart counts, request rates, latency
    quantiles, and target health. Example queries:
      - container_memory_working_set_bytes{pod=~"checkout-api.*"}
      - rate(http_requests_total{status="500"}[5m])
      - up{job="inventory-db"}
    """
    result = prom.query(promql)
    return json.dumps(result, indent=2) if result else "(no series matched this query)"


@mcp.tool()
def list_pods(namespace: str = "") -> str:
    """List pods in the namespace with phase, readiness, restart count, and the
    waiting/terminated reason (e.g. CrashLoopBackOff, OOMKilled, ImagePullBackOff).
    Start here to see which workloads are unhealthy."""
    ns = namespace or settings.target_namespace
    return json.dumps(k8s.list_pods(ns), indent=2)


@mcp.tool()
def get_pod_logs(pod: str, namespace: str = "", tail: int = 50) -> str:
    """Fetch the last `tail` log lines for a pod. An empty result usually means
    the container never started (e.g. an image pull failure)."""
    ns = namespace or settings.target_namespace
    logs = k8s.get_pod_logs(ns, pod, tail)
    return logs or "(no logs; container may not have started)"


@mcp.tool()
def get_events(namespace: str = "") -> str:
    """Return recent Kubernetes events for the namespace (scheduling failures,
    image pull errors, OOM kills, backoffs, evictions)."""
    ns = namespace or settings.target_namespace
    events = k8s.get_events(ns)
    return "\n".join(events) if events else "(no recent events)"


@mcp.tool()
def search_runbooks(query: str, k: int = 4) -> str:
    """Semantic search over the runbook knowledge base (ChromaDB RAG). Returns
    the most relevant runbook sections WITH their source ids. Cite these source
    ids in your recommendations so they are grounded, not invented."""
    hits = retriever.search(query, k)
    if not hits:
        return "(no runbook sections matched)"
    blocks = [
        f"[source: {h.doc_id}] (score={h.score})\n{h.text}"
        for h in hits
    ]
    return "\n\n---\n\n".join(blocks)


if __name__ == "__main__":
    # Default transport is stdio, which is what the agent's MCP client expects.
    mcp.run()
