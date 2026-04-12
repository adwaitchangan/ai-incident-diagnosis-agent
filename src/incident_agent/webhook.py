"""Event-driven front door: an Alertmanager webhook receiver.

This is what turns the project from a CLI you invoke by hand into a service. A
Prometheus Alertmanager route POSTs firing alerts here; for each one the agent
runs a diagnosis and pushes the report to Slack. The same process exposes its
own /metrics for Prometheus to scrape (see metrics.py).

The Alertmanager payload parsing is a pure function so it can be unit tested
without a web framework. FastAPI/uvicorn/prometheus_client are only imported
when you actually run the server, and live in the optional `serve` extra.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from incident_agent.config import Settings, load_settings


@dataclass
class AlertInfo:
    """The fields we care about, lifted out of an Alertmanager alert."""
    alertname: str
    severity: str
    namespace: str
    pod: str
    summary: str
    status: str

    def to_alert_string(self) -> str:
        """Render a concise alert string to hand to the agent."""
        parts = [self.alertname or "Alert"]
        target = self.pod or self.namespace
        if target:
            parts.append(f"on {target}")
        detail = self.summary or self.severity
        if detail:
            parts.append(f"({detail})")
        return " ".join(parts)


def parse_alertmanager_payload(payload: dict[str, Any]) -> list[AlertInfo]:
    """Extract the firing alerts from an Alertmanager webhook payload.

    Resolved alerts are skipped: there is nothing to diagnose once an alert has
    cleared. Pure function, no side effects, safe to unit test offline.
    """
    out: list[AlertInfo] = []
    for alert in payload.get("alerts", []):
        status = alert.get("status", "firing")
        if status != "firing":
            continue
        labels = alert.get("labels", {}) or {}
        annotations = alert.get("annotations", {}) or {}
        out.append(
            AlertInfo(
                alertname=labels.get("alertname", ""),
                severity=labels.get("severity", ""),
                namespace=labels.get("namespace", ""),
                pod=labels.get("pod", labels.get("pod_name", "")),
                summary=annotations.get("summary", annotations.get("description", "")),
                status=status,
            )
        )
    return out


def create_app(
    settings: Settings | None = None,
    diagnose_fn: Callable[..., Awaitable[Any]] | None = None,
):
    """Build the FastAPI app. `diagnose_fn` is injectable for testing."""
    from fastapi import FastAPI, Request

    from incident_agent import metrics
    from incident_agent.agent import diagnose as real_diagnose
    from incident_agent.notify import build_slack_message, post_to_slack

    settings = settings or load_settings()
    diagnose_fn = diagnose_fn or real_diagnose
    sem = asyncio.Semaphore(settings.max_concurrent_diagnoses)
    _tasks: set[asyncio.Task] = set()

    app = FastAPI(title="AI Incident Diagnosis Agent", version="0.1.0")
    app.mount("/metrics", metrics.metrics_asgi_app())

    async def _handle_alert(alert_str: str) -> None:
        # Bound concurrency so an alert storm can't fork-bomb the process or run
        # up an unbounded Claude bill.
        async with sem:
            with metrics.track_in_flight():
                result = await diagnose_fn(alert_str, settings)
                metrics.record_diagnosis(result)
                if settings.slack_webhook_url:
                    message = build_slack_message(alert_str, result)
                    try:
                        await asyncio.to_thread(
                            post_to_slack, settings.slack_webhook_url, message
                        )
                    except Exception as exc:  # noqa: BLE001 - don't crash the worker
                        print(f"[slack] delivery failed: {exc}")

    def _spawn(coro: Awaitable[None]) -> None:
        task = asyncio.ensure_future(coro)
        _tasks.add(task)
        task.add_done_callback(_tasks.discard)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/webhook")
    async def webhook(request: Request) -> dict[str, Any]:
        payload = await request.json()
        alerts = parse_alertmanager_payload(payload)
        # Return 200 fast so Alertmanager doesn't retry; diagnosis runs in the
        # background. Each firing alert becomes one diagnosis.
        for info in alerts:
            _spawn(_handle_alert(info.to_alert_string()))
        return {"accepted": len(alerts)}

    return app


def main() -> int:
    """`python -m incident_agent.webhook` starts the server."""
    import uvicorn

    settings = load_settings()
    if not settings.slack_webhook_url:
        print("[warn] SLACK_WEBHOOK_URL is unset; diagnoses will run but not be posted.")
    uvicorn.run(create_app(settings), host=settings.serve_host, port=settings.serve_port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
