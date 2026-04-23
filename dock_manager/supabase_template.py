from __future__ import annotations

from io import BytesIO
from pathlib import Path
import re
import secrets
import shutil
import string
import zipfile
from typing import Callable

import requests

from .config import settings


def random_password(length: int = 24) -> str:
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))


def random_hex(length: int = 64) -> str:
    return secrets.token_hex(length // 2)


class SupabaseTemplateService:
    def __init__(self, instance_dir: Path):
        self.instance_dir = instance_dir
        self.template_ref = settings.template_ref
        self.cache_dir = settings.data_dir / "template-cache" / f"supabase-docker-{self.template_ref}"

    def fetch(self, progress_cb: Callable[[str], None] | None = None) -> tuple[Path, Path]:
        self.instance_dir.mkdir(parents=True, exist_ok=True)
        self._ensure_template_cache(progress_cb=progress_cb)

        # Copy full docker assets so bind mounts like volumes/db/*.sql exist.
        shutil.copytree(self.cache_dir, self.instance_dir, dirs_exist_ok=True)

        compose_path = self.instance_dir / "docker-compose.yml"
        env_path = self.instance_dir / ".env"
        env_example_path = self.instance_dir / ".env.example"
        if env_example_path.exists() and not env_path.exists():
            shutil.copyfile(env_example_path, env_path)
        if not compose_path.exists() or not env_path.exists():
            raise RuntimeError("Supabase docker template missing required files after cache extraction.")
        return compose_path, env_path

    @staticmethod
    def patch_ports(compose_path: Path, gateway_port: int, db_port: int) -> None:
        text = compose_path.read_text(encoding="utf-8")
        text = re.sub(r"(?m)^\s*container_name:\s*.+\n", "", text)
        text = re.sub(r'"8000:8000"', f'"{gateway_port}:8000"', text)
        text = re.sub(r'"5432:5432"', f'"{db_port}:5432"', text)
        compose_path.write_text(text, encoding="utf-8")

    @staticmethod
    def patch_env(
        env_path: Path,
        *,
        public_url: str,
        dashboard_user: str,
        dashboard_password: str,
        gateway_port: int,
        db_port: int,
        pooler_port: int,
        kong_https_port: int,
    ) -> dict[str, str]:
        anon_key = random_hex(64)
        service_role_key = random_hex(64)
        postgres_password = random_password(30)
        jwt_secret = random_hex(64)

        updates = {
            "POSTGRES_PASSWORD": postgres_password,
            "JWT_SECRET": jwt_secret,
            "ANON_KEY": anon_key,
            "SERVICE_ROLE_KEY": service_role_key,
            "DASHBOARD_USERNAME": dashboard_user,
            "DASHBOARD_PASSWORD": dashboard_password,
            "SUPABASE_PUBLIC_URL": public_url,
            "API_EXTERNAL_URL": public_url,
            "SITE_URL": public_url,
            "KONG_HTTP_PORT": str(gateway_port),
            "KONG_HTTPS_PORT": str(kong_https_port),
            "POSTGRES_PORT": str(db_port),
            "POOLER_PROXY_PORT_TRANSACTION": str(pooler_port),
        }

        SupabaseTemplateService.update_env_values(env_path, updates)
        return {
            "anon_key": anon_key,
            "service_role_key": service_role_key,
            "dashboard_user": dashboard_user,
            "dashboard_password": dashboard_password,
        }

    @staticmethod
    def update_env_values(env_path: Path, updates: dict[str, str]) -> None:
        lines = env_path.read_text(encoding="utf-8").splitlines()
        output: list[str] = []
        touched = set()
        for line in lines:
            if not line or line.startswith("#") or "=" not in line:
                output.append(line)
                continue
            key = line.split("=", 1)[0]
            if key in updates:
                output.append(f"{key}={updates[key]}")
                touched.add(key)
            else:
                output.append(line)
        for key, value in updates.items():
            if key not in touched:
                output.append(f"{key}={value}")

        env_path.write_text("\n".join(output) + "\n", encoding="utf-8")

    def _ensure_template_cache(self, progress_cb: Callable[[str], None] | None = None) -> None:
        compose_path = self.cache_dir / "docker-compose.yml"
        env_path = self.cache_dir / ".env.example"
        if compose_path.exists() and env_path.exists():
            if progress_cb:
                progress_cb("Template cache found. Reusing local docker assets.")
            return

        if self.cache_dir.exists():
            shutil.rmtree(self.cache_dir, ignore_errors=True)
        self.cache_dir.mkdir(parents=True, exist_ok=True)

        archive_url = f"https://codeload.github.com/supabase/supabase/zip/refs/heads/{self.template_ref}"
        if progress_cb:
            progress_cb(f"Downloading template archive: {archive_url}")

        # Retry once for transient network failures.
        last_error: Exception | None = None
        raw: bytes | None = None
        for attempt in range(2):
            try:
                raw = self._download_archive(archive_url, progress_cb=progress_cb)
                break
            except Exception as exc:
                last_error = exc
                if progress_cb:
                    progress_cb(f"Template download failed (attempt {attempt + 1}/2): {exc}")
        if raw is None:
            raise RuntimeError(f"Failed to download Supabase template archive: {last_error}")

        with zipfile.ZipFile(BytesIO(raw)) as zf:
            members = zf.infolist()
            processed = 0
            for member in members:
                name = member.filename
                if "/docker/" not in name:
                    continue
                rel = name.split("/docker/", 1)[1]
                if not rel:
                    continue
                target = self.cache_dir / rel
                if member.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(member, "r") as src, target.open("wb") as dst:
                    dst.write(src.read())
                processed += 1
                if progress_cb and processed % 50 == 0:
                    progress_cb(f"Extracted {processed} docker files ...")

        if not compose_path.exists() or not env_path.exists():
            raise RuntimeError("Failed to build Supabase docker template cache.")
        if progress_cb:
            progress_cb("Template cache ready.")

    @staticmethod
    def _download_archive(url: str, progress_cb: Callable[[str], None] | None = None) -> bytes:
        headers = {"User-Agent": "supabase-dock-manager"}
        with requests.get(url, stream=True, timeout=(15, 60), headers=headers) as resp:
            resp.raise_for_status()
            total = int(resp.headers.get("Content-Length", "0"))
            chunks: list[bytes] = []
            downloaded = 0
            last_report_mb = -1
            for chunk in resp.iter_content(chunk_size=1024 * 256):
                if not chunk:
                    continue
                chunks.append(chunk)
                downloaded += len(chunk)
                if progress_cb:
                    current_mb = downloaded // (1024 * 1024)
                    if current_mb != last_report_mb and current_mb % 5 == 0:
                        last_report_mb = current_mb
                        if total > 0:
                            pct = int(downloaded * 100 / total)
                            progress_cb(f"Template download {pct}% ({current_mb} MB)")
                        else:
                            progress_cb(f"Template download {current_mb} MB")
            return b"".join(chunks)
