import json

from incident_agent.agent import _extract_sources, _mcp_tools_to_anthropic
from incident_agent.report import DiagnosisReport


def _report_payload(citation):
    return {
        "incident_summary": "checkout-api OOMKilled",
        "root_cause": "unbounded cache exceeds 1Gi limit, OOMKilled",
        "confidence": "high",
        "evidence": [{"source_tool": "query_prometheus", "finding": "working set at limit"}],
        "recommendations": [{"action": "enable cache eviction", "runbook_citation": citation}],
        "runbook_sources": ["oom-killed.md > Remediation"],
    }


def test_report_parses_and_renders():
    rep = DiagnosisReport.from_json(json.dumps(_report_payload("oom-killed.md > Remediation")))
    assert rep.confidence == "high"
    assert "Root Cause" in rep.to_markdown()
    assert rep.recommendations[0].runbook_citation.startswith("oom-killed.md")


def test_grounding_passes_when_source_retrieved():
    rep = DiagnosisReport.from_json(_report_payload("oom-killed.md > Remediation"))
    problems = rep.validate_grounding(retrieved_sources={"oom-killed.md"})
    assert problems == []


def test_grounding_flags_hallucinated_citation():
    rep = DiagnosisReport.from_json(_report_payload("totally-made-up.md > Fix"))
    problems = rep.validate_grounding(retrieved_sources={"oom-killed.md"})
    assert problems and "never retrieved" in problems[0]


def test_extract_sources_from_tool_text():
    text = "[source: oom-killed.md > Symptoms] (score=0.8)\nfoo\n\n[source: oom-killed.md > Remediation] (score=0.7)\nbar"
    assert _extract_sources(text) == {"oom-killed.md > Symptoms", "oom-killed.md > Remediation"}


def test_mcp_tool_schema_conversion():
    class T:
        name = "query_prometheus"
        description = "run promql"
        inputSchema = {"type": "object", "properties": {"promql": {"type": "string"}}}

    tools = _mcp_tools_to_anthropic([T()])
    assert tools[0]["name"] == "query_prometheus"
    assert tools[0]["input_schema"]["properties"]["promql"]["type"] == "string"
