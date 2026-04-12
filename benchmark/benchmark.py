"""Benchmark the agent across all scenarios.

What this measures HONESTLY:
  - `agent_seconds`: real wall-clock time for the agent to go from alert to a
    parsed, grounded root-cause report (mock data path, so it is deterministic
    and infra-free). This is a genuinely measured number.
  - `root_cause_hit`: whether the expected runbook was cited and the expected
    signals appear in the report. A coarse correctness proxy, not a benchmark
    of model quality.
  - `grounded`: whether every recommendation cited a runbook that was retrieved.

What this does NOT measure:
  - A human SRE's real triage time. The "minutes" baseline below is a documented
    ESTIMATE of the manual steps, not a controlled study.

Usage:
    python benchmark/benchmark.py            # runs all scenarios (needs API key)
    python benchmark/benchmark.py --json     # machine-readable output
"""
from __future__ import annotations

import argparse
import asyncio
import dataclasses
import json
import sys

from incident_agent.agent import diagnose
from incident_agent.config import load_settings
from incident_agent.scenarios import SCENARIOS

# Documented ESTIMATE of manual triage steps for a mid-level SRE, per scenario.
# These are transparent lower/upper bounds for the tasks a human performs by
# hand; they are NOT measured against real operators. Keep them defensible.
MANUAL_BASELINE_STEPS = [
    "open Prometheus/Grafana and run 3-5 PromQL queries",
    "kubectl get pods + describe across the namespace",
    "kubectl logs on 1-3 suspect pods and grep",
    "locate the right runbook in the wiki and read it",
    "correlate metrics + logs + events into a root cause",
]
MANUAL_BASELINE_MIN_MINUTES = 3
MANUAL_BASELINE_MAX_MINUTES = 10


def _score(report, scenario) -> tuple[bool, list[str]]:
    """Coarse correctness check against the scenario's hidden expectations."""
    notes: list[str] = []
    if report is None:
        return False, ["no report produced"]

    blob = " ".join(
        [report.root_cause, report.incident_summary]
        + [e.finding for e in report.evidence]
    ).lower()

    matched_signals = [s for s in scenario.expected_signals if any(
        tok in blob for tok in s.lower().replace("/", " ").split() if len(tok) > 3
    )]
    signal_ok = len(matched_signals) >= max(1, len(scenario.expected_signals) // 2)

    cited = {c.split(" > ")[0] for c in report.runbook_sources}
    runbook_ok = scenario.expected_runbook in cited
    if not runbook_ok:
        notes.append(f"expected runbook {scenario.expected_runbook} not cited (cited: {sorted(cited)})")
    if not signal_ok:
        notes.append(f"only matched signals: {matched_signals}")

    return (signal_ok and runbook_ok), notes


async def run() -> list[dict]:
    settings = load_settings()
    rows: list[dict] = []
    for name, scenario in SCENARIOS.items():
        run_settings = dataclasses.replace(settings, mock_mode=True, scenario=name)
        result = await diagnose(scenario.alert, run_settings)
        hit, notes = _score(result.report, scenario)
        rows.append(
            {
                "scenario": name,
                "agent_seconds": result.elapsed_seconds,
                "turns": result.turns,
                "tool_calls": len(result.tool_calls),
                "root_cause_hit": hit,
                "grounded": not result.grounding_problems,
                "error": result.error,
                "notes": notes,
            }
        )
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    rows = asyncio.run(run())

    if args.json:
        print(json.dumps(rows, indent=2))
        return 0

    print(f"{'scenario':<18}{'sec':>7}{'turns':>7}{'tools':>7}{'correct':>9}{'grounded':>10}")
    print("-" * 58)
    for r in rows:
        print(
            f"{r['scenario']:<18}{r['agent_seconds']:>7}{r['turns']:>7}"
            f"{r['tool_calls']:>7}{str(r['root_cause_hit']):>9}{str(r['grounded']):>10}"
        )
    solved = [r for r in rows if r["root_cause_hit"]]
    if solved:
        avg = sum(r["agent_seconds"] for r in solved) / len(solved)
        print("-" * 58)
        print(f"correctly diagnosed: {len(solved)}/{len(rows)}   avg agent time: {avg:.1f}s")

    print("\nManual-triage baseline (ESTIMATE, not measured against humans):")
    print(f"  steps: {'; '.join(MANUAL_BASELINE_STEPS)}")
    print(f"  estimated {MANUAL_BASELINE_MIN_MINUTES}-{MANUAL_BASELINE_MAX_MINUTES} minutes for a mid-level SRE")

    for r in rows:
        if r["error"]:
            print(f"  ! {r['scenario']}: {r['error']}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
