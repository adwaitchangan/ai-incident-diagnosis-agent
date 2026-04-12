"""AI Incident Diagnosis Agent.

An agent that diagnoses Kubernetes incidents by pulling Prometheus metrics,
pod logs, and cluster events, grounding its reasoning in a RAG corpus of
runbooks, and producing a cited root-cause report. Claude drives the
investigation; all cluster/RAG access is exposed through an MCP server.
"""

__version__ = "0.1.0"
