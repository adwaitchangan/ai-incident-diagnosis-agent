"""Slack delivery for finished diagnoses.

`build_slack_message` is a pure function (dict in, dict out) so it can be unit
tested without a network or the `requests` dependency. `post_to_slack` does the
actual HTTP POST to an incoming-webhook URL and is only called by the server.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from incident_agent.agent import DiagnosisResult

_CONF_EMOJI = {"high": ":large_green_circle:", "medium": ":large_yellow_circle:", "low": ":red_circle:"}


def _truncate(text: str, limit: int = 2900) -> str:
    # Slack section text tops out around 3000 chars; keep a margin.
    return text if len(text) <= limit else text[: limit - 1] + "\u2026"


def build_slack_message(alert: str, result: "DiagnosisResult") -> dict[str, Any]:
    """Turn a DiagnosisResult into a Slack Block Kit payload."""
    if result.report is None:
        return {
            "text": f"Incident agent could not diagnose: {alert}",
            "blocks": [
                {
                    "type": "header",
                    "text": {"type": "plain_text", "text": ":warning: Diagnosis failed"},
                },
                {
                    "type": "section",
                    "text": {
                        "type": "mrkdwn",
                        "text": f"*Alert:* {alert}\n*Error:* {result.error or 'no report produced'}",
                    },
                },
            ],
        }

    report = result.report
    conf = _CONF_EMOJI.get(report.confidence.lower(), ":white_circle:")
    grounding = ":white_check_mark: grounded" if result.grounded else ":warning: grounding warnings"

    rec_lines = []
    for i, rec in enumerate(report.recommendations, 1):
        rec_lines.append(f"{i}. {rec.action}\n     _source: {rec.runbook_citation}_")
    recs = "\n".join(rec_lines) or "_none_"

    header = f"Incident diagnosed in {result.elapsed_seconds:.1f}s"
    context = (
        f"{conf} confidence: *{report.confidence}*  |  {grounding}  |  "
        f"turns: {result.turns}  |  ~${result.cost_usd:.4f}"
    )

    return {
        # Fallback text for notifications that can't render blocks.
        "text": f"[{report.confidence}] {report.root_cause}",
        "blocks": [
            {"type": "header", "text": {"type": "plain_text", "text": header}},
            {"type": "context", "elements": [{"type": "mrkdwn", "text": context}]},
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": _truncate(f"*Alert:* {alert}\n*Root cause:* {report.root_cause}")},
            },
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": _truncate(f"*Summary:* {report.incident_summary}")},
            },
            {"type": "section", "text": {"type": "mrkdwn", "text": _truncate(f"*Recommendations:*\n{recs}")}},
            {
                "type": "context",
                "elements": [
                    {"type": "mrkdwn", "text": f"runbooks: {', '.join(report.runbook_sources) or 'none'}"}
                ],
            },
        ],
    }


def post_to_slack(webhook_url: str, message: dict[str, Any], timeout: float = 10.0) -> bool:
    """POST a Block Kit message to a Slack incoming webhook. Returns success."""
    if not webhook_url:
        return False
    import requests

    resp = requests.post(webhook_url, json=message, timeout=timeout)
    resp.raise_for_status()
    return True
