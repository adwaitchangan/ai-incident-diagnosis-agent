# Runbook: High 5xx Error Rate

## Symptoms
- `HighErrorRate` alert: the ratio of 5xx to total responses crosses threshold.
- Error rate rises sharply without a matching deploy of the alerting service.

## Diagnosis
- Quantify the ratio: `sum(rate(http_requests_total{status="500"}[5m])) / sum(rate(http_requests_total[5m]))`.
- Read logs for the failing handlers. 5xx caused by `connection refused`, `dial tcp ... connect`, timeouts, or `context deadline exceeded` point to a downstream dependency, not the service itself.
- Check dependency health with `up{job="<dependency>"}`. `up=0` means the target is down / unscrapeable.
- Confirm the alerting service's own pods are healthy (Running, Ready, no restarts). If the service is healthy but errors are high, the cause is downstream.

## Remediation
- If a downstream dependency (database, cache, upstream API) is down, drive remediation there: restart/scale the dependency, fail over, or restore the connection. The alerting service will recover once the dependency does.
- Protect the caller: add timeouts, retries with backoff, and a circuit breaker so a downstream outage degrades gracefully instead of returning raw 5xx.
- If the dependency is healthy and the service is at fault, look at a recent deploy of the service and roll back if needed.

## Escalation
- Page the owning team of the failed dependency. Include the `up` metric, the connection-refused log lines, and the affected endpoint.
