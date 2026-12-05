"""Autonomous AI agent deployment engine: server profile, safe upload, stack analysis, deploy, healthcheck, rollback."""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import tarfile
import time
import uuid
import zipfile
from pathlib import Path
from typing import Any

import httpx
import psutil

from app.config import get_settings
from app.db import db, utc_now_iso
from app.security import decrypt_secret_dict, encrypt_secret_dict
from app.services import (
    agent_registry,
    ai_service,
    alerts_service,
    coolify_service,
    docker_service,
    orchestrator,
    scripts_bots,
)
from app.services.system_monitor import MI9_SPEC_ROWS, get_system_snapshot, is_demo_mode
from app.store import store


def _slugify(value: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "-", value.strip().lower()).strip("-")
    return cleaned or f"proj-{uuid.uuid4().hex[:6]}"


def _project_root_dir(slug: str) -> Path:
    base = get_settings().resolved_projects_dir.resolve()
    target = (base / _slugify(slug)).resolve()
    if not target.is_relative_to(base):
        raise PermissionError("Slug progetto non valido")
    target.mkdir(parents=True, exist_ok=True)
    return target


def _list_occupied_ports() -> list[int]:
    ports: set[int] = set()
    try:
        for conn in psutil.net_connections(kind="inet"):
            if conn.status == psutil.CONN_LISTEN and conn.laddr:
                ports.add(int(conn.laddr.port))
    except Exception:
        pass
    for c in docker_service.list_containers(include_stats=False).get("containers", []):
        for p in c.get("ports", []):
            if "->" in p:
                try:
                    ports.add(int(p.split("->", 1)[0]))
                except ValueError:
                    pass
    return sorted(ports)


async def get_server_profile() -> dict[str, Any]:
    snap = get_system_snapshot()
    docker_info = docker_service.list_containers(include_stats=False)
    coolify_info = await coolify_service.get_coolify_overview()
    ai_info = await ai_service.get_ai_status()
    return {
        "server_name": snap["server_name"],
        "mode": snap["mode"],
        "specs": MI9_SPEC_ROWS,
        "resources": {
            "cpu_usage_percent": snap["cpu"]["usage_percent"],
            "ram_total_gb": snap["memory"]["total_gb"],
            "ram_available_gb": snap["memory"]["available_gb"],
            "ssd_total_gb": snap["storage"]["total_gb"],
            "ssd_free_gb": snap["storage"]["free_gb"],
            "igpu": snap["igpu"],
        },
        "occupied_ports": _list_occupied_ports(),
        "projects_dir": str(get_settings().resolved_projects_dir),
        "docker": {
            "available": docker_info.get("mode") != "error",
            "containers_count": len(docker_info.get("containers", [])),
            "running_names": [
                c["name"] for c in docker_info.get("containers", []) if c["status"] == "running"
            ],
        },
        "coolify": {
            "connected": coolify_info.get("connected", False),
            "resources_count": len(coolify_info.get("resources", [])),
        },
        "ollama": {
            "online": ai_info.get("online", False),
            "installed_models": [m["name"] for m in ai_info.get("installed_models", [])],
        },
        "recommended_runtimes": ["coolify", "docker", "script", "systemd"],
    }


def _safe_extract_tar(raw_bytes: bytes, dest: Path) -> None:
    with tarfile.open(fileobj=io.BytesIO(raw_bytes), mode="r:*") as tf:
        members = tf.getmembers()
        for m in members:
            target = (dest / m.name).resolve()
            if not target.is_relative_to(dest.resolve()):
                raise PermissionError(f"Zip-slip bloccato nell'archivio: {m.name}")
            if m.issym() or m.islnk():
                raise PermissionError(f"Symlink/hardlink non consentito nell'archivio: {m.name}")
        tf.extractall(dest, filter="data")


def _safe_extract_zip(raw_bytes: bytes, dest: Path) -> None:
    with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
        for info in zf.infolist():
            target = (dest / info.filename).resolve()
            if not target.is_relative_to(dest.resolve()):
                raise PermissionError(f"Zip-slip bloccato nell'archivio: {info.filename}")
        zf.extractall(dest)


def analyze_project_dir(project_dir: Path) -> dict[str, Any]:
    """Inspect uploaded project files to identify dependencies, type, entrypoint, and runtime."""
    files = [p.name for p in project_dir.iterdir()] if project_dir.exists() else []
    has_compose = "docker-compose.yml" in files or "compose.yml" in files
    has_dockerfile = "Dockerfile" in files
    has_requirements = "requirements.txt" in files
    has_pyproject = "pyproject.toml" in files
    has_package_json = "package.json" in files

    dependencies: list[str] = []
    detected_type = "web"
    entrypoint = ""

    if has_requirements:
        reqs = (project_dir / "requirements.txt").read_text(encoding="utf-8", errors="ignore").splitlines()
        dependencies.extend([r.strip() for r in reqs if r.strip() and not r.strip().startswith("#")][:40])
        joined = "\n".join(dependencies).lower()
        if any(k in joined for k in ("aiogram", "python-telegram-bot", "telebot", "pyrogram")):
            detected_type = "telegram_bot"
        elif any(k in joined for k in ("fastapi", "uvicorn", "flask", "django")):
            detected_type = "api"
        else:
            detected_type = "python_script"

    if has_package_json:
        try:
            pkg = json.loads((project_dir / "package.json").read_text(encoding="utf-8"))
            deps = list((pkg.get("dependencies") or {}).keys())
            dependencies.extend(deps[:30])
            if not has_requirements:
                detected_type = "web"
        except Exception:
            pass

    for candidate in ("main.py", "bot.py", "app.py", "run.py", "server.py"):
        if (project_dir / candidate).exists():
            entrypoint = candidate
            break
    if not entrypoint:
        py_files = sorted(project_dir.glob("*.py"))
        if py_files:
            entrypoint = py_files[0].name

    if has_compose or has_dockerfile:
        recommended_runtime = "docker"
    elif has_requirements or entrypoint:
        recommended_runtime = "script"
    else:
        recommended_runtime = "docker"

    return {
        "detected_files": sorted(files)[:50],
        "has_dockerfile": has_dockerfile,
        "has_compose": has_compose,
        "has_requirements": has_requirements,
        "has_pyproject": has_pyproject,
        "has_package_json": has_package_json,
        "dependencies": dependencies,
        "detected_type": detected_type,
        "recommended_runtime": recommended_runtime,
        "entrypoint": entrypoint,
        "recommended_limits": {"mem_mb": 512, "cpus": 0.75},
    }


def upload_project_bundle(
    slug: str, filename: str, raw_bytes: bytes, version: str = ""
) -> dict[str, Any]:
    clean_slug = _slugify(slug)
    proj_root = _project_root_dir(clean_slug)
    ver = version.strip() or f"v{int(time.time())}"
    release_dir = (proj_root / "releases" / ver).resolve()
    if release_dir.exists():
        shutil.rmtree(release_dir)
    release_dir.mkdir(parents=True, exist_ok=True)

    lower = filename.lower()
    if lower.endswith(".zip"):
        _safe_extract_zip(raw_bytes, release_dir)
    elif lower.endswith((".tar.gz", ".tgz", ".tar")):
        _safe_extract_tar(raw_bytes, release_dir)
    else:
        raise ValueError("Formato archivio supportato: .tar.gz, .tgz, .tar oppure .zip")

    # If archive wrapped everything inside a single top directory, unwrap for convenience
    children = list(release_dir.iterdir())
    if len(children) == 1 and children[0].is_dir():
        inner = children[0]
        for item in list(inner.iterdir()):
            shutil.move(str(item), str(release_dir / item.name))
        inner.rmdir()

    analysis = analyze_project_dir(release_dir)
    return {
        "slug": clean_slug,
        "version": ver,
        "release_path": str(release_dir),
        "analysis": analysis,
    }


def set_project_env(slug: str, env_vars: dict[str, str]) -> dict[str, Any]:
    clean_slug = _slugify(slug)
    proj_root = _project_root_dir(clean_slug)
    encrypted = encrypt_secret_dict(env_vars)

    lines = [f"{k}={v}" for k, v in env_vars.items()]
    env_text = "\n".join(lines) + ("\n" if lines else "")
    env_file = proj_root / ".env"
    env_file.write_text(env_text, encoding="utf-8")
    if os.name == "posix":
        os.chmod(env_file, 0o600)

    current_dir = proj_root / "current"
    if current_dir.exists():
        cur_env = current_dir / ".env"
        cur_env.write_text(env_text, encoding="utf-8")
        if os.name == "posix":
            os.chmod(cur_env, 0o600)

    with db.connect() as conn:
        conn.execute(
            "UPDATE projects SET env_encrypted = ?, updated_at = ? WHERE slug = ?",
            (encrypted, utc_now_iso(), clean_slug),
        )
    return {"slug": clean_slug, "keys_count": len(env_vars), "env_file": str(env_file)}


def _get_project_env_dict(slug: str) -> dict[str, str]:
    with db.connect() as conn:
        row = conn.execute("SELECT env_encrypted FROM projects WHERE slug = ?", (_slugify(slug),)).fetchone()
    if row and row["env_encrypted"]:
        return {str(k): str(v) for k, v in decrypt_secret_dict(row["env_encrypted"]).items()}
    env_file = _project_root_dir(slug) / ".env"
    if env_file.exists():
        out: dict[str, str] = {}
        for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip()
        return out
    return {}


async def _verify_health(health_url: str, workload_id: str | None = None, timeout_s: float = 4.0) -> tuple[bool, str]:
    if health_url:
        for _ in range(3):
            try:
                async with httpx.AsyncClient(timeout=timeout_s) as client:
                    resp = await client.get(health_url)
                    if 200 <= resp.status_code < 400:
                        return True, f"HTTP {resp.status_code}"
            except Exception as exc:
                last_err = str(exc)
            time.sleep(0.3)
        return False, f"Healthcheck fallito su {health_url}: {last_err}"
    if workload_id:
        wl = next((w for w in scripts_bots.list_workloads() if w["id"] == workload_id), None)
        if wl and wl["status"] == "error":
            return False, "Processo terminato con errore"
    return True, "OK"


async def deploy_project(slug: str, payload: dict[str, Any]) -> dict[str, Any]:
    clean_slug = _slugify(slug)
    proj_root = _project_root_dir(clean_slug)
    existing = store.get_project_by_slug(clean_slug)

    releases_dir = proj_root / "releases"
    version = (payload.get("version") or "").strip()
    if not version and releases_dir.exists():
        available = sorted([d.name for d in releases_dir.iterdir() if d.is_dir()], reverse=True)
        version = available[0] if available else "v1"
    version = version or "v1"

    wl_id = f"wl-{clean_slug}"
    release_dir = releases_dir / version
    current_dir = proj_root / "current"
    if release_dir.exists():
        # Stop running background script before swapping release directory
        orchestrator.stop_background_script(wl_id)
        if current_dir.exists():
            shutil.rmtree(current_dir)
        shutil.copytree(release_dir, current_dir)
        # Copy .env into current if exists
        root_env = proj_root / ".env"
        if root_env.exists():
            shutil.copy2(root_env, current_dir / ".env")
    elif not current_dir.exists():
        current_dir.mkdir(parents=True, exist_ok=True)

    analysis = analyze_project_dir(current_dir)
    proj_type = payload.get("type") or analysis["detected_type"]
    runtime = payload.get("runtime") or analysis["recommended_runtime"]
    name = (payload.get("name") or (existing["name"] if existing else clean_slug)).strip()
    url = (payload.get("url") or (existing["url"] if existing else "")).strip()
    health_url = (payload.get("health_url") or "").strip()
    ports = payload.get("ports") or []
    resource_limits = payload.get("resource_limits") or analysis["recommended_limits"]
    entrypoint = (payload.get("entrypoint") or analysis["entrypoint"] or "").strip()
    description = (payload.get("description") or "").strip()
    deployed_by = (payload.get("deployed_by") or "agent").strip()

    env_vars = _get_project_env_dict(clean_slug)
    container_name = (payload.get("docker_container") or clean_slug).strip()
    coolify_uuid = (payload.get("coolify_uuid") or "").strip()

    # Register upfront so workload/project exist
    record = agent_registry.register_project(
        {
            "name": name,
            "slug": clean_slug,
            "type": proj_type,
            "runtime": runtime,
            "path": str(current_dir),
            "url": url,
            "coolify_uuid": coolify_uuid,
            "docker_container": container_name if runtime == "docker" else "",
            "command": str(current_dir / entrypoint) if entrypoint else str(current_dir),
            "status": "running",
            "deployed_by": deployed_by,
            "version": version,
            "ports": ports,
            "health_url": health_url,
            "resource_limits": resource_limits,
            "description": description,
        }
    )

    deploy_ok = True
    deploy_msg = "Deploy completato"

    try:
        if runtime == "docker" and not is_demo_mode():
            if (current_dir / "docker-compose.yml").exists() or (current_dir / "compose.yml").exists():
                proc = subprocess.run(
                    ["docker", "compose", "up", "-d", "--build"],
                    cwd=str(current_dir),
                    capture_output=True,
                    text=True,
                    timeout=180,
                    check=False,
                )
                if proc.returncode != 0:
                    deploy_ok = False
                    deploy_msg = proc.stderr[-300:] or "docker compose up fallito"
            elif (current_dir / "Dockerfile").exists():
                b = subprocess.run(
                    ["docker", "build", "-t", f"mi9/{clean_slug}:{version}", "."],
                    cwd=str(current_dir),
                    capture_output=True,
                    text=True,
                    timeout=180,
                    check=False,
                )
                if b.returncode != 0:
                    deploy_ok = False
                    deploy_msg = b.stderr[-300:] or "docker build fallito"
                else:
                    subprocess.run(["docker", "rm", "-f", container_name], capture_output=True, check=False)
                    run_cmd = ["docker", "run", "-d", "--name", container_name, "--restart", "unless-stopped"]
                    if resource_limits.get("mem_mb"):
                        run_cmd.extend(["--memory", f"{int(resource_limits['mem_mb'])}m"])
                    if (current_dir / ".env").exists():
                        run_cmd.extend(["--env-file", str(current_dir / ".env")])
                    for p in ports:
                        run_cmd.extend(["-p", str(p)])
                    run_cmd.append(f"mi9/{clean_slug}:{version}")
                    r = subprocess.run(run_cmd, capture_output=True, text=True, timeout=30, check=False)
                    if r.returncode != 0:
                        deploy_ok = False
                        deploy_msg = r.stderr[-300:] or "docker run fallito"
        elif runtime == "coolify" and coolify_uuid:
            await coolify_service.resource_action(coolify_uuid, "deploy")
        elif runtime == "script" and entrypoint and (current_dir / entrypoint).exists():
            orchestrator.stop_background_script(wl_id)
            orchestrator.start_background_script(
                wl_id,
                str(current_dir / entrypoint),
                env_overrides=env_vars,
                resource_limits=resource_limits,
            )

        if deploy_ok:
            ok_health, health_msg = await _verify_health(health_url, workload_id=wl_id if runtime == "script" else None)
            if not ok_health:
                deploy_ok = False
                deploy_msg = health_msg
    except Exception as exc:
        deploy_ok = False
        deploy_msg = str(exc)

    if not deploy_ok:
        alerts_service.create_alert("critical", f"deploy:{clean_slug}", f"Deploy fallito: {clean_slug} ({version})", deploy_msg)
        # Automatic rollback if previous version exists
        prev = existing.get("previous_version") if existing else ""
        if prev and (releases_dir / prev).exists():
            await rollback_project(clean_slug, prev, deployed_by="auto-rollback")
            raise RuntimeError(f"Deploy {version} fallito ({deploy_msg}). Rollback automatico eseguito a {prev}.")
        with db.connect() as conn:
            conn.execute("UPDATE projects SET status = 'error', updated_at = ? WHERE slug = ?", (utc_now_iso(), clean_slug))
        raise RuntimeError(f"Deploy {version} fallito: {deploy_msg}")

    return {
        "ok": True,
        "message": deploy_msg,
        "project": store.get_project_by_slug(clean_slug),
        "analysis": analysis,
    }


async def rollback_project(
    slug: str, target_version: str = "", deployed_by: str = "agent"
) -> dict[str, Any]:
    clean_slug = _slugify(slug)
    proj = store.get_project_by_slug(clean_slug)
    if proj is None:
        raise KeyError(f"Progetto non trovato: {clean_slug}")

    ver = target_version.strip() or proj.get("previous_version", "")
    if not ver:
        raise ValueError("Nessuna versione precedente disponibile per il rollback")

    return await deploy_project(
        clean_slug,
        {
            "name": proj["name"],
            "type": proj["type"],
            "runtime": proj["runtime"],
            "version": ver,
            "url": proj["url"],
            "health_url": proj["health_url"],
            "ports": proj["ports"],
            "resource_limits": proj["resource_limits"],
            "deployed_by": deployed_by,
            "description": proj["description"],
        },
    )


async def get_project_logs(slug: str, tail: int = 120) -> dict[str, Any]:
    clean_slug = _slugify(slug)
    proj = store.get_project_by_slug(clean_slug)
    if proj is None:
        raise KeyError(f"Progetto non trovato: {clean_slug}")

    if proj.get("docker_container"):
        try:
            d = docker_service.get_container_logs(proj["docker_container"], tail=tail)
            return {"slug": clean_slug, "lines": d["lines"]}
        except Exception:
            pass
    wl_id = f"wl-{clean_slug}"
    lines = orchestrator.read_workload_log_tail(wl_id, tail=tail)
    if lines:
        return {"slug": clean_slug, "lines": lines}
    return {"slug": clean_slug, "lines": [f"[{proj['updated_at']}] Progetto '{proj['name']}' stato={proj['status']} ({proj['version']})"]}
