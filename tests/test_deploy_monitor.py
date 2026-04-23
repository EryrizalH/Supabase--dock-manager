from dock_manager.main import DeployJob, build_readiness, compose_health_checks, http_gateway_state


class DummyResponse:
    def __init__(self, status_code: int):
        self.status_code = status_code


def test_http_gateway_state_ready_on_http_response(monkeypatch):
    monkeypatch.setattr("dock_manager.main.requests.get", lambda *args, **kwargs: DummyResponse(401))

    check = http_gateway_state("http://127.0.0.1:18014", job_failed=False)

    assert check.state == "ready"
    assert "HTTP 401" in check.detail


def test_compose_health_checks_maps_container_states(monkeypatch, tmp_path):
    base_path = tmp_path / "instance"
    base_path.mkdir()
    (base_path / "docker-compose.yml").write_text("services: {}\n", encoding="utf-8")
    (base_path / ".env").write_text("", encoding="utf-8")

    class FakeCompose:
        def __init__(self, *args, **kwargs):
            pass

        def ps(self):
            return [
                {"Service": "kong", "State": "running", "Health": "healthy"},
                {"Service": "storage", "State": "running", "Health": "starting"},
                {"Service": "db", "State": "exited", "Health": ""},
            ]

    monkeypatch.setattr("dock_manager.main.DockerComposeService", FakeCompose)

    job = DeployJob(
        id="job1",
        name="demo",
        host="127.0.0.1",
        status="running",
        project_name="sdm_demo",
        base_path=str(base_path),
    )

    checks = compose_health_checks(job)
    states = {check.label: check.state for check in checks}

    assert states["Service kong"] == "ready"
    assert states["Service storage"] == "loading"
    assert states["Service db"] == "fail"


def test_build_readiness_is_loading_when_some_checks_pending(monkeypatch, tmp_path):
    base_path = tmp_path / "instance"
    base_path.mkdir()
    (base_path / "docker-compose.yml").write_text("services: {}\n", encoding="utf-8")
    (base_path / ".env").write_text("", encoding="utf-8")

    monkeypatch.setattr(
        "dock_manager.main.tcp_port_state",
        lambda label, host, port, job_failed=False: type("C", (), {"label": label, "state": "ready", "detail": "ok"})(),
    )
    monkeypatch.setattr(
        "dock_manager.main.http_gateway_state",
        lambda public_url, job_failed=False: type("C", (), {"label": "Gateway HTTP", "state": "loading", "detail": "wait"})(),
    )
    monkeypatch.setattr(
        "dock_manager.main.compose_health_checks",
        lambda job: [type("C", (), {"label": "Service kong", "state": "ready", "detail": "ok"})()],
    )

    job = DeployJob(
        id="job2",
        name="demo",
        host="127.0.0.1",
        status="running",
        base_path=str(base_path),
        public_url="http://127.0.0.1:18014",
        gateway_port=18014,
        db_port=18015,
    )

    overall, checks = build_readiness(job)

    assert overall == "loading"
    assert len(checks) == 4
