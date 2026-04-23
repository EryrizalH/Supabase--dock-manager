from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path
from typing import Callable


class DockerComposeError(RuntimeError):
    pass


def should_retry_network_error(output: str) -> bool:
    lowered = output.lower()
    return "tls handshake timeout" in lowered or "i/o timeout" in lowered


def should_retry_unhealthy_dependency(output: str) -> bool:
    lowered = output.lower()
    return "dependency failed to start" in lowered and "is unhealthy" in lowered


class DockerComposeService:
    def __init__(self, project_name: str, compose_path: Path, env_path: Path):
        self.project_name = project_name
        self.compose_path = compose_path
        self.env_path = env_path

    def _run(self, args: list[str]) -> str:
        cmd = [
            "docker",
            "compose",
            "-p",
            self.project_name,
            "-f",
            str(self.compose_path),
            "--env-file",
            str(self.env_path),
            *args,
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        output = (proc.stdout or "") + (proc.stderr or "")
        if proc.returncode != 0:
            raise DockerComposeError(output.strip() or "docker compose command failed")
        return output.strip()

    def up(self) -> str:
        return self._run(["up", "-d"])

    def pull_with_progress(self, on_line: Callable[[str], None] | None = None, retries: int = 2) -> str:
        return self._run_stream(["pull"], on_line=on_line, retries=retries)

    def up_with_progress(self, on_line: Callable[[str], None] | None = None, retries: int = 2) -> str:
        return self._run_stream(["up", "-d"], on_line=on_line, retries=retries)

    def start(self) -> str:
        return self._run(["start"])

    def stop(self) -> str:
        return self._run(["stop"])

    def restart(self) -> str:
        return self._run(["restart"])

    def down(self, destroy_volumes: bool = False) -> str:
        args = ["down"]
        if destroy_volumes:
            args.append("-v")
        return self._run(args)

    def logs(self, service: str | None = None, tail: int = 200) -> str:
        args = ["logs", "--no-color", "--tail", str(tail)]
        if service:
            args.append(service)
        return self._run(args)

    def ps(self) -> list[dict]:
        raw = self._run(["ps", "--format", "json"])
        if not raw:
            return []
        try:
            rows = json.loads(raw)
        except json.JSONDecodeError:
            rows = None
        if isinstance(rows, list):
            return rows
        if isinstance(rows, dict):
            return [rows]
        parsed: list[dict] = []
        for line in raw.splitlines():
            line = line.strip()
            if not line:
                continue
            item = json.loads(line)
            if isinstance(item, dict):
                parsed.append(item)
        return parsed

    def status(self) -> str:
        try:
            rows = self.ps()
            if not rows:
                return "stopped"
            states = {str(row.get("State", "")).lower() for row in rows}
            if "running" in states:
                return "running"
            if "exited" in states:
                return "stopped"
            return "unknown"
        except Exception:
            return "unknown"

    def _run_stream(
        self,
        args: list[str],
        on_line: Callable[[str], None] | None = None,
        retries: int = 0,
    ) -> str:
        cmd = [
            "docker",
            "compose",
            "-p",
            self.project_name,
            "-f",
            str(self.compose_path),
            "--env-file",
            str(self.env_path),
            *args,
        ]
        attempt = 0
        full_output = ""
        while True:
            if on_line:
                on_line(f"$ {' '.join(cmd)}")
                if attempt > 0:
                    on_line(f"Retry attempt {attempt}/{retries}")
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
            )
            chunks: list[str] = []
            assert proc.stdout is not None
            for raw in proc.stdout:
                normalized = raw.replace("\r", "\n")
                for line in normalized.splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    chunks.append(line)
                    if on_line:
                        on_line(line)
            proc.wait()
            output = "\n".join(chunks)
            full_output = output or full_output
            if proc.returncode == 0:
                return output

            if attempt < retries and should_retry_network_error(output):
                attempt += 1
                if on_line:
                    on_line("Network timeout detected from Docker registry. Retrying ...")
                continue
            if attempt < retries and should_retry_unhealthy_dependency(output):
                attempt += 1
                if on_line:
                    on_line("Docker dependency is still warming up. Waiting 10 seconds before retry ...")
                time.sleep(10)
                continue
            raise DockerComposeError(output.strip() or "docker compose command failed")
