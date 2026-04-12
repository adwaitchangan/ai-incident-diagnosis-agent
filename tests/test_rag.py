from incident_agent.config import Settings
from incident_agent.rag.chunking import chunk_markdown
from incident_agent.rag.retriever import RunbookRetriever


def test_chunk_splits_by_heading():
    md = "# Title\nintro\n\n## Symptoms\nrestarts\n\n## Remediation\nraise limit"
    chunks = chunk_markdown("x.md", md)
    sections = {c.section for c in chunks}
    assert {"Symptoms", "Remediation"} <= sections
    rem = next(c for c in chunks if c.section == "Remediation")
    assert rem.doc_id == "x.md > Remediation"
    assert rem.source == "x.md"


def test_keyword_retriever_finds_right_runbook(tmp_path):
    # Force the keyword fallback (no chroma path present) against the real corpus.
    import os
    settings = Settings(runbooks_dir=os.environ["RUNBOOKS_DIR"], chroma_path=str(tmp_path / "nope"))
    r = RunbookRetriever(settings)
    hits = r.search("pod OOMKilled memory working set exceeds limit exit 137", k=3)
    assert r.backend == "keyword"
    assert hits, "expected at least one hit"
    assert hits[0].source == "oom-killed.md"


def test_keyword_retriever_distinguishes_throttling():
    import os
    settings = Settings(runbooks_dir=os.environ["RUNBOOKS_DIR"], chroma_path="/tmp/definitely-not-here")
    r = RunbookRetriever(settings)
    hits = r.search("p99 latency high cpu cfs throttled periods 500m limit no errors", k=3)
    assert hits[0].source == "cpu-throttling.md"
