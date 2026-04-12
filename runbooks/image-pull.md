# Runbook: ImagePullBackOff / ErrImagePull

## Symptoms
- New pods stuck `Pending`, never `Running`; `KubePodNotReady` alert.
- Waiting reason `ImagePullBackOff` or `ErrImagePull`.
- No application logs at all, because the container never started.

## Diagnosis
- Read events for the pod. The message states the cause directly:
  - `manifest unknown` / `not found` -> the image tag does not exist in the registry (usually a bad tag from CI).
  - `unauthorized` / `pull access denied` -> missing or wrong imagePullSecret / registry credentials.
  - `no such host` / timeout -> the node cannot reach the registry (network/DNS).
- Absence of pod logs is itself a signal: an ImagePull failure means there is nothing to log yet, so do not waste time hunting for app errors.

## Remediation
- Bad tag: correct the image tag in the deployment to one that exists, or re-push the intended tag. Verify the tag is present in the registry before redeploying.
- Auth failure: create/repair the `imagePullSecret` and reference it in the pod spec or service account.
- Registry unreachable: fix node networking/DNS or registry mirror configuration.
- Prevent recurrence: have CI verify the pushed tag exists before it updates the deployment manifest.

## Escalation
- If the tag exists and credentials are correct but pulls still fail, escalate to platform/networking to check registry reachability from the affected nodes.
