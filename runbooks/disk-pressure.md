# Runbook: Disk Pressure / Volume Full

## Symptoms
- `NodeFilesystemAlmostOutOfSpace` alert, or node condition `DiskPressure=true`.
- Application errors like `no space left on device`; writes/flushes failing.
- `kubelet_volume_stats_available_bytes` for a PVC near zero relative to capacity.

## Diagnosis
- Compute free ratio: `kubelet_volume_stats_available_bytes / kubelet_volume_stats_capacity_bytes`. Below ~5% is critical.
- Check node conditions for `DiskPressure`. Under DiskPressure the kubelet may start evicting pods to reclaim ephemeral storage.
- Read logs for `no space left on device` to confirm writes are failing because of exhausted storage rather than permissions or a logic bug.
- Identify whether it is the PVC (persistent volume) or node ephemeral storage that is full; they are remediated differently.

## Remediation
- Persistent volume full: expand the PVC (if the StorageClass allows volume expansion), or free space by rotating/compacting/deleting old data.
- Node ephemeral storage full: clean up unused images/logs, add capacity, or move noisy workloads off the node.
- Add retention/rotation so the volume cannot silently fill (log rotation, TTL on data, compaction).
- Alert on free-space ratio well before exhaustion (e.g. at 20% free) to leave time to act.

## Escalation
- If expansion is not possible and data cannot be safely deleted, escalate to storage/platform to provision additional capacity.
