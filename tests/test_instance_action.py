from pathlib import Path

from dock_manager.docker_compose import DockerComposeError
from dock_manager.instance_service import InstanceService


class DummyInstance:
    id = 1
    project_name = "sdm_demo"
    base_path = str(Path("data") / "instances" / "demo")
    status = "created"
    gateway_port = 18014
    db_port = 18015
    public_url = "http://127.0.0.1:18014"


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


def test_repair_instance_env_syncs_legacy_default_ports(tmp_path):
    instance_dir = tmp_path / "demo"
    instance_dir.mkdir()
    env_path = instance_dir / ".env"
    env_path.write_text(
        "KONG_HTTP_PORT=8000\n"
        "KONG_HTTPS_PORT=8443\n"
        "POSTGRES_PORT=5432\n"
        "POOLER_PROXY_PORT_TRANSACTION=6543\n"
        "SUPABASE_PUBLIC_URL=http://localhost:8000\n"
        "API_EXTERNAL_URL=http://localhost:8000\n"
        "SITE_URL=http://localhost:8000\n",
        encoding="utf-8",
    )

    instance = DummyInstance()
    instance.base_path = str(instance_dir)

    InstanceService.repair_instance_env(instance)

    data = env_path.read_text(encoding="utf-8")
    assert "KONG_HTTP_PORT=18014" in data
    assert "KONG_HTTPS_PORT=18017" in data
    assert "POSTGRES_PORT=18015" in data
    assert "POOLER_PROXY_PORT_TRANSACTION=18016" in data
    assert "SUPABASE_PUBLIC_URL=http://127.0.0.1:18014" in data
    assert "API_EXTERNAL_URL=http://127.0.0.1:18014" in data
    assert "SITE_URL=http://127.0.0.1:18014" in data
