"""Section-aware markdown chunking.

Runbooks are short and highly structured (## headings), so chunking by heading
keeps each chunk semantically coherent and lets us attribute a retrieval hit to
a specific section (e.g. "oom-killed.md > Remediation"). That section path is
what shows up as the citation in the final report.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Chunk:
    doc_id: str      # e.g. "oom-killed.md > Remediation"
    source: str      # filename, e.g. "oom-killed.md"
    section: str     # heading text, e.g. "Remediation"
    text: str


_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")


def chunk_markdown(source: str, content: str) -> list[Chunk]:
    """Split a markdown doc into one chunk per (sub)section heading."""
    chunks: list[Chunk] = []
    current_section = "Overview"
    buffer: list[str] = []

    def flush() -> None:
        text = "\n".join(buffer).strip()
        if text:
            chunks.append(
                Chunk(
                    doc_id=f"{source} > {current_section}",
                    source=source,
                    section=current_section,
                    text=text,
                )
            )

    for line in content.splitlines():
        m = _HEADING.match(line)
        if m:
            flush()
            buffer = []
            current_section = m.group(2).strip()
        else:
            buffer.append(line)
    flush()
    return chunks
