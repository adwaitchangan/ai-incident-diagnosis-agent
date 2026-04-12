# Runbook: High Latency from CPU Throttling

## Symptoms
- p99/p95 latency alert firing, but the error rate is normal (responses are 2xx).
- `container_cpu_cfs_throttled_periods_total` is a large fraction of `container_cpu_cfs_periods_total`.
- CPU usage sits pinned at the container's CPU limit.

## Diagnosis
- Compute the throttled ratio: `cfs_throttled_periods / cfs_periods`. A ratio above ~25% means the container is being throttled meaningfully; above ~90% it is severely CPU-starved.
- Confirm requests still succeed (status 200). Latency with throttling and no errors is a resource problem, not a bug or a downstream failure.
- Check the CPU limit (`kube_pod_container_resource_limits{resource="cpu"}`). A tight limit (e.g. 500m) under real traffic causes constant throttling.

## Remediation
- Raise the CPU limit (or remove the limit and rely on requests + node capacity) so the container is not throttled at peak.
- Scale out horizontally to spread load if a single replica is saturated.
- Right-size CPU requests/limits from observed usage; avoid limits far below steady-state usage.
- Add an alert on throttled-period ratio so throttling is caught before it shows up as user-facing latency.

## Escalation
- If latency persists after removing throttling, the bottleneck is elsewhere (downstream call, lock contention) - profile the hot path.
