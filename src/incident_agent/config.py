"""Central configuration.

Everything is driven by environment variables so the same code runs against a
local `kind` cluster, a real cluster, or in deterministic mock mode. Nothing
here is secret; the only secret (ANTHROPIC_API_KEY) is read by the SDK itself.
"""
from __future__ import annotations

import os
from dataclasses import dataclass


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    # --- Data source mode ---------------------------------------------------
    # When MOCK_MODE is on, the Prometheus/K8s clients serve fixture data for a
    # selected scenario instead of hitting a live cluster. This is what makes
    # the demo and the benchmark reproducible without infrastructure.
    mock_mode: bool = _env_bool("MOCK_MODE", True)
    scenario: str = os.getenv("SCENARIO", "oom_killed")

    # --- Live cluster endpoints (used when MOCK_MODE is off) ----------------
    prometheus_url: str = os.getenv("PROMETHEUS_URL", "http://prometheus-server.monitoring.svc:80")
    # Namespace the agent is allowed to investigate. RBAC (deploy/rbac.yaml)
    # scopes the ServiceAccount to exactly this namespace.
    target_namespace: str = os.getenv("TARGET_NAMESPACE", "default")
    # If running inside the cluster we use the in-cluster service account.
    # If running from a laptop we fall back to the local kubeconfig.
    in_cluster: bool = _env_bool("IN_CLUSTER", False)

    # --- Model --------------------------------------------------------------
    # Swap freely; Sonnet is the sensible default for a tool-use loop, Opus if
    # you want deeper reasoning at higher cost.
    model: str = os.getenv("MODEL", "claude-sonnet-5")
    max_tokens: int = int(os.getenv("MAX_TOKENS", "4096"))
    # Hard cap on tool-use turns so a misbehaving loop can't run forever.
    max_agent_turns: int = int(os.getenv("MAX_AGENT_TURNS", "12"))

    # --- RAG ----------------------------------------------------------------
    runbooks_dir: str = os.getenv("RUNBOOKS_DIR", "runbooks")
    chroma_path: str = os.getenv("CHROMA_PATH", ".chroma")
    chroma_collection: str = os.getenv("CHROMA_COLLECTION", "runbooks")
    rag_top_k: int = int(os.getenv("RAG_TOP_K", "4"))

    # --- MCP ----------------------------------------------------------------
    # The agent launches the MCP server as a subprocess over stdio by default.
    mcp_server_cmd: str = os.getenv("MCP_SERVER_CMD", "python -m incident_agent.mcp_server")

    # --- Serving layer (webhook receiver + self-metrics) --------------------
    # The webhook server turns the agent from a manual CLI into an event-driven
    # service: Alertmanager POSTs a firing alert, the agent diagnoses it, and the
    # report is pushed to Slack. All optional; unset SLACK_WEBHOOK_URL to no-op.
    serve_host: str = os.getenv("SERVE_HOST", "0.0.0.0")
    serve_port: int = int(os.getenv("SERVE_PORT", "8080"))
    slack_webhook_url: str = os.getenv("SLACK_WEBHOOK_URL", "")
    # Cap concurrent in-flight diagnoses so an alert storm can't fork-bomb the
    # process (and can't run up an unbounded Claude bill).
    max_concurrent_diagnoses: int = int(os.getenv("MAX_CONCURRENT_DIAGNOSES", "3"))

    # --- Cost accounting ----------------------------------------------------
    # Per-million-token prices (USD) used only to estimate cost per diagnosis for
    # the self-metrics. Defaults are ballpark Sonnet prices; override to match
    # whatever model you run. These are estimates for observability, not billing.
    price_per_mtok_input: float = float(os.getenv("PRICE_PER_MTOK_INPUT", "3.0"))
    price_per_mtok_output: float = float(os.getenv("PRICE_PER_MTOK_OUTPUT", "15.0"))


def load_settings() -> Settings:
    return Settings()
