"""Autonomous AI agent REST API routes (scoped X-MI9-Key, slug ACL, streamed uploads, doctor)."""

from __future__ import annotations

import asyncio
import platform
import shutil
import subprocess
import tarfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel

from app.auth import enforce_agent_slug_access, verify_agent_scope
from app.config import get_settings
from app.db import db
from app.security import redact_secrets, stream_upload_to_tempfile
from app.services import agent_deployer, alerts_service, docker_service, orchestrator
from app.services.agent_registry import validate_slug
from app.services.system_monitor import get_system_snapshot, is_demo_mode
from app.store import store

router = APIRouter(prefix="/api/agent", tags=["agent"])


class SetEnvRequest(BaseModel):
    env: dict[str, str]


class DeployProjectRequest(BaseModel):
    name: str = ""
    type: str = ""
    runtime: str = ""
    version: str = ""
    url: str = ""
    health_url: str = ""
    ports: list[str] = []
    resource_limits: dict[str, Any] = {}
    entrypoint: str = ""
    start_command: str = ""
    docker_container: str = ""
    coolify_uuid: str = ""
    cpus: float | None = None
    description: str = ""


class RollbackRequest(BaseModel):
    version: str = ""


@router.get("/server-profile")
async def server_profile(
    caller: dict[str, Any] = Depends(verify_agent_scope("server:read")),
) -> dict[str, Any]:
    db.record_audit(caller["actor"], caller["actor_type"], "agent_server_profile", "mi9", "ok", caller.get("ip", ""))
    return await agent_deployer.get_server_profile()


@router.get("/doctor")
async def doctor_report(
    _: dict[str, Any] = Depends(verify_agent_scope("server:read")),
) -> dict[str, Any]:
    """Post-install and runtime health diagnostics for MI9 Control."""
    cfg = get_settings()
    checks: list[dict[str, Any]] = []

    def add_check(name: str, status_val: str, detail: str) -> None:
        checks.append({"name": name, "status": status_val, "detail": detail})

    # 1. SQLite integrity & WAL size
    try:
        with db.connect() as conn:
            res = conn.execute("PRAGMA integrity_check;").fetchone()
            ok = bool(res and res[0] == "ok")
        db_mb = round(db.db_path.stat().st_size / (1024 * 1024), 2) if db.db_path.exists() else 0.0
        wal_path = Path(str(db.db_path) + "-wal")
        wal_mb = round(wal_path.stat().st_size / (1024 * 1024), 2) if wal_path.exists() else 0.0
        add_check(
            "sqlite_integrity",
            "pass" if ok and wal_mb < 50 else ("warn" if ok else "fail"),
            f"integrity={'ok' if ok else 'ERR'}, db={db_mb}MB, wal={wal_mb}MB",
        )
    except Exception as exc:
        add_check("sqlite_integrity", "fail", str(exc))

    # 2. Disk & RAM headroom
    snap = get_system_snapshot()
    free_gb = snap["storage"]["free_gb"]
    ram_avail = snap["memory"]["available_gb"]
    add_check(
        "ssd_headroom",
        "pass" if free_gb >= 20 else ("warn" if free_gb >= 5 else "fail"),
        f"{free_gb} GB liberi su {snap['storage']['total_gb']} GB ({snap['storage']['percent']}% usati)",
    )
    add_check(
        "ram_headroom",
        "pass" if ram_avail >= 2.0 else ("warn" if ram_avail >= 1.0 else "fail"),
        f"{ram_avail} GB disponibili su {snap['memory']['total_gb']} GB",
    )

    # 3. Security defaults in live mode
    if not is_demo_mode():
        add_check(
            "security_defaults",
            "fail" if cfg.is_default_password else "pass",
            "Credenziali personalizzate attive" if not cfg.is_default_password else "Credenziali di default ancora presenti!",
        )

    # 4. Docker & Compose availability
    if is_demo_mode():
        add_check("docker_runtime", "pass", "Modalità preview/demo attiva")
    else:
        d_info = await asyncio.to_thread(docker_service.list_containers, False)
        d_ok = d_info.get("mode") == "live"
        compose_bin = shutil.which("docker")
        compose_ok = False
        if compose_bin:
            proc = await asyncio.to_thread(
                subprocess.run, ["docker", "compose", "version"], capture_output=True, text=True, timeout=5
            )
            compose_ok = proc.returncode == 0
        add_check(
            "docker_runtime",
            "pass" if (d_ok and compose_ok) else ("warn" if d_ok else "fail"),
            f"daemon={'ok' if d_ok else d_info.get('error')}, compose={'ok' if compose_ok else 'assente'}",
        )

    # 5. Workload PID consistency & log sizes
    logs_dir = cfg.resolved_data_dir / "logs"
    max_log_mb = 0.0
    if logs_dir.is_dir():
        for lf in logs_dir.glob("*.log*"):
            max_log_mb = max(max_log_mb, round(lf.stat().st_size / (1024 * 1024), 2))
    add_check(
        "workload_logs",
        "pass" if max_log_mb <= 12.0 else "warn",
        f"Log più grande: {max_log_mb} MB (limite rotazione 10 MB)",
    )

    # 6. Critical unacknowledged alerts
    crit = [a for a in alerts_service.list_alerts() if a["severity"] == "critical"]
    add_check(
        "active_alerts",
        "pass" if not crit else "warn",
        f"{len(crit)} alert critici attivi",
    )

    overall = "fail" if any(c["status"] == "fail" for c in checks) else (
        "warn" if any(c["status"] == "warn" for c in checks) else "pass"
    )
    return {
        "overall": overall,
        "mode": "demo" if is_demo_mode() else "live",
        "platform": platform.system(),
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "checks": checks,
    }


@router.post("/projects/{slug}/upload")
async def upload_bundle(
    slug: str,
    request: Request,
    file: UploadFile = File(...),
    version: str = Form(default=""),
    caller: dict[str, Any] = Depends(verify_agent_scope("files:write")),
) -> dict[str, Any]:
    enforce_agent_slug_access(caller, slug)
    cfg = get_settings()
    tmp_path: Path | None = None
    try:
        tmp_path = await stream_upload_to_tempfile(file, max_bytes=cfg.max_upload_mb * 1024 * 1024)
        res = await asyncio.to_thread(
            agent_deployer.upload_project_bundle,
            slug,
            file.filename or "bundle.tar.gz",
            tmp_path,
            version,
        )
        db.record_audit(
            caller["actor"],
            caller["actor_type"],
            "agent_upload",
            f"{res['slug']}:{res['version']}",
            "ok",
            request.client.host if request.client else "",
        )
        return res
    except HTTPException:
        raise
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (ValueError, tarfile.TarError, zipfile.BadZipFile) as exc:
        raise HTTPException(status_code=400, detail=f"Archivio o parametri non validi: {exc}") from exc
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)


@router.put("/projects/{slug}/env")
def set_env(
    slug: str,
    payload: SetEnvRequest,
    request: Request,
    caller: dict[str, Any] = Depends(verify_agent_scope("env:write")),
) -> dict[str, Any]:
    enforce_agent_slug_access(caller, slug)
    try:
        res = agent_deployer.set_project_env(slug, payload.env)
        db.record_audit(
            caller["actor"],
            caller["actor_type"],
            "agent_env_set",
            res["slug"],
            "ok",
            request.client.host if request.client else "",
            {"keys": list(payload.env.keys())},
        )
        return res
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/projects/{slug}/deploy")
async def deploy_project(
    slug: str,
    payload: DeployProjectRequest,
    request: Request,
    caller: dict[str, Any] = Depends(verify_agent_scope("projects:deploy")),
) -> dict[str, Any]:
    enforce_agent_slug_access(caller, slug)
    try:
        data = payload.model_dump()
        data["deployed_by"] = caller["actor"]
        data["actor_type"] = caller["actor_type"]
        if payload.cpus is not None:
            limits = dict(data.get("resource_limits") or {})
            limits["cpus"] = payload.cpus
            data["resource_limits"] = limits
        res = await agent_deployer.deploy_project(slug, data)
        db.record_audit(
            caller["actor"],
            caller["actor_type"],
            "agent_deploy",
            slug,
            "ok",
            request.client.host if request.client else "",
            {"version": res["project"]["version"]},
        )
        return res
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        err_msg = redact_secrets(str(exc))
        db.record_audit(
            caller["actor"],
            caller["actor_type"],
            "agent_deploy",
            slug,
            "failed",
            request.client.host if request.client else "",
            {"error": err_msg[:240]},
        )
        raise HTTPException(status_code=502, detail=err_msg) from exc


@router.post("/projects/{slug}/rollback")
async def rollback_project(
    slug: str,
    payload: RollbackRequest,
    request: Request,
    caller: dict[str, Any] = Depends(verify_agent_scope("projects:rollback")),
) -> dict[str, Any]:
    enforce_agent_slug_access(caller, slug)
    try:
        res = await agent_deployer.rollback_project(slug, payload.version, deployed_by=caller["actor"])
        db.record_audit(
            caller["actor"],
            caller["actor_type"],
            "agent_rollback",
            slug,
            "ok",
            request.client.host if request.client else "",
            {"version": res["project"]["version"]},
        )
        return res
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (KeyError, FileNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=redact_secrets(str(exc))) from exc


@router.get("/projects/{slug}/status")
def project_status(
    slug: str,
    caller: dict[str, Any] = Depends(verify_agent_scope("projects:read")),
) -> dict[str, Any]:
    enforce_agent_slug_access(caller, slug)
    clean = validate_slug(slug)
    proj = store.get_project_by_slug(clean)
    if proj is None:
        raise HTTPException(status_code=404, detail=f"Progetto non trovato: {clean}")
    return {"project": proj}


@router.get("/projects/{slug}/logs")
async def project_logs(
    slug: str,
    caller: dict[str, Any] = Depends(verify_agent_scope("logs:read")),
) -> dict[str, Any]:
    enforce_agent_slug_access(caller, slug)
    try:
        return await agent_deployer.get_project_logs(slug)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
