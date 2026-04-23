from __future__ import annotations

import argparse
import getpass

import uvicorn
from sqlalchemy.orm import Session

from .config import settings
from .database import Base, SessionLocal, engine
from .models import AdminUser
from .security import hash_password


def init_admin(db: Session, password: str | None = None) -> None:
    Base.metadata.create_all(bind=engine)
    existing = db.query(AdminUser).filter(AdminUser.username == settings.admin_username).first()
    if existing:
        print(f"Admin '{settings.admin_username}' sudah ada.")
        return
    if password is None:
        password = getpass.getpass("Password admin awal: ").strip()
    if len(password) < 8:
        raise SystemExit("Password minimal 8 karakter.")
    db.add(AdminUser(username=settings.admin_username, password_hash=hash_password(password)))
    db.commit()
    print(f"Admin '{settings.admin_username}' berhasil dibuat.")


def doctor() -> None:
    import shutil
    import subprocess

    checks = {
        "docker": shutil.which("docker") is not None,
        "git": shutil.which("git") is not None,
    }
    print("Dependency check:")
    for name, ok in checks.items():
        print(f"- {name}: {'ok' if ok else 'missing'}")
    if checks["docker"]:
        proc = subprocess.run(["docker", "compose", "version"], capture_output=True, text=True)
        print(f"- docker compose: {'ok' if proc.returncode == 0 else 'failed'}")
    print(f"- data dir: {settings.data_dir}")
    print(f"- db path: {settings.db_path}")
    print(f"- port range: {settings.port_min}-{settings.port_max}")


def runserver(host: str, port: int) -> None:
    uvicorn.run("dock_manager.main:app", host=host, port=port, reload=False)


def main() -> None:
    parser = argparse.ArgumentParser(description="Supabase Dock Manager")
    sub = parser.add_subparsers(dest="command", required=True)

    init_cmd = sub.add_parser("init-admin")
    init_cmd.add_argument("--password", default=None)
    sub.add_parser("doctor")
    run_cmd = sub.add_parser("run")
    run_cmd.add_argument("--host", default="0.0.0.0")
    run_cmd.add_argument("--port", type=int, default=8787)

    args = parser.parse_args()
    db = SessionLocal()
    try:
        if args.command == "init-admin":
            init_admin(db, password=args.password)
        elif args.command == "doctor":
            doctor()
        elif args.command == "run":
            runserver(host=args.host, port=args.port)
    finally:
        db.close()


if __name__ == "__main__":
    main()
