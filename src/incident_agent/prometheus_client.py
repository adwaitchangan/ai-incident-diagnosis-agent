"""Prometheus access.

In live mode this hits the Prometheus HTTP API (`/api/v1/query`) with real
PromQL. In mock mode it serves the selected scenario's fixture series so the
demo and benchmark are deterministic and need no cluster.
"""
from __future__ import annotations

from typing import Any

from incident_agent.config import Settings
from incident_agent.scenarios import get_scenario


class PrometheusClient:
    def __init__(self, settings: Settings):
        self.settings = settings

    def query(self, promql: str) -> list[dict[str, Any]]:
        """Run an instant PromQL query, return a list of {metric, value}."""
        if self.settings.mock_mode:
            return get_scenario(self.settings.scenario).query_prometheus(promql)
        return self._query_live(promql)

    def _query_live(self, promql: str) -> list[dict[str, Any]]:
        # Imported lazily so mock mode has zero third-party dependencies.
        import requests  # type: ignore

        resp = requests.get(
            f"{self.settings.prometheus_url}/api/v1/query",
            params={"query": promql},
            timeout=10,
        )
        resp.raise_for_status()
        payload = resp.json()
        if payload.get("status") != "success":
            raise RuntimeError(f"prometheus query failed: {payload}")
        out: list[dict[str, Any]] = []
        for series in payload["data"]["result"]:
            metric = series.get("metric", {})
            # instant vector -> value is [timestamp, "stringified float"]
            value = float(series["value"][1]) if "value" in series else None
            out.append({"metric": metric, "value": value})
        return out
