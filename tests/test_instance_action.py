from pathlib import Path

from dock_manager.docker_compose import DockerComposeError
from dock_manager.instance_service import InstanceService


class DummyInstance:
    id = 1
    project_name = "sdm_demo"
    base_path = str(Path("data") / "instances" / "demo")
    status = "created"


class DummyQuery:
    def __init__(self, obj):
        self.obj = obj

    def filter(self, *_args, **_kwargs):
        return self

    def order_by(self, *_args, **_kwargs):
        return self

    def all(self):
        return []

    def first(self):
        return self.obj


class DummyDB:
    def __init__(self):
        self.instance = DummyInstance()

    def add(self, _obj):
        return None

    def commit(self):
        return None

    def refresh(self, _obj):
        return None

    def query(self, model):
        if model is type(self.instance):
            return DummyQuery(self.instance)
        return DummyQuery(None)


def test_start_fallback_to_up_when_no_container(monkeypatch):
    db = DummyDB()
    service = InstanceService(db)

    class FakeCompose:
        def __init__(self, *_args, **_kwargs):
            pass

        def start(self):
            raise DockerComposeError('service "db" has no container to start')

        def up_with_progress(self, retries=0):
            return f"up-ok-{retries}"

        def status(self):
            return "running"

    monkeypatch.setattr("dock_manager.instance_service.DockerComposeService", FakeCompose)
    message = service.action(db.instance, "start")
    assert message == "up-ok-1"
    assert db.instance.status == "running"
