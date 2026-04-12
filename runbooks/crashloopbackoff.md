# Runbook: CrashLoopBackOff

## Symptoms
- Pod never reaches Ready; status shows `CrashLoopBackOff`.
- Restart count climbs quickly; events show `Back-off restarting failed container`.
- Container exits almost immediately after start (short uptime, exit code 1 or 2).

## Diagnosis
- Read the pod logs for the last terminated container. Configuration/startup failures print a clear fatal line before exit.
- Common causes: missing or empty required env var / Secret key, malformed config file, failed migration, unreachable dependency required at boot, wrong entrypoint/command.
- Confirm this is a startup failure (crashes within seconds of start) versus a runtime crash under load (runs, then dies).
- Correlate with the most recent deploy: a CrashLoopBackOff that started right after a rollout usually points at a config or image change in that release.

## Remediation
- If a required config/Secret key is missing or empty, populate it in the Secret/ConfigMap and restart the rollout; verify the key is actually mounted into the container.
- If a bad deploy introduced the failure, roll back to the last known-good revision (`kubectl rollout undo`) while the fix is prepared.
- Add a startup/readiness probe and config validation in CI so the same misconfiguration fails the pipeline instead of production.

## Escalation
- If logs show no obvious cause and the container still crashes on a clean config, escalate to the service owner with the full crash log and the diff of the triggering deploy.
