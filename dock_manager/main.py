from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import threading
from urllib.parse import quote
from uuid import uuid4

from fastapi import Depends, FastAPI, Form, Request, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session
from starlette.middleware.sessions import SessionMiddleware

from .config import settings
from .database import Base, SessionLocal, engine, get_db
from .instance_service import InstanceService
from .models import AdminUser, OperationLog
from .security import verify_password


app = FastAPI(title=settings.app_name)
app.add_middleware(SessionMiddleware, secret_key=settings.secret_key, same_site="lax", https_only=False)
app.mount("/static", StaticFiles(directory=str(settings.data_dir.parent / "static")), name="static")
templates = Jinja2Templates(directory=str(settings.data_dir.parent / "templates"))

MAX_DEPLOY_LINES = 1200


@dataclass
class DeployJob:
    id: str
    name: str
    host: str
    status: str = "pending"
    lines: list[str] = field(default_factory=list)
    instance_id: int | None = None
    error: str | None = None
    created_at: datetime = field(default_factory=datetime.utcnow)
    updated_at: datetime = field(default_factory=datetime.utcnow)


deploy_jobs: dict[str, DeployJob] = {}
deploy_jobs_lock = threading.Lock()


@app.on_event("startup")
def startup() -> None:
    Base.metadata.create_all(bind=engine)


def current_user(request: Request, db: Session = Depends(get_db)) -> AdminUser:
    user_id = request.session.get("user_id")
    if not user_id:
        raise HTTPException(status_code=401, detail="Not authenticated")
    user = db.query(AdminUser).filter(AdminUser.id == int(user_id)).first()
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return user


@app.get("/", response_class=HTMLResponse)
def index(request: Request, user: AdminUser = Depends(current_user), db: Session = Depends(get_db)):
    service = InstanceService(db)
    instances = service.list_instances()
    return templates.TemplateResponse(
        request=request,
        name="instances.html",
        context={"instances": instances, "user": user, "title": settings.app_name},
    )


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    return templates.TemplateResponse(request=request, name="login.html", context={"error": None, "title": "Login"})


@app.exception_handler(HTTPException)
async def http_exception_handler(_: Request, exc: HTTPException):
    if exc.status_code == 401:
        return RedirectResponse("/login", status_code=303)
    return PlainTextResponse(str(exc.detail), status_code=exc.status_code)


@app.post("/login", response_class=HTMLResponse)
def login(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db),
):
    user = db.query(AdminUser).filter(AdminUser.username == username).first()
    if not user or not verify_password(password, user.password_hash):
        return templates.TemplateResponse(
            request=request,
            name="login.html",
            context={"error": "Username/password salah.", "title": "Login"},
            status_code=400,
        )
    request.session["user_id"] = user.id
    return RedirectResponse("/", status_code=303)


@app.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)


@app.get("/instances/new", response_class=HTMLResponse)
def new_instance_page(request: Request, _: AdminUser = Depends(current_user)):
    return templates.TemplateResponse(
        request=request,
        name="instance_new.html",
        context={"default_host": settings.default_host, "title": "Create Instance"},
    )


@app.post("/instances")
def create_instance(
    name: str = Form(...),
    host: str = Form(...),
    _: AdminUser = Depends(current_user),
):
    job_id = uuid4().hex
    job = DeployJob(id=job_id, name=name, host=host, status="running")
    with deploy_jobs_lock:
        deploy_jobs[job_id] = job

    def add_line(line: str) -> None:
        with deploy_jobs_lock:
            target = deploy_jobs.get(job_id)
            if not target:
                return
            target.lines.append(line)
            if len(target.lines) > MAX_DEPLOY_LINES:
                target.lines = target.lines[-MAX_DEPLOY_LINES:]
            target.updated_at = datetime.utcnow()

    def worker() -> None:
        db = SessionLocal()
        try:
            service = InstanceService(db)
            instance = service.create_instance(name=name, host=host, progress_cb=add_line)
            with deploy_jobs_lock:
                target = deploy_jobs.get(job_id)
                if target:
                    target.status = "success"
                    target.instance_id = instance.id
                    target.updated_at = datetime.utcnow()
        except Exception as exc:
            with deploy_jobs_lock:
                target = deploy_jobs.get(job_id)
                if target:
                    target.status = "failed"
                    target.error = str(exc)
                    target.updated_at = datetime.utcnow()
        finally:
            db.close()

    threading.Thread(target=worker, daemon=True).start()
    return RedirectResponse(f"/deploy-jobs/{job_id}", status_code=303)


@app.get("/deploy-jobs/{job_id}", response_class=HTMLResponse)
def deploy_job_page(job_id: str, request: Request, _: AdminUser = Depends(current_user)):
    with deploy_jobs_lock:
        job = deploy_jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Deploy job not found")
    return templates.TemplateResponse(
        request=request,
        name="deploy_job.html",
        context={"job": job, "title": f"Deploy Job {job.id[:8]}"},
    )


@app.get("/deploy-jobs/{job_id}/panel", response_class=HTMLResponse)
def deploy_job_panel(job_id: str, request: Request, _: AdminUser = Depends(current_user)):
    with deploy_jobs_lock:
        job = deploy_jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Deploy job not found")
    return templates.TemplateResponse(
        request=request,
        name="deploy_job_panel.html",
        context={"job": job},
    )


@app.get("/instances/{instance_id}", response_class=HTMLResponse)
def instance_detail(
    instance_id: int,
    request: Request,
    _: AdminUser = Depends(current_user),
    db: Session = Depends(get_db),
):
    service = InstanceService(db)
    instance = service.get_instance(instance_id)
    if not instance:
        raise HTTPException(status_code=404)
    instance = service.refresh_status(instance)
    logs = db.query(OperationLog).filter(OperationLog.instance_id == instance.id).order_by(OperationLog.created_at.desc()).limit(20)
    logs = logs.all()
    return templates.TemplateResponse(
        request=request,
        name="instance_detail.html",
        context={
            "instance": instance,
            "logs": logs,
            "title": instance.name,
            "action_error": request.query_params.get("error"),
        },
    )


@app.post("/instances/{instance_id}/{action}")
def instance_action(
    instance_id: int,
    action: str,
    _: AdminUser = Depends(current_user),
    db: Session = Depends(get_db),
):
    service = InstanceService(db)
    instance = service.get_instance(instance_id)
    if not instance:
        raise HTTPException(status_code=404)
    if action not in {"start", "stop", "restart"}:
        raise HTTPException(status_code=400)
    try:
        service.action(instance, action)
    except Exception as exc:
        safe_error = quote(str(exc)[:400])
        return RedirectResponse(f"/instances/{instance.id}?error={safe_error}", status_code=303)
    return RedirectResponse(f"/instances/{instance.id}", status_code=303)


@app.post("/instances/{instance_id}/delete")
def instance_delete(
    instance_id: int,
    mode: str = Form("preserve"),
    _: AdminUser = Depends(current_user),
    db: Session = Depends(get_db),
):
    service = InstanceService(db)
    instance = service.get_instance(instance_id)
    if not instance:
        raise HTTPException(status_code=404)
    destroy = mode == "destroy"
    try:
        service.delete(instance, destroy=destroy)
    except Exception as exc:
        safe_error = quote(str(exc)[:400])
        return RedirectResponse(f"/instances/{instance.id}?error={safe_error}", status_code=303)
    return RedirectResponse("/", status_code=303)


@app.get("/instances/{instance_id}/compose-logs", response_class=PlainTextResponse)
def instance_compose_logs(
    instance_id: int,
    service_name: str | None = None,
    _: AdminUser = Depends(current_user),
    db: Session = Depends(get_db),
):
    service = InstanceService(db)
    instance = service.get_instance(instance_id)
    if not instance:
        raise HTTPException(status_code=404)
    return service.get_logs(instance, service_name)
