from pathlib import Path

from dock_manager.supabase_template import SupabaseTemplateService


def test_patch_ports_removes_container_name(tmp_path: Path):
    compose = tmp_path / "docker-compose.yml"
    compose.write_text(
        'services:\n'
        '  imgproxy:\n'
        '    container_name: supabase-imgproxy\n'
        '    ports:\n'
        '      - "8000:8000"\n'
        '  db:\n'
        '    container_name: supabase-db\n'
        '    ports:\n'
        '      - "5432:5432"\n',
        encoding="utf-8",
    )
    SupabaseTemplateService.patch_ports(compose, gateway_port=18010, db_port=18011)
    data = compose.read_text(encoding="utf-8")
    assert "container_name" not in data
    assert '"18010:8000"' in data
    assert '"18011:5432"' in data


def test_patch_ports_keeps_env_based_template_compatible(tmp_path: Path):
    compose = tmp_path / "docker-compose.yml"
    compose.write_text(
        "services:\n"
        "  kong:\n"
        "    ports:\n"
        "      - ${KONG_HTTP_PORT}:8000/tcp\n"
        "  pooler:\n"
        "    ports:\n"
        "      - ${POSTGRES_PORT}:5432\n",
        encoding="utf-8",
    )

    SupabaseTemplateService.patch_ports(compose, gateway_port=18010, db_port=18011)

    data = compose.read_text(encoding="utf-8")
    assert "${KONG_HTTP_PORT}:8000/tcp" in data
    assert "${POSTGRES_PORT}:5432" in data


def test_patch_env_sets_random_ports_and_public_urls(tmp_path: Path):
    env = tmp_path / ".env"
    env.write_text(
        "POSTGRES_PASSWORD=example\n"
        "JWT_SECRET=example\n"
        "ANON_KEY=old-anon\n"
        "SERVICE_ROLE_KEY=old-service\n"
        "DASHBOARD_USERNAME=old-user\n"
        "DASHBOARD_PASSWORD=old-pass\n"
        "SUPABASE_PUBLIC_URL=http://localhost:8000\n"
        "API_EXTERNAL_URL=http://localhost:8000\n"
        "SITE_URL=http://localhost:8000\n"
        "POSTGRES_PORT=5432\n"
        "KONG_HTTP_PORT=8000\n",
        encoding="utf-8",
    )

    creds = SupabaseTemplateService.patch_env(
        env,
        public_url="http://127.0.0.1:18014",
        dashboard_user="supabase",
        dashboard_password="secret",
        gateway_port=18014,
        db_port=18015,
        pooler_port=18016,
        kong_https_port=18017,
    )

    data = env.read_text(encoding="utf-8")
    assert "SUPABASE_PUBLIC_URL=http://127.0.0.1:18014" in data
    assert "API_EXTERNAL_URL=http://127.0.0.1:18014" in data
    assert "SITE_URL=http://127.0.0.1:18014" in data
    assert "KONG_HTTP_PORT=18014" in data
    assert "KONG_HTTPS_PORT=18017" in data
    assert "POSTGRES_PORT=18015" in data
    assert "POOLER_PROXY_PORT_TRANSACTION=18016" in data
    assert creds["dashboard_user"] == "supabase"
    assert creds["dashboard_password"] == "secret"
    assert len(creds["anon_key"]) == 64
    assert len(creds["service_role_key"]) == 64


def test_fetch_copies_env_example_to_env(tmp_path: Path):
    instance_dir = tmp_path / "instance"
    service = SupabaseTemplateService(instance_dir)
    service.cache_dir = tmp_path / "cache"
    service.cache_dir.mkdir()
    (service.cache_dir / "docker-compose.yml").write_text("services: {}\n", encoding="utf-8")
    (service.cache_dir / ".env.example").write_text("POSTGRES_PASSWORD=example\n", encoding="utf-8")

    compose_path, env_path = service.fetch()

    assert compose_path.exists()
    assert env_path.exists()
    assert env_path.read_text(encoding="utf-8") == "POSTGRES_PASSWORD=example\n"
