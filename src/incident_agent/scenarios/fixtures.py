"""Reproducible failure scenarios.

Each scenario bundles the exact data the mock Prometheus and Kubernetes clients
will return: metric series, pod statuses, pod logs, and cluster events. These
are what make "5+ failure scenarios" concrete and repeatable, and what let the
benchmark measure diagnosis latency deterministically.

`expected_root_cause` and `expected_signals` are NOT shown to the agent. They
exist only so tests and the benchmark can score whether the agent reached the
right conclusion using the right evidence.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class MetricSeries:
    """A single Prometheus series: a metric name plus labels and a value."""
    metric: str
    labels: dict[str, str]
    value: float

    def matches(self, promql: str) -> bool:
        """Crude match: does the PromQL string reference this metric name?

        Good enough for the mock. The real PrometheusClient sends PromQL to the
        actual Prometheus HTTP API, which does proper query evaluation.
        """
        return self.metric in promql


@dataclass(frozen=True)
class PodStatus:
    name: str
    phase: str            # Pending | Running | Succeeded | Failed
    ready: bool
    restart_count: int
    reason: str = ""      # e.g. CrashLoopBackOff, OOMKilled, ImagePullBackOff
    last_exit_code: int | None = None


@dataclass(frozen=True)
class Scenario:
    name: str
    title: str
    alert: str                       # the alert/symptom that triggers the agent
    namespace: str
    metrics: list[MetricSeries]
    pods: list[PodStatus]
    logs: dict[str, str]             # pod name -> recent log tail
    events: list[str]
    expected_root_cause: str
    expected_signals: list[str] = field(default_factory=list)  # evidence the agent should surface
    expected_runbook: str = ""       # runbook filename that should be cited

    def query_prometheus(self, promql: str) -> list[dict]:
        hits = [m for m in self.metrics if m.matches(promql)]
        return [{"metric": {"__name__": m.metric, **m.labels}, "value": m.value} for m in hits]

    def list_pods(self) -> list[dict]:
        return [
            {
                "name": p.name,
                "phase": p.phase,
                "ready": p.ready,
                "restartCount": p.restart_count,
                "reason": p.reason,
                "lastExitCode": p.last_exit_code,
            }
            for p in self.pods
        ]

    def get_logs(self, pod: str, tail: int = 50) -> str:
        text = self.logs.get(pod, "")
        lines = text.strip().splitlines()
        return "\n".join(lines[-tail:])

    def get_events(self) -> list[str]:
        return list(self.events)


# --------------------------------------------------------------------------- #
# 1. Memory leak -> OOMKilled
# --------------------------------------------------------------------------- #
OOM_KILLED = Scenario(
    name="oom_killed",
    title="checkout-api pods restarting under memory pressure",
    alert="KubePodCrashLooping firing for deployment/checkout-api (restarts climbing)",
    namespace="default",
    metrics=[
        MetricSeries("container_memory_working_set_bytes",
                     {"pod": "checkout-api-6c9f", "container": "app"}, 1_060_000_000),
        MetricSeries("kube_pod_container_resource_limits",
                     {"pod": "checkout-api-6c9f", "resource": "memory"}, 1_073_741_824),  # 1Gi
        MetricSeries("kube_pod_container_status_restarts_total",
                     {"pod": "checkout-api-6c9f"}, 7),
        MetricSeries("kube_pod_container_status_last_terminated_reason",
                     {"pod": "checkout-api-6c9f", "reason": "OOMKilled"}, 1),
    ],
    pods=[
        PodStatus("checkout-api-6c9f", "Running", ready=False, restart_count=7,
                  reason="OOMKilled", last_exit_code=137),
        PodStatus("checkout-api-6c9f-b2", "Running", ready=True, restart_count=0),
    ],
    logs={
        "checkout-api-6c9f": """
2025-12-14T10:12:01Z INFO  starting checkout-api build=1.8.3
2025-12-14T10:14:44Z WARN  cache size 812MB approaching soft limit
2025-12-14T10:16:20Z WARN  cache size 1004MB, evictions disabled (config: cache.evict=false)
2025-12-14T10:16:52Z ERROR failed to allocate 32MB buffer: cannot allocate memory
2025-12-14T10:16:52Z FATAL runtime: out of memory
""",
    },
    events=[
        "Warning  OOMKilling  pod/checkout-api-6c9f  Memory cgroup out of memory: killed process 'app' (exit 137)",
        "Normal   Killing     pod/checkout-api-6c9f  Container app failed liveness probe, will be restarted",
    ],
    expected_root_cause="In-memory cache grows unbounded (cache.evict=false) until the container "
                        "exceeds its 1Gi memory limit and is OOMKilled (exit 137), causing repeated restarts.",
    expected_signals=["OOMKilled", "exit 137", "working set near 1Gi limit", "cache.evict=false"],
    expected_runbook="oom-killed.md",
)

# --------------------------------------------------------------------------- #
# 2. Bad config -> CrashLoopBackOff
# --------------------------------------------------------------------------- #
CRASHLOOP = Scenario(
    name="crashloop_config",
    title="payments-worker stuck in CrashLoopBackOff after deploy",
    alert="KubePodCrashLooping firing for deployment/payments-worker",
    namespace="default",
    metrics=[
        MetricSeries("kube_pod_container_status_restarts_total",
                     {"pod": "payments-worker-77d"}, 14),
        MetricSeries("kube_pod_container_status_waiting_reason",
                     {"pod": "payments-worker-77d", "reason": "CrashLoopBackOff"}, 1),
    ],
    pods=[
        PodStatus("payments-worker-77d", "Running", ready=False, restart_count=14,
                  reason="CrashLoopBackOff", last_exit_code=1),
    ],
    logs={
        "payments-worker-77d": """
2025-12-14T09:02:10Z INFO  payments-worker starting build=2.4.0
2025-12-14T09:02:10Z INFO  loading configuration from /etc/config/app.yaml
2025-12-14T09:02:10Z ERROR config validation failed: required key 'STRIPE_WEBHOOK_SECRET' is empty
2025-12-14T09:02:10Z FATAL cannot start without STRIPE_WEBHOOK_SECRET, exiting(1)
""",
    },
    events=[
        "Warning  BackOff  pod/payments-worker-77d  Back-off restarting failed container app",
        "Normal   Pulled   pod/payments-worker-77d  Container image 'payments-worker:2.4.0' already present on machine",
    ],
    expected_root_cause="The 2.4.0 deploy references Secret key STRIPE_WEBHOOK_SECRET that is missing "
                        "from the mounted config, so the process fails validation and exits(1) on every "
                        "start, producing CrashLoopBackOff.",
    expected_signals=["CrashLoopBackOff", "STRIPE_WEBHOOK_SECRET empty", "exit code 1", "config validation failed"],
    expected_runbook="crashloopbackoff.md",
)

# --------------------------------------------------------------------------- #
# 3. CPU throttling -> latency
# --------------------------------------------------------------------------- #
CPU_THROTTLING = Scenario(
    name="cpu_throttling",
    title="search-api p99 latency spike, no errors",
    alert="HighRequestLatency firing for service/search-api (p99 > 2s)",
    namespace="default",
    metrics=[
        MetricSeries("http_request_duration_seconds",  # p99
                     {"service": "search-api", "quantile": "0.99"}, 2.4),
        MetricSeries("container_cpu_cfs_throttled_periods_total",
                     {"pod": "search-api-5f8", "container": "app"}, 4820),
        MetricSeries("container_cpu_cfs_periods_total",
                     {"pod": "search-api-5f8", "container": "app"}, 5000),
        MetricSeries("kube_pod_container_resource_limits",
                     {"pod": "search-api-5f8", "resource": "cpu"}, 0.5),  # 500m
        MetricSeries("http_requests_total",
                     {"service": "search-api", "status": "200"}, 128000),
    ],
    pods=[
        PodStatus("search-api-5f8", "Running", ready=True, restart_count=0),
    ],
    logs={
        "search-api-5f8": """
2025-12-14T11:30:02Z INFO  request completed path=/search status=200 duration_ms=2380
2025-12-14T11:30:03Z INFO  request completed path=/search status=200 duration_ms=2110
2025-12-14T11:30:03Z INFO  request completed path=/search status=200 duration_ms=2455
""",
    },
    events=[],
    expected_root_cause="The container is CPU throttled ~96% of scheduling periods against its 500m CPU "
                        "limit; requests succeed (200s) but queue behind throttling, driving p99 latency > 2s. "
                        "This is a resource-limit problem, not an error/bug.",
    expected_signals=["cfs_throttled_periods ~= cfs_periods (96% throttled)", "500m CPU limit",
                      "all responses are 200", "latency without errors"],
    expected_runbook="cpu-throttling.md",
)

# --------------------------------------------------------------------------- #
# 4. ImagePullBackOff
# --------------------------------------------------------------------------- #
IMAGE_PULL = Scenario(
    name="image_pull",
    title="notifications-api new pods stuck Pending",
    alert="KubePodNotReady firing for deployment/notifications-api",
    namespace="default",
    metrics=[
        MetricSeries("kube_pod_status_phase",
                     {"pod": "notifications-api-9ab", "phase": "Pending"}, 1),
        MetricSeries("kube_pod_container_status_waiting_reason",
                     {"pod": "notifications-api-9ab", "reason": "ImagePullBackOff"}, 1),
    ],
    pods=[
        PodStatus("notifications-api-9ab", "Pending", ready=False, restart_count=0,
                  reason="ImagePullBackOff"),
    ],
    logs={
        "notifications-api-9ab": "",  # container never started, no app logs
    },
    events=[
        "Warning  Failed   pod/notifications-api-9ab  Failed to pull image 'registry.internal/notifications-api:v1.9.2': not found: manifest unknown",
        "Warning  Failed   pod/notifications-api-9ab  Error: ErrImagePull",
        "Warning  BackOff  pod/notifications-api-9ab  Back-off pulling image 'registry.internal/notifications-api:v1.9.2'",
    ],
    expected_root_cause="The deployment references image tag v1.9.2 that does not exist in the internal "
                        "registry (manifest unknown), so the kubelet cannot pull it and the pod stays Pending "
                        "in ImagePullBackOff. Likely a bad tag from CI, not a runtime bug.",
    expected_signals=["ImagePullBackOff / ErrImagePull", "manifest unknown", "no app logs (never started)",
                      "pod Pending"],
    expected_runbook="image-pull.md",
)

# --------------------------------------------------------------------------- #
# 5. High 5xx from a failed dependency
# --------------------------------------------------------------------------- #
HIGH_ERROR_RATE = Scenario(
    name="high_error_rate",
    title="orders-api 5xx spike after inventory-db incident",
    alert="HighErrorRate firing for service/orders-api (5xx ratio > 30%)",
    namespace="default",
    metrics=[
        MetricSeries("http_requests_total",
                     {"service": "orders-api", "status": "500"}, 9400),
        MetricSeries("http_requests_total",
                     {"service": "orders-api", "status": "200"}, 21000),
        MetricSeries("up",
                     {"job": "inventory-db", "instance": "inventory-db:5432"}, 0),  # dependency down
    ],
    pods=[
        PodStatus("orders-api-4d2", "Running", ready=True, restart_count=0),
        PodStatus("orders-api-4d2-b", "Running", ready=True, restart_count=0),
    ],
    logs={
        "orders-api-4d2": """
2025-12-14T12:05:11Z ERROR handler=/orders failed to acquire db connection: dial tcp inventory-db:5432: connect: connection refused
2025-12-14T12:05:11Z ERROR handler=/orders returning 500 (downstream inventory-db unavailable)
2025-12-14T12:05:12Z ERROR handler=/orders failed to acquire db connection: dial tcp inventory-db:5432: connect: connection refused
""",
    },
    events=[],
    expected_root_cause="orders-api itself is healthy, but its downstream dependency inventory-db is down "
                        "(up=0, connection refused on :5432). Failed DB connections surface as 5xx from "
                        "orders-api. Root cause is the dependency, not orders-api.",
    expected_signals=["5xx ratio ~31%", "up{job=inventory-db}=0", "connection refused inventory-db:5432",
                      "orders-api pods healthy"],
    expected_runbook="high-error-rate.md",
)

# --------------------------------------------------------------------------- #
# 6. Disk pressure / volume full
# --------------------------------------------------------------------------- #
DISK_PRESSURE = Scenario(
    name="disk_pressure",
    title="analytics-writer failing writes, node DiskPressure",
    alert="NodeFilesystemAlmostOutOfSpace firing on node ip-10-0-3-21",
    namespace="default",
    metrics=[
        MetricSeries("kubelet_volume_stats_available_bytes",
                     {"persistentvolumeclaim": "analytics-data", "namespace": "default"}, 210_000_000),
        MetricSeries("kubelet_volume_stats_capacity_bytes",
                     {"persistentvolumeclaim": "analytics-data", "namespace": "default"}, 21_000_000_000),
        MetricSeries("kube_node_status_condition",
                     {"node": "ip-10-0-3-21", "condition": "DiskPressure", "status": "true"}, 1),
    ],
    pods=[
        PodStatus("analytics-writer-3ce", "Running", ready=True, restart_count=1, last_exit_code=1),
    ],
    logs={
        "analytics-writer-3ce": """
2025-12-14T13:40:02Z INFO  flushing batch 8821 rows=50000
2025-12-14T13:40:02Z ERROR write failed: no space left on device (/data/analytics.db)
2025-12-14T13:40:02Z ERROR dropping batch 8821, will retry
""",
    },
    events=[
        "Warning  EvictionThresholdMet  node/ip-10-0-3-21  Attempting to reclaim ephemeral-storage",
        "Warning  FailedWrite          pod/analytics-writer-3ce  no space left on device",
    ],
    expected_root_cause="The analytics-data PVC is ~99% full (210MB free of 21GB) and the node reports "
                        "DiskPressure, so writes fail with 'no space left on device'. Root cause is exhausted "
                        "persistent storage, not application logic.",
    expected_signals=["PVC ~99% full", "node DiskPressure=true", "no space left on device"],
    expected_runbook="disk-pressure.md",
)


SCENARIOS: dict[str, Scenario] = {
    s.name: s
    for s in [OOM_KILLED, CRASHLOOP, CPU_THROTTLING, IMAGE_PULL, HIGH_ERROR_RATE, DISK_PRESSURE]
}


def get_scenario(name: str) -> Scenario:
    if name not in SCENARIOS:
        raise KeyError(f"unknown scenario '{name}'. known: {sorted(SCENARIOS)}")
    return SCENARIOS[name]
