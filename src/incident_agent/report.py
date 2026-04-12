"""The diagnosis report the agent must produce.

The schema deliberately forces grounding: every recommendation carries a
`runbook_citation`, and the report lists the runbook sources it drew on. After
the agent returns JSON, `DiagnosisReport.validate_grounding` checks that the
cited sources were actually among the retrieved chunks, so "grounded
recommendations" is enforced structurally rather than taken on faith.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Evidence:
    source_tool: str   # which MCP tool produced this (query_prometheus, get_pod_logs, ...)
    finding: str       # what the agent concluded from it


@dataclass
class Recommendation:
    action: str
    runbook_citation: str   # e.g. "oom-killed.md > Remediation"


@dataclass
class DiagnosisReport:
    incident_summary: str
    root_cause: str
    confidence: str                       # low | medium | high
    evidence: list[Evidence] = field(default_factory=list)
    recommendations: list[Recommendation] = field(default_factory=list)
    runbook_sources: list[str] = field(default_factory=list)

    @classmethod
    def from_json(cls, raw: str | dict[str, Any]) -> "DiagnosisReport":
        data = json.loads(raw) if isinstance(raw, str) else raw
        return cls(
            incident_summary=data.get("incident_summary", ""),
            root_cause=data.get("root_cause", ""),
            confidence=data.get("confidence", "unknown"),
            evidence=[Evidence(**e) for e in data.get("evidence", [])],
            recommendations=[Recommendation(**r) for r in data.get("recommendations", [])],
            runbook_sources=data.get("runbook_sources", []),
        )

    def validate_grounding(self, retrieved_sources: set[str]) -> list[str]:
        """Return a list of grounding problems (empty == fully grounded)."""
        problems: list[str] = []
        for rec in self.recommendations:
            cited_file = rec.runbook_citation.split(" > ")[0].strip()
            if cited_file and cited_file not in retrieved_sources:
                problems.append(
                    f"recommendation cites '{rec.runbook_citation}' but "
                    f"'{cited_file}' was never retrieved from the runbook corpus"
                )
        return problems

    def to_markdown(self) -> str:
        lines = [
            "# Incident Diagnosis Report",
            "",
            f"**Confidence:** {self.confidence}",
            "",
            "## Summary",
            self.incident_summary,
            "",
            "## Root Cause",
            self.root_cause,
            "",
            "## Evidence",
        ]
        for e in self.evidence:
            lines.append(f"- **[{e.source_tool}]** {e.finding}")
        lines += ["", "## Recommendations"]
        for i, r in enumerate(self.recommendations, 1):
            lines.append(f"{i}. {r.action}  \n   _source: {r.runbook_citation}_")
        lines += ["", "## Runbook Sources", ", ".join(self.runbook_sources) or "(none)"]
        return "\n".join(lines)
