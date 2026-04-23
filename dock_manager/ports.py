from __future__ import annotations

import socket
from sqlalchemy.orm import Session

from .models import Instance


def is_port_free(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.2)
        return sock.connect_ex((host, port)) != 0


class PortAllocator:
    def __init__(self, db: Session, host: str, port_min: int, port_max: int):
        self.db = db
        self.host = host
        self.port_min = port_min
        self.port_max = port_max

    def _reserved(self) -> set[int]:
        rows = self.db.query(Instance.gateway_port, Instance.db_port).filter(Instance.is_deleted.is_(False)).all()
        used: set[int] = set()
        for gateway, db in rows:
            used.add(gateway)
            used.add(db)
            used.add(db + 1)
            used.add(db + 2)
        return used

    def allocate_quad(self) -> tuple[int, int, int, int]:
        reserved = self._reserved()
        for gateway_port in range(self.port_min, self.port_max):
            db_port = gateway_port + 1
            pooler_port = gateway_port + 2
            kong_https_port = gateway_port + 3
            if kong_https_port > self.port_max:
                break
            if (
                gateway_port in reserved
                or db_port in reserved
                or pooler_port in reserved
                or kong_https_port in reserved
            ):
                continue
            if (
                is_port_free(self.host, gateway_port)
                and is_port_free(self.host, db_port)
                and is_port_free(self.host, pooler_port)
                and is_port_free(self.host, kong_https_port)
            ):
                return gateway_port, db_port, pooler_port, kong_https_port
        raise RuntimeError("No available gateway/db/pooler/https port block in configured range.")
