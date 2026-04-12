"""Kubernetes access: pod status, logs, and events.

Live mode uses the official `kubernetes` python client with either in-cluster
config (the ServiceAccount from deploy/rbac.yaml) or the local kubeconfig.
Mock mode serves fixture data for the selected scenario.

The live methods only ever READ, and RBAC (deploy/rbac.yaml) restricts the
ServiceAccount to get/list/watch on pods, pods/log, and events in a single
namespace. The agent cannot mutate the cluster.
"""
from __future__ import annotations

from typing import Any

from incident_agent.config import Settings
from incident_agent.scenarios import get_scenario


class K8sClient:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._core = None  # lazy CoreV1Api

    # --- public API used by the MCP tools -----------------------------------
    def list_pods(self, namespace: str) -> list[dict[str, Any]]:
        if self.settings.mock_mode:
            return get_scenario(self.settings.scenario).list_pods()
        return self._list_pods_live(namespace)

    def get_pod_logs(self, namespace: str, pod: str, tail: int = 50) -> str:
        if self.settings.mock_mode:
            return get_scenario(self.settings.scenario).get_logs(pod, tail)
        return self._get_logs_live(namespace, pod, tail)

    def get_events(self, namespace: str) -> list[str]:
        if self.settings.mock_mode:
            return get_scenario(self.settings.scenario).get_events()
        return self._get_events_live(namespace)

    # --- live implementations ----------------------------------------------
    def _core_api(self):
        if self._core is None:
            from kubernetes import client, config  # type: ignore

            if self.settings.in_cluster:
                config.load_incluster_config()
            else:
                config.load_kube_config()
            self._core = client.CoreV1Api()
        return self._core

    def _list_pods_live(self, namespace: str) -> list[dict[str, Any]]:
        core = self._core_api()
        pods = core.list_namespaced_pod(namespace)
        out: list[dict[str, Any]] = []
        for p in pods.items:
            statuses = p.status.container_statuses or []
            cs = statuses[0] if statuses else None
            reason = ""
            last_exit = None
            restarts = 0
            ready = False
            if cs is not None:
                restarts = cs.restart_count
                ready = cs.ready
                if cs.state and cs.state.waiting:
                    reason = cs.state.waiting.reason or ""
                if cs.last_state and cs.last_state.terminated:
                    reason = reason or (cs.last_state.terminated.reason or "")
                    last_exit = cs.last_state.terminated.exit_code
            out.append(
                {
                    "name": p.metadata.name,
                    "phase": p.status.phase,
                    "ready": ready,
                    "restartCount": restarts,
                    "reason": reason,
                    "lastExitCode": last_exit,
                }
            )
        return out

    def _get_logs_live(self, namespace: str, pod: str, tail: int) -> str:
        core = self._core_api()
        try:
            return core.read_namespaced_pod_log(name=pod, namespace=namespace, tail_lines=tail)
        except Exception as exc:  # pod may have no logs (never started)
            return f"(no logs available for {pod}: {exc})"

    def _get_events_live(self, namespace: str) -> list[str]:
        core = self._core_api()
        events = core.list_namespaced_event(namespace)
        return [
            f"{e.type:8s} {e.reason:20s} {e.involved_object.kind}/{e.involved_object.name}  {e.message}"
            for e in events.items
        ]
