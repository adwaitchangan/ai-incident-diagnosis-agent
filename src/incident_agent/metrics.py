"""Self-observability: the agent exports its own Prometheus metrics.

An observability tool that can't be observed is a smell. This module gives the
agent a /metrics endpoint so the same Prometheus that feeds it evidence can also
track how it is behaving: how long diagnoses take, how many tokens and dollars
they cost, which tools get called, and how often grounding fails.

`prometheus_client` is only needed when you run the serving layer, so it lives
in the optional `serve` extra. The rest of the package does not import this
module, keeping core unit tests dependency-light.
"""
from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING

from prometheus_client import Counter, Gauge, Histogram, make_asgi_app

if TYPE_CHECKING:
    from incident_agent.agent import DiagnosisResult

# Latency is the headline metric: it is the measured half of the "minutes to
# seconds" story, now tracked continuously in production rather than only in the
# offline benchmark. Buckets are chosen around the seconds-scale we expect.
DIAGNOSIS_DURATION = Histogram(
    "incident_diagnosis_duration_seconds",
    "Wall-clock time for one end-to-end diagnosis.",
    labelnames=("scenario",),
    buckets=(1, 2, 3, 5, 8, 13, 21, 34, 60),
)
DIAGNOSES_TOTAL = Counter(
    "incident_diagnoses_total",
    "Diagnoses completed, labelled by scenario and whether they were grounded.",
    labelnames=("scenario", "grounded"),
)
GROUNDING_FAILURES = Counter(
    "incident_grounding_failures_total",
    "Diagnoses whose recommendations cited a runbook that was never retrieved.",
)
TOKENS_TOTAL = Counter(
    "incident_diagnosis_tokens_total",
    "Claude tokens consumed, by direction.",
    labelnames=("direction",),
)
COST_USD_TOTAL = Counter(
    "incident_diagnosis_cost_usd_total",
    "Estimated Claude spend in USD (from configured per-token prices).",
)
TOOL_CALLS_TOTAL = Counter(
    "incident_tool_calls_total",
    "MCP tool calls the agent made, by tool name.",
    labelnames=("tool",),
)
IN_FLIGHT = Gauge(
    "incident_diagnoses_in_flight",
    "Diagnoses currently being processed.",
)
ERRORS_TOTAL = Counter(
    "incident_diagnosis_errors_total",
    "Diagnoses that ended in an error instead of a report.",
)


def record_diagnosis(result: "DiagnosisResult") -> None:
    """Fold one finished DiagnosisResult into the metrics."""
    scenario = result.scenario or "unknown"
    DIAGNOSIS_DURATION.labels(scenario=scenario).observe(result.elapsed_seconds)
    DIAGNOSES_TOTAL.labels(
        scenario=scenario, grounded=str(result.grounded).lower()
    ).inc()
    if result.grounding_problems:
        GROUNDING_FAILURES.inc()
    if result.error:
        ERRORS_TOTAL.inc()
    TOKENS_TOTAL.labels(direction="input").inc(result.input_tokens)
    TOKENS_TOTAL.labels(direction="output").inc(result.output_tokens)
    COST_USD_TOTAL.inc(result.cost_usd)
    for tool in result.tool_calls:
        TOOL_CALLS_TOTAL.labels(tool=tool).inc()


@contextlib.contextmanager
def track_in_flight():
    """Increment the in-flight gauge for the duration of a diagnosis."""
    IN_FLIGHT.inc()
    try:
        yield
    finally:
        IN_FLIGHT.dec()


def metrics_asgi_app():
    """ASGI app exposing the Prometheus text format; mount at /metrics."""
    return make_asgi_app()
