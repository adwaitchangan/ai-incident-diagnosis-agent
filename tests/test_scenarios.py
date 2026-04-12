import os

from incident_agent.scenarios import SCENARIOS, get_scenario

RUNBOOKS = os.environ["RUNBOOKS_DIR"]


def test_at_least_five_scenarios():
    assert len(SCENARIOS) >= 5


def test_every_scenario_is_well_formed():
    for name, s in SCENARIOS.items():
        assert s.name == name
        assert s.alert and s.title
        assert s.expected_root_cause
        assert s.metrics or s.pods, f"{name} has no observable signal"


def test_expected_runbooks_exist_on_disk():
    for s in SCENARIOS.values():
        path = os.path.join(RUNBOOKS, s.expected_runbook)
        assert os.path.isfile(path), f"missing runbook for {s.name}: {path}"


def test_prometheus_mock_matches_by_metric_name():
    s = get_scenario("oom_killed")
    hits = s.query_prometheus("container_memory_working_set_bytes{pod='checkout-api-6c9f'}")
    assert hits and hits[0]["metric"]["__name__"] == "container_memory_working_set_bytes"


def test_unhealthy_pod_is_visible():
    s = get_scenario("crashloop_config")
    pods = s.list_pods()
    bad = [p for p in pods if p["reason"] == "CrashLoopBackOff"]
    assert bad and bad[0]["ready"] is False


def test_image_pull_has_no_app_logs():
    s = get_scenario("image_pull")
    assert s.get_logs("notifications-api-9ab").strip() == ""
    assert any("ErrImagePull" in e for e in s.get_events())
