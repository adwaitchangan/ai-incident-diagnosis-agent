# Runbook: Pod OOMKilled / Memory Pressure

## Symptoms
- Pods restarting repeatedly; `KubePodCrashLooping` alert.
- Container `lastState.terminated.reason = OOMKilled`, exit code 137.
- `container_memory_working_set_bytes` trending toward `kube_pod_container_resource_limits{resource="memory"}`.

## Diagnosis
- Confirm the terminated reason is OOMKilled (not a generic crash): check pod status and events for `OOMKilling`.
- Compare working-set memory against the container memory limit. If working set sits at ~95-100% of the limit right before restarts, this is an OOM, not a bug.
- Check logs for allocation failures ("cannot allocate memory", "out of memory") and for caches or buffers growing without bound.
- Distinguish a genuine leak (memory climbs monotonically and never plateaus) from an undersized limit (memory plateaus above the limit for a legitimate working set).

## Remediation
- Short term: raise the container memory limit to restore stability, and/or restart to clear accumulated state.
- If an in-memory cache is unbounded, enable eviction / set a max cache size so it cannot exceed the limit.
- Add a memory-based HorizontalPodAutoscaler or right-size requests/limits from observed usage.
- Long term: fix the leak (profile heap growth) and add an alert on working-set memory exceeding 80% of the limit so you page before the OOM.

## Escalation
- If OOM persists after raising limits and disabling unbounded caches, escalate to the owning service team with a heap profile.
