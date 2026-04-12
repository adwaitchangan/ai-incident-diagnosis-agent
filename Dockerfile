FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY src/ ./src/
COPY runbooks/ ./runbooks/
RUN pip install --no-cache-dir -e .

# Build the runbook index at image-build time so the pod starts ready.
# (Downloads the embedding model during build.)
RUN python -m incident_agent.rag.indexer || echo "index step skipped (no network at build)"

ENV MOCK_MODE=false IN_CLUSTER=true
ENTRYPOINT ["python", "-m", "incident_agent"]
