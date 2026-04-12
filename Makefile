.PHONY: install index test demo benchmark serve webhook-test cluster deploy chaos clean

install:
	pip install -e ".[dev,serve]"

# Build the ChromaDB runbook index (needs network once for the embedding model).
index:
	python -m incident_agent.rag.indexer

test:
	pytest -q

# Run one scenario end-to-end in mock mode (needs ANTHROPIC_API_KEY).
demo:
	SCENARIO?=oom_killed
	MOCK_MODE=true SCENARIO=$(SCENARIO) python -m incident_agent

# Run all scenarios and print the latency/correctness table.
benchmark:
	python benchmark/benchmark.py

# Run the event-driven webhook server (Alertmanager -> diagnose -> Slack) with
# self-metrics on /metrics. Set SLACK_WEBHOOK_URL to actually post.
serve:
	python -m incident_agent.webhook

# Fire a sample Alertmanager payload at a locally running server (see serve).
webhook-test:
	curl -sS -X POST localhost:8080/webhook \
		-H 'Content-Type: application/json' \
		-d @alertmanager/sample-webhook.json | python -m json.tool

# Spin up a local cluster + Prometheus for the live demo.
cluster:
	kind create cluster --name incident-demo
	helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
	helm repo update
	helm install prometheus prometheus-community/kube-prometheus-stack -n monitoring --create-namespace

deploy:
	kubectl apply -f deploy/namespace.yaml
	kubectl apply -f deploy/rbac.yaml
	kubectl apply -f deploy/chromadb.yaml
	kubectl apply -f deploy/agent-deployment.yaml

# Induce the failure modes on the live cluster.
chaos:
	kubectl apply -f deploy/chaos/workloads.yaml

clean:
	kind delete cluster --name incident-demo || true
	rm -rf .chroma
