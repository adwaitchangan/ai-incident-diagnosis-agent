"""Offline tests for the serving layer's pure logic.

These deliberately avoid importing FastAPI / uvicorn / prometheus_client so they
run in the same dependency-light environment as the rest of the suite. Only the
pure functions (Alertmanager parsing, Slack message building, cost accounting)
are exercised here; the wired FastAPI app is validated by running it.
"""
from incident_agent.agent import DiagnosisResult
from incident_agent.notify import build_slack_message
from incident_agent.report import DiagnosisReport
from incident_agent.webhook import parse_alertmanager_payload

_SAMPLE = {
    "alerts": [
        {
            "status": "firing",
            "labels": {
                "alertname": "KubePodCrashLooping",
                "namespace": "default",
                "pod": "checkout-api-abc",
                "severity": "warning",
            },
            "annotations": {"summary": "Pod is restarting repeatedly"},
        },
        {
            "status": "resolved",
            "labels": {"alertname": "KubePodNotReady", "pod": "orders-api-xyz"},
            "annotations": {"summary": "already resolved"},
        },
    ]
}


def test_parse_skips_resolved_alerts():
    alerts = parse_alertmanager_payload(_SAMPLE)
    assert len(alerts) == 1
    assert alerts[0].alertname == "KubePodCrashLooping"
    assert alerts[0].pod == "checkout-api-abc"


def test_alert_string_is_readable():
    alert = parse_alertmanager_payload(_SAMPLE)[0]
    s = alert.to_alert_string()
    assert "KubePodCrashLooping" in s
    assert "checkout-api-abc" in s
    assert "restarting" in s


def test_parse_empty_payload():
    assert parse_alertmanager_payload({}) == []


def _result_with_report():
    report = DiagnosisReport.from_json(
        {
            "incident_summary": "checkout-api OOMKilled",
            "root_cause": "unbounded cache exceeds 1Gi limit",
            "confidence": "high",
            "evidence": [{"source_tool": "query_prometheus", "finding": "working set at limit"}],
            "recommendations": [
                {"action": "enable cache eviction", "runbook_citation": "oom-killed.md > Remediation"}
            ],
            "runbook_sources": ["oom-killed.md > Remediation"],
        }
    )
    return DiagnosisResult(
        report=report,
        raw_final="{}",
        turns=3,
        tool_calls=["list_pods", "search_runbooks"],
        retrieved_sources={"oom-killed.md"},
        grounding_problems=[],
        elapsed_seconds=2.4,
        input_tokens=1200,
        output_tokens=300,
        cost_usd=0.0081,
        scenario="oom_killed",
    )


def test_slack_message_includes_root_cause_and_is_grounded():
    result = _result_with_report()
    msg = build_slack_message("KubePodCrashLooping on checkout-api", result)
    blob = str(msg)
    assert "unbounded cache" in blob
    assert "grounded" in blob
    assert msg["blocks"][0]["type"] == "header"


def test_slack_message_handles_failure():
    failed = DiagnosisResult(report=None, raw_final="", turns=1, error="BadRequestError: nope")
    msg = build_slack_message("SomeAlert", failed)
    assert "failed" in str(msg).lower()
    assert "nope" in str(msg)


def test_grounded_property_reflects_problems():
    ok = _result_with_report()
    assert ok.grounded is True
    ok.grounding_problems = ["recommendation cites 'x.md' but 'x.md' was never retrieved"]
    assert ok.grounded is False
