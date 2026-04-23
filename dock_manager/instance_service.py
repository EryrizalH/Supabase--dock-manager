from __future__ import annotations

import shutil
import re
from pathlib import Path
from typing import Callable
from sqlalchemy.orm import Session

from .config import settings
from .docker_compose import DockerComposeError, DockerComposeService
from .models import Instance, OperationLog
from .ports import PortAllocator
from .supabase_template import SupabaseTemplateService, random_password


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return slug or "instance"


class InstanceService:
    def __init__(self, db: Session):
        self.db = db

    def _log(self, instance_id: int, action: str, status: str, message: str) -> None:
        self.db.add(OperationLog(instance_id=instance_id, action=action, status=status, message=message[:4000]))
        self.db.commit()

    def list_instances(self) -> list[Instance]:
        return (
            self.db.query(Instance)
            .filter(Instance.is_deleted.is_(False))
            .order_by(Instance.created_at.desc())
            .all()
        )

    def get_instance(self, instance_id: int) -> Instance | None:
        return self.db.query(Instance).filter(Instance.id == instance_id, Instance.is_deleted.is_(False)).first()

    def create_instance(self, name: str, host: str, progress_cb: Callable[[str], None] | None = None) -> Instance:
        return self.create_instance_with_metadata(name=name, host=host, progress_cb=progress_cb)

    def create_instance_with_metadata(
        self,
        name: str,
        host: str,
        progress_cb: Callable[[str], None] | None = None,
        metadata_cb: Callable[[Instance], None] | None = None,
    ) -> Instance:
        slug_base = slugify(name)
        slug = slug_base
        i = 1
        while self.db.query(Instance).filter(Instance.slug == slug).first():
            i += 1
            slug = f"{slug_base}-{i}"

        allocator = PortAllocator(self.db, host, settings.port_min, settings.port_max)
        gateway_port, db_port, pooler_port, kong_https_port = allocator.allocate_quad()

        instance_dir = settings.data_dir / "instances" / slug
        project_name = f"sdm_{slug}".replace("-", "_")
        public_url = f"http://{host}:{gateway_port}"

        template = SupabaseTemplateService(instance_dir)
        if progress_cb:
            progress_cb("Fetching Supabase Docker template ...")
        compose_path, env_path = template.fetch(progress_cb=progress_cb)
        template.patch_ports(compose_path, gateway_port=gateway_port, db_port=db_port)
        if progress_cb:
            progress_cb(
                f"Allocated ports gateway={gateway_port}, db={db_port}, pooler={pooler_port}, https={kong_https_port}"
            )
        creds = template.patch_env(
            env_path,
            public_url=public_url,
            dashboard_user="supabase",
            dashboard_password=random_password(18),
            gateway_port=gateway_port,
            db_port=db_port,
            pooler_port=pooler_port,
            kong_https_port=kong_https_port,
        )

        instance = Instance(
            name=name,
            slug=slug,
            project_name=project_name,
            host=host,
            gateway_port=gateway_port,
            db_port=db_port,
            status="created",
            base_path=str(instance_dir),
            public_url=public_url,
            anon_key=creds["anon_key"],
            service_role_key=creds["service_role_key"],
            dashboard_user=creds["dashboard_user"],
            dashboard_password=creds["dashboard_password"],
        )
        self.db.add(instance)
        self.db.commit()
        self.db.refresh(instance)
        if metadata_cb:
            metadata_cb(instance)

        compose = DockerComposeService(project_name=project_name, compose_path=compose_path, env_path=env_path)
        try:
            if progress_cb:
                progress_cb("Pulling images (first deployment can take several minutes) ...")
            compose.pull_with_progress(on_line=progress_cb, retries=2)
            if progress_cb:
                progress_cb("Starting Supabase services ...")
            message = compose.up_with_progress(on_line=progress_cb, retries=2)
            instance.status = compose.status()
            self.db.commit()
            self._log(instance.id, "create", "ok", message or "Instance deployed.")
            if progress_cb:
                progress_cb(f"Deployment finished with status={instance.status}")
            return instance
        except Exception as exc:
            instance.status = "error"
            self.db.commit()
            self._log(instance.id, "create", "error", str(exc))
            if progress_cb:
                progress_cb(f"ERROR: {exc}")
            raise

    def refresh_status(self, instance: Instance) -> Instance:
        base = Path(instance.base_path)
        compose_path = base / "docker-compose.yml"
        self._sanitize_compose_for_multi_instance(compose_path)
        self.repair_instance_env(instance)
        compose = DockerComposeService(instance.project_name, compose_path, base / ".env")
        instance.status = compose.status()
        self.db.commit()
        self.db.refresh(instance)
        return instance

    def action(self, instance: Instance, action: str) -> str:
        base = Path(instance.base_path)
        compose_path = base / "docker-compose.yml"
        self._sanitize_compose_for_multi_instance(compose_path)
        self.repair_instance_env(instance)
        compose = DockerComposeService(instance.project_name, compose_path, base / ".env")
        try:
            if action == "start":
                try:
                    message = compose.start()
                except DockerComposeError as exc:
                    lowered = str(exc).lower()
                    if "has no container to start" in lowered or "no such container" in lowered:
                        # First deploy may fail before container creation; recover with full up.
                        message = compose.up_with_progress(retries=1)
                    else:
                        raise
            elif action == "stop":
                message = compose.stop()
            elif action == "restart":
                message = compose.restart()
            else:
                raise ValueError(f"Unsupported action: {action}")
            instance.status = compose.status()
            self.db.commit()
            self._log(instance.id, action, "ok", message or f"{action} success.")
            return message
        except Exception as exc:
            instance.status = "error"
            self.db.commit()
            self._log(instance.id, action, "error", str(exc))
            raise

    def get_logs(self, instance: Instance, service: str | None = None) -> str:
        base = Path(instance.base_path)
        compose_path = base / "docker-compose.yml"
        self._sanitize_compose_for_multi_instance(compose_path)
        self.repair_instance_env(instance)
        compose = DockerComposeService(instance.project_name, compose_path, base / ".env")
        try:
            return compose.logs(service=service)
        except Exception as exc:
            self._log(instance.id, "logs", "error", str(exc))
            raise

    def delete(self, instance: Instance, destroy: bool) -> str:
        base = Path(instance.base_path)
        compose_path = base / "docker-compose.yml"
        self._sanitize_compose_for_multi_instance(compose_path)
        self.repair_instance_env(instance)
        compose = DockerComposeService(instance.project_name, compose_path, base / ".env")
        try:
            message = compose.down(destroy_volumes=destroy)
            if destroy:
                shutil.rmtree(base, ignore_errors=True)
            instance.status = "deleted"
            instance.is_deleted = True
            self.db.commit()
            self._log(instance.id, "destroy" if destroy else "delete", "ok", message or "Deleted")
            return message
        except Exception as exc:
            self._log(instance.id, "destroy" if destroy else "delete", "error", str(exc))
            raise

    @staticmethod
    def repair_instance_env(instance: Instance) -> None:
        env_path = Path(instance.base_path) / ".env"
        if not env_path.exists():
            return
        pooler_port = instance.db_port + 1
        kong_https_port = instance.db_port + 2
        SupabaseTemplateService.update_env_values(
            env_path,
            {
                "KONG_HTTP_PORT": str(instance.gateway_port),
                "KONG_HTTPS_PORT": str(kong_https_port),
                "POSTGRES_PORT": str(instance.db_port),
                "POOLER_PROXY_PORT_TRANSACTION": str(pooler_port),
                "SUPABASE_PUBLIC_URL": instance.public_url,
                "API_EXTERNAL_URL": instance.public_url,
                "SITE_URL": instance.public_url,
            },
        )

    @staticmethod
    def _sanitize_compose_for_multi_instance(compose_path: Path) -> None:
        if not compose_path.exists():
            return
        text = compose_path.read_text(encoding="utf-8")
        cleaned = re.sub(r"(?m)^\s*container_name:\s*.+\n", "", text)
        if cleaned != text:
            compose_path.write_text(cleaned, encoding="utf-8")
