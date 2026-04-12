"""The incident diagnosis agent.

Flow:
  1. Launch the MCP server (mcp_server.py) as a subprocess over stdio.
  2. Discover its tools via the MCP protocol and translate them into Anthropic
     tool schemas (the schema conversion is where MCP and the Claude API meet).
  3. Run a Claude tool-use loop: Claude decides which tools to call, we route
     each call back through the MCP session, and feed results back.
  4. When Claude has enough evidence it returns a JSON DiagnosisReport, which we
     parse and check for grounding (every cited runbook must have been retrieved).

Everything after step 1 is standard, defensible plumbing: an MCP client on one
side, the Anthropic Messages API tool-use loop on the other.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import time
from dataclasses import dataclass, field
from typing import Any

from incident_agent.config import Settings, load_settings
from incident_agent.report import DiagnosisReport

SYSTEM_PROMPT = """You are an SRE incident diagnosis agent for a Kubernetes platform.

You are given an alert. Investigate it using ONLY the provided tools:
- list_pods / get_events give cluster state and reasons (CrashLoopBackOff, OOMKilled, ...)
- get_pod_logs gives application-level detail
- query_prometheus gives quantitative evidence (memory vs limits, CPU throttling, error rates, target health)
- search_runbooks retrieves remediation guidance from the runbook knowledge base

Method:
1. Triage with list_pods and get_events to find the unhealthy workload and its reason.
2. Confirm with logs and Prometheus metrics. Distinguish the workload being broken from a
   downstream dependency being broken. Quantify (e.g. "throttled 96% of periods", "5xx ratio 31%").
3. Call search_runbooks with the symptom to pull remediation guidance. You MUST base every
   recommendation on a retrieved runbook section and cite its source id.

When, and only when, you have enough evidence, STOP calling tools and reply with a SINGLE JSON
object and nothing else (no prose, no markdown fences), matching exactly:

{
  "incident_summary": "one or two sentences",
  "root_cause": "the specific root cause, distinguishing symptom from cause",
  "confidence": "low | medium | high",
  "evidence": [{"source_tool": "tool name", "finding": "what it showed"}],
  "recommendations": [{"action": "concrete step", "runbook_citation": "<source id from search_runbooks>"}],
  "runbook_sources": ["<source ids you relied on>"]
}

Do not invent runbook source ids. Only cite source ids that search_runbooks actually returned."""

_SOURCE_RE = re.compile(r"\[source:\s*(.+?)\s*\]")
_FENCE_RE = re.compile(r"^```(?:json)?|```$", re.MULTILINE)


@dataclass
class DiagnosisResult:
    report: DiagnosisReport | None
    raw_final: str
    turns: int
    tool_calls: list[str] = field(default_factory=list)
    retrieved_sources: set[str] = field(default_factory=set)
    grounding_problems: list[str] = field(default_factory=list)
    elapsed_seconds: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    scenario: str = ""
    error: str | None = None

    @property
    def grounded(self) -> bool:
        """True when a report was produced and every citation checks out."""
        return self.report is not None and not self.grounding_problems

    @property
    def root_cause(self) -> str:
        return self.report.root_cause if self.report else ""


def _mcp_tools_to_anthropic(mcp_tools: list[Any]) -> list[dict[str, Any]]:
    """Translate MCP tool definitions into Anthropic tool schemas."""
    out = []
    for t in mcp_tools:
        out.append(
            {
                "name": t.name,
                "description": t.description or "",
                "input_schema": t.inputSchema or {"type": "object", "properties": {}},
            }
        )
    return out


def _extract_sources(tool_result_text: str) -> set[str]:
    return {m.strip() for m in _SOURCE_RE.findall(tool_result_text)}


async def diagnose(alert: str, settings: Settings | None = None) -> DiagnosisResult:
    settings = settings or load_settings()

    # Imported here so importing this module for its dataclasses doesn't require
    # the SDKs to be installed (keeps unit tests dependency-light).
    from anthropic import AsyncAnthropic
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    cmd_parts = shlex.split(settings.mcp_server_cmd)
    # The stdio client does NOT inherit the full parent env by default, so pass
    # it through explicitly. We also project the `settings` we were handed onto
    # the subprocess env so the server's own load_settings() agrees with the
    # agent (the benchmark, for example, overrides scenario per run in code).
    server_env = dict(os.environ)
    server_env.update(
        {
            "MOCK_MODE": "true" if settings.mock_mode else "false",
            "SCENARIO": settings.scenario,
            "PROMETHEUS_URL": settings.prometheus_url,
            "TARGET_NAMESPACE": settings.target_namespace,
            "IN_CLUSTER": "true" if settings.in_cluster else "false",
            "RUNBOOKS_DIR": settings.runbooks_dir,
            "CHROMA_PATH": settings.chroma_path,
            "CHROMA_COLLECTION": settings.chroma_collection,
            "RAG_TOP_K": str(settings.rag_top_k),
        }
    )
    server_params = StdioServerParameters(
        command=cmd_parts[0], args=cmd_parts[1:], env=server_env
    )

    client = AsyncAnthropic()  # reads ANTHROPIC_API_KEY from env
    result = DiagnosisResult(report=None, raw_final="", turns=0)
    start = time.perf_counter()

    try:
        async with stdio_client(server_params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                mcp_tools = (await session.list_tools()).tools
                tools = _mcp_tools_to_anthropic(mcp_tools)

                messages: list[dict[str, Any]] = [
                    {"role": "user", "content": f"Alert: {alert}\n\nDiagnose the root cause."}
                ]

                for _turn in range(settings.max_agent_turns):
                    result.turns += 1
                    resp = await client.messages.create(
                        model=settings.model,
                        max_tokens=settings.max_tokens,
                        system=SYSTEM_PROMPT,
                        tools=tools,
                        messages=messages,
                    )
                    messages.append({"role": "assistant", "content": resp.content})

                    usage = getattr(resp, "usage", None)
                    if usage is not None:
                        result.input_tokens += getattr(usage, "input_tokens", 0) or 0
                        result.output_tokens += getattr(usage, "output_tokens", 0) or 0

                    if resp.stop_reason != "tool_use":
                        # Final answer: the model returned the JSON report.
                        result.raw_final = "".join(
                            b.text for b in resp.content if b.type == "text"
                        )
                        break

                    # Execute every requested tool call through the MCP session.
                    tool_results = []
                    for block in resp.content:
                        if block.type != "tool_use":
                            continue
                        result.tool_calls.append(block.name)
                        mcp_out = await session.call_tool(block.name, block.input or {})
                        text = "".join(
                            c.text for c in mcp_out.content if getattr(c, "type", "") == "text"
                        )
                        if block.name == "search_runbooks":
                            result.retrieved_sources |= _extract_sources(text)
                        tool_results.append(
                            {
                                "type": "tool_result",
                                "tool_use_id": block.id,
                                "content": text,
                            }
                        )
                    messages.append({"role": "user", "content": tool_results})

        # Parse and validate the final report.
        if result.raw_final:
            cleaned = _FENCE_RE.sub("", result.raw_final).strip()
            try:
                result.report = DiagnosisReport.from_json(cleaned)
                result.grounding_problems = result.report.validate_grounding(
                    result.retrieved_sources
                )
            except (json.JSONDecodeError, TypeError, KeyError) as exc:
                result.error = f"could not parse report JSON: {exc}"
    except Exception as exc:  # surface infra/API errors instead of crashing the CLI
        result.error = f"{type(exc).__name__}: {exc}"
    finally:
        result.elapsed_seconds = round(time.perf_counter() - start, 3)
        result.scenario = settings.scenario if settings.mock_mode else "live"
        result.cost_usd = round(
            result.input_tokens / 1_000_000 * settings.price_per_mtok_input
            + result.output_tokens / 1_000_000 * settings.price_per_mtok_output,
            6,
        )

    return result
