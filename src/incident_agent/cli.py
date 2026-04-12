"""Command-line entrypoint.

Examples:
    # Mock mode against a fixture scenario (no cluster, no API key needed only if
    # you also stub the model; by default this still calls Claude):
    SCENARIO=oom_killed python -m incident_agent "KubePodCrashLooping on checkout-api"

    # Live mode against a real cluster:
    MOCK_MODE=false PROMETHEUS_URL=http://localhost:9090 \
        python -m incident_agent "HighErrorRate on orders-api"
"""
from __future__ import annotations

import argparse
import asyncio
import sys

from incident_agent.agent import diagnose
from incident_agent.config import load_settings
from incident_agent.scenarios import get_scenario


def main(argv: list[str] | None = None) -> int:
    settings = load_settings()
    parser = argparse.ArgumentParser(description="AI Kubernetes incident diagnosis agent")
    parser.add_argument(
        "alert",
        nargs="?",
        default=None,
        help="the alert/symptom to diagnose. In mock mode, defaults to the scenario's alert.",
    )
    args = parser.parse_args(argv)

    alert = args.alert
    if alert is None:
        if settings.mock_mode:
            alert = get_scenario(settings.scenario).alert
        else:
            parser.error("an alert string is required in live mode")

    mode = f"MOCK({settings.scenario})" if settings.mock_mode else "LIVE"
    print(f"[mode={mode}] [model={settings.model}] diagnosing: {alert}\n", file=sys.stderr)

    result = asyncio.run(diagnose(alert, settings))

    if result.error and result.report is None:
        print(f"ERROR: {result.error}", file=sys.stderr)
        return 1

    if result.report is not None:
        print(result.report.to_markdown())
    else:
        print(result.raw_final)

    print(
        f"\n---\nturns={result.turns} tool_calls={result.tool_calls} "
        f"elapsed={result.elapsed_seconds}s",
        file=sys.stderr,
    )
    if result.grounding_problems:
        print("GROUNDING WARNINGS:", file=sys.stderr)
        for p in result.grounding_problems:
            print(f"  - {p}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
