"""Autonomous AI agent deployment engine: server profile, safe upload, stack build/install, deploy, healthcheck, rollback."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

import httpx
import psutil
import yaml

from app.config import get_settings
from app.db import db, utc_now_iso
from app.security import (
    PROTECTED_CONTAINERS,
    decrypt_secret_dict,
    encrypt_secret_dict,
    redact_secrets,
    safe_extract_archive,
    validate_health_url,
    validate_http_url,
)
from app.services import (
    agent_registry,
    ai_service,
    alerts_service,
    coolify_service,
    docker_service,
    orchestrator,
)
from app.services.agent_registry import validate_slug
from app.services.system_monitor import MI9_SPEC_ROWS, get_system_snapshot, is_demo_mode
from app.store import store

_VERSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_ENV_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_PORT_MAP_RE = re.compile(r"^(?:127\.0\.0\.1:)?(\d{2,5})(?::(\d{2,5}))?(?:/(?:tcp|udp))?$")
_CONTAINER_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{1,62}$")

_SLUG_LOCKS: dict[str, asyncio.Lock] = {}
logger = logging.getLogger(__name__)


def _get_slug_lock(slug: str) -> asyncio.Lock:
    if slug not in _SLUG_LOCKS:
        _SLUG_LOCKS[slug] = asyncio.Lock()
    return _SLUG_LOCKS[slug]


def validate_version(version: str) -> str:
    clean = (version or "").strip()
    if not clean:
        return f"v{int(time.time())}"
    if not _VERSION_RE.match(clean) or ".." in clean:
        raise PermissionError(f"Versione release non valida: {version}")
    return clean


def _project_root_dir(slug: str) -> Path:
    clean_slug = validate_slug(slug)
    base = get_settings().resolved_projects_dir.resolve()
    base.mkdir(parents=True, exist_ok=True)
    target = (base / clean_slug).resolve()
    if not target.is_relative_to(base):
        raise PermissionError("Slug progetto fuori dal root progetti")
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
    docker_info = await asyncio.to_thread(docker_service.list_containers, False)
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
        "occupied_ports": await asyncio.to_thread(_list_occupied_ports),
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
        "recommended_runtimes": ["coolify", "docker", "script"],
    }


def _detect_asgi_target(project_dir: Path, entrypoint: str) -> str:
    if not entrypoint or not entrypoint.endswith(".py"):
        return ""
    entry_file = project_dir / entrypoint
    if not entry_file.is_file():
        return ""
    text = entry_file.read_text(encoding="utf-8", errors="ignore")
    if "FastAPI(" in text or "Starlette(" in text:
        mod = entry_file.stem
        if re.search(r"^\s*app\s*=", text, re.MULTILINE):
            return f"{mod}:app"
    return ""


def analyze_project_dir(project_dir: Path) -> dict[str, Any]:
    """Inspect uploaded project files to identify dependencies, type, entrypoint, build step, and runtime."""
    files = [p.name for p in project_dir.iterdir()] if project_dir.exists() else []
    has_compose = "docker-compose.yml" in files or "compose.yml" in files
    has_dockerfile = "Dockerfile" in files
    has_requirements = "requirements.txt" in files
    has_pyproject = "pyproject.toml" in files
    has_package_json = "package.json" in files

    dependencies: list[str] = []
    detected_type = "web"
    entrypoint = ""
    asgi_target = ""
    is_frontend_build = False
    node_start_script = ""

    if has_requirements:
        reqs = (project_dir / "requirements.txt").read_text(encoding="utf-8", errors="ignore").splitlines()
        dependencies.extend([r.strip() for r in reqs if r.strip() and not r.strip().startswith("#")][:40])
        joined = "\n".join(dependencies).lower()
        if any(k in joined for k in ("aiogram", "python-telegram-bot", "telebot", "pyrogram")):
            detected_type = "telegram_bot"
        elif any(k in joined for k in ("fastapi", "uvicorn", "flask", "django", "starlette")):
            detected_type = "api"
        else:
            detected_type = "python_script"

    if has_package_json:
        try:
            pkg = json.loads((project_dir / "package.json").read_text(encoding="utf-8"))
            deps = list((pkg.get("dependencies") or {}).keys())
            dev_deps = list((pkg.get("devDependencies") or {}).keys())
            scripts = pkg.get("scripts") or {}
            dependencies.extend((deps + dev_deps)[:30])
            all_js = " ".join(deps + dev_deps).lower()
            if "vite" in all_js or "react-scripts" in all_js or ("react" in all_js and "build" in scripts):
                is_frontend_build = True
                if not has_requirements:
                    detected_type = "web"
            elif not has_requirements:
                detected_type = "node"
            if scripts.get("start"):
                node_start_script = str(scripts["start"])
            if not entrypoint and pkg.get("main"):
                entrypoint = str(pkg["main"])
        except Exception:
            pass

    for candidate in ("main.py", "bot.py", "app.py", "run.py", "server.py", "server.js", "index.js"):
        if (project_dir / candidate).exists():
            entrypoint = candidate
            break
    if not entrypoint:
        py_files = sorted(project_dir.glob("*.py"))
        js_files = sorted(project_dir.glob("*.js"))
        if py_files:
            entrypoint = py_files[0].name
        elif js_files:
            entrypoint = js_files[0].name

    if entrypoint.endswith(".py"):
        asgi_target = _detect_asgi_target(project_dir, entrypoint)
        if asgi_target and detected_type in {"python_script", "web"}:
            detected_type = "api"
        elif detected_type == "web":
            detected_type = "python_script"
    elif entrypoint.endswith(".js") and detected_type == "web" and not is_frontend_build:
        detected_type = "node"

    if has_compose or has_dockerfile:
        recommended_runtime = "docker"
    elif has_requirements or has_pyproject or has_package_json or entrypoint:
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
        "is_frontend_build": is_frontend_build,
        "asgi_target": asgi_target,
        "node_start_script": node_start_script,
        "dependencies": dependencies,
        "detected_type": detected_type,
        "recommended_runtime": recommended_runtime,
        "entrypoint": entrypoint,
        "recommended_limits": {"mem_mb": 512, "cpus": 0.75},
    }


def _prune_old_releases(proj_root: Path, keep_versions: set[str], max_keep: int = 6) -> None:
    releases_dir = proj_root / "releases"
    if not releases_dir.is_dir():
        return
    dirs = sorted(
        [d for d in releases_dir.iterdir() if d.is_dir() and not d.name.startswith(".")],
        key=lambda d: d.stat().st_mtime,
        reverse=True,
    )
    kept = 0
    for d in dirs:
        if d.name in keep_versions:
            kept += 1
            continue
        if kept < max_keep:
            kept += 1
            continue
        shutil.rmtree(d, ignore_errors=True)


def upload_project_bundle(
    slug: str,
    filename: str,
    archive_path_or_bytes: Path | bytes,
    version: str = "",
) -> dict[str, Any]:
    clean_slug = validate_slug(slug)
    proj_root = _project_root_dir(clean_slug)
    ver = validate_version(version)
    releases_root = (proj_root / "releases").resolve()
    releases_root.mkdir(parents=True, exist_ok=True)
    release_dir = (releases_root / ver).resolve()
    if not release_dir.is_relative_to(releases_root) or release_dir == releases_root:
        raise PermissionError("Percorso release non consentito")

    # Stage extraction & unwrap into an isolated temp sibling before replacing any existing release
    staging_dir = (releases_root / f".staging_{ver}_{uuid.uuid4().hex[:8]}").resolve()
    staging_dir.mkdir(parents=True, exist_ok=True)
    old_release_backup: Path | None = None
    tmp_archive: Path | None = None
    try:
        try:
            if isinstance(archive_path_or_bytes, Path):
                arc_path = archive_path_or_bytes
            else:
                tf = tempfile.NamedTemporaryFile(delete=False, prefix="mi9_mem_")
                tf.write(archive_path_or_bytes)
                tf.close()
                tmp_archive = Path(tf.name)
                arc_path = tmp_archive
            safe_extract_archive(arc_path, filename, staging_dir)
        finally:
            if tmp_archive is not None:
                tmp_archive.unlink(missing_ok=True)

        # Safe unwrap when archive placed everything inside one top-level folder
        children = list(staging_dir.iterdir())
        if len(children) == 1 and children[0].is_dir():
            inner = children[0]
            unwrapped = staging_dir / f"__mi9_unwrap_{int(time.time() * 1000)}"
            inner.rename(unwrapped)
            for item in list(unwrapped.iterdir()):
                shutil.move(str(item), str(staging_dir / item.name))
            unwrapped.rmdir()

        if release_dir.exists():
            old_release_backup = (releases_root / f".old_{ver}_{uuid.uuid4().hex[:8]}").resolve()
            release_dir.rename(old_release_backup)
        staging_dir.rename(release_dir)
        if old_release_backup is not None and old_release_backup.exists():
            shutil.rmtree(old_release_backup, ignore_errors=True)
    except Exception:
        shutil.rmtree(staging_dir, ignore_errors=True)
        if old_release_backup is not None and old_release_backup.exists() and not release_dir.exists():
            old_release_backup.rename(release_dir)
        raise

    existing = store.get_project_by_slug(clean_slug)
    keep = {ver}
    if existing:
        if existing.get("version"):
            keep.add(existing["version"])
        if existing.get("previous_version"):
            keep.add(existing["previous_version"])
    _prune_old_releases(proj_root, keep)

    analysis = analyze_project_dir(release_dir)
    return {
        "slug": clean_slug,
        "version": ver,
        "release_path": str(release_dir),
        "analysis": analysis,
    }


def _format_env_line(key: str, val: str) -> str:
    if not _ENV_KEY_RE.match(key):
        raise ValueError(f"Nome variabile ambiente non valido: {key}")
    if any(ch in val for ch in ("\r", "\n", "\x00")):
        raise ValueError(f"Valore variabile ambiente {key} contiene caratteri non consentiti")
    return f"{key}={val}"


def _write_secret_file(path: Path, text: str) -> None:
    if os.name == "posix":
        fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            os.write(fd, text.encode("utf-8"))
        finally:
            os.close(fd)
    else:
        path.write_text(text, encoding="utf-8")


def set_project_env(slug: str, env_vars: dict[str, str]) -> dict[str, Any]:
    clean_slug = validate_slug(slug)
    proj_root = _project_root_dir(clean_slug)

    lines = [_format_env_line(str(k), str(v)) for k, v in env_vars.items()]
    env_text = "\n".join(lines) + ("\n" if lines else "")
    encrypted = encrypt_secret_dict({str(k): str(v) for k, v in env_vars.items()})

    env_file = proj_root / ".env"
    _write_secret_file(env_file, env_text)
    # Persist encrypted blob in project root too so pre-deploy env calls survive until deploy_project
    _write_secret_file(proj_root / ".env.enc", encrypted)

    current_dir = proj_root / "current"
    if current_dir.exists():
        _write_secret_file(current_dir / ".env", env_text)

    with db.connect() as conn:
        conn.execute(
            "UPDATE projects SET env_encrypted = ?, updated_at = ? WHERE slug = ?",
            (encrypted, utc_now_iso(), clean_slug),
        )
        conn.execute(
            "UPDATE workloads SET env_encrypted = ? WHERE id = ?",
            (encrypted, f"wl-{clean_slug}"),
        )
    return {"slug": clean_slug, "keys_count": len(env_vars), "env_file": str(env_file)}


def get_project_env_vars(slug: str) -> dict[str, str]:
    clean_slug = validate_slug(slug)
    if store.get_project_by_slug(clean_slug) is None:
        raise KeyError(f"Progetto non trovato: {clean_slug}")
    _, decoded = _get_project_env_encrypted(clean_slug)
    return decoded


def _get_project_env_encrypted(slug: str) -> tuple[str, dict[str, str]]:
    clean_slug = validate_slug(slug)
    proj_root = _project_root_dir(clean_slug)
    with db.connect() as conn:
        row = conn.execute("SELECT env_encrypted FROM projects WHERE slug = ?", (clean_slug,)).fetchone()
    enc = row["env_encrypted"] if row and row["env_encrypted"] else ""
    if not enc and (proj_root / ".env.enc").is_file():
        enc = (proj_root / ".env.enc").read_text(encoding="utf-8").strip()
    if enc:
        try:
            decoded = {str(k): str(v) for k, v in decrypt_secret_dict(enc).items()}
            return enc, decoded
        except ValueError:
            pass
    env_file = proj_root / ".env"
    if env_file.is_file():
        out: dict[str, str] = {}
        for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip()
        return encrypt_secret_dict(out), out
    return "", {}


async def _run_cmd(argv: list[str], cwd: Path, timeout: int = 180) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(
        *argv,
        cwd=str(cwd),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        out_b, err_b = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise RuntimeError(f"Comando scaduto dopo {timeout}s: {argv[0]}")
    return (
        proc.returncode or 0,
        out_b.decode("utf-8", errors="replace"),
        err_b.decode("utf-8", errors="replace"),
    )


def _validate_compose_file(compose_path: Path, project_root: Path) -> None:
    """Reject privileged flags, host namespaces, and host bind-mounts outside project root."""
    raw = yaml.safe_load(compose_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("docker-compose.yml non valido")
    services = raw.get("services") or {}
    if not isinstance(services, dict) or not services:
        raise ValueError("docker-compose.yml privo di servizi")
    forbidden_keys = {"privileged", "cap_add", "devices", "userns_mode"}
    for svc_name, svc in services.items():
        if not isinstance(svc, dict):
            continue
        if any(svc.get(k) for k in forbidden_keys):
            raise PermissionError(f"Servizio compose '{svc_name}' usa direttive privilegiate non consentite")
        for ns_key in ("network_mode", "pid", "ipc"):
            if str(svc.get(ns_key, "")).strip().lower() == "host":
                raise PermissionError(f"Servizio compose '{svc_name}' richiede {ns_key}: host non consentito")
        for vol in svc.get("volumes") or []:
            v_str = str(vol.get("source", "") if isinstance(vol, dict) else str(vol).split(":", 1)[0]).strip()
            if v_str.startswith("/") or v_str.startswith("~"):
                resolved_v = Path(v_str).resolve()
                if not resolved_v.is_relative_to(project_root.resolve()):
                    raise PermissionError(f"Bind mount fuori dal progetto bloccato: {v_str}")


def _validate_ports(ports: list[Any]) -> list[str]:
    clean: list[str] = []
    for raw in ports:
        s = str(raw).strip()
        if not s:
            continue
        m = _PORT_MAP_RE.match(s)
        if not m:
            raise ValueError(f"Mapping porta non valido: {s}")
        host_port = int(m.group(1))
        if host_port < 1024 or host_port in {8000, 8088, 11434}:
            raise PermissionError(f"Porta host non consentita/riservata: {host_port}")
        clean.append(s)
    return clean


def _parse_port_numbers(ports: list[str]) -> list[int]:
    out: list[int] = []
    for p in ports:
        s = str(p).split("/", 1)[0]
        parts = s.split(":")
        # For host:container or 127.0.0.1:host:container, host port is the one exposed on localhost
        try:
            if len(parts) == 3:
                out.append(int(parts[1]))
            elif len(parts) == 2:
                out.append(int(parts[0]))
            else:
                out.append(int(parts[0]))
        except ValueError:
            continue
    return out


def _venv_python_path(venv_dir: Path) -> Path:
    if os.name == "nt":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


async def _ensure_python_venv(proj_root: Path, current_dir: Path) -> Path:
    venv_dir = proj_root / ".venv"
    venv_py = _venv_python_path(venv_dir)
    if not venv_py.exists():
        # System-site-packages allows reusing already-installed packages cleanly when offline,
        # while still isolating new pip installs inside the project's own .venv.
        rc, _, err = await _run_cmd(
            [sys.executable, "-m", "venv", "--system-site-packages", str(venv_dir)],
            cwd=proj_root,
            timeout=90,
        )
        if rc != 0 or not venv_py.exists():
            raise RuntimeError(f"Creazione virtualenv fallita: {redact_secrets(err[-300:])}")

    req_file = current_dir / "requirements.txt"
    pyproject = current_dir / "pyproject.toml"
    stamp_file = venv_dir / ".mi9_deps_sha"
    dep_hash = ""
    if req_file.is_file():
        dep_hash = hashlib.sha256(req_file.read_bytes()).hexdigest()
    elif pyproject.is_file():
        dep_hash = hashlib.sha256(pyproject.read_bytes()).hexdigest()

    if dep_hash:
        prev_hash = stamp_file.read_text(encoding="utf-8").strip() if stamp_file.exists() else ""
        if prev_hash != dep_hash:
            if req_file.is_file():
                # Skip packages already satisfied unless needed so offline/fast deploys work cleanly
                rc, _, err = await _run_cmd(
                    [str(venv_py), "-m", "pip", "install", "--no-input", "--disable-pip-version-check", "-r", str(req_file)],
                    cwd=current_dir,
                    timeout=180,
                )
            else:
                rc, _, err = await _run_cmd(
                    [str(venv_py), "-m", "pip", "install", "--no-input", "--disable-pip-version-check", "."],
                    cwd=current_dir,
                    timeout=180,
                )
            if rc != 0:
                raise RuntimeError(f"Installazione dipendenze Python fallita: {redact_secrets(err[-300:])}")
            stamp_file.write_text(dep_hash, encoding="utf-8")
    return venv_py


async def _prepare_node_project(
    proj_root: Path, current_dir: Path, prod_only: bool = False
) -> str:
    npm_exe = shutil.which("npm.cmd" if os.name == "nt" else "npm") or shutil.which("npm")
    if not npm_exe:
        raise RuntimeError("npm non installato sull'ambiente di esecuzione")
    pkg_file = current_dir / "package.json"
    pkg_hash = hashlib.sha256(pkg_file.read_bytes()).hexdigest() if pkg_file.is_file() else ""
    cache_nm = proj_root / "node_modules_cache"
    cache_stamp = proj_root / ".mi9_npm_sha"
    target_nm = current_dir / "node_modules"

    pkg_data = json.loads(pkg_file.read_text(encoding="utf-8")) if pkg_file.is_file() else {}
    has_deps = bool(pkg_data.get("dependencies") or (not prod_only and pkg_data.get("devDependencies")))

    if has_deps:
        prev_hash = cache_stamp.read_text(encoding="utf-8").strip() if cache_stamp.exists() else ""
        if prev_hash == pkg_hash and cache_nm.is_dir():
            if not target_nm.exists():
                shutil.copytree(cache_nm, target_nm, symlinks=True)
        else:
            args = [npm_exe, "install", "--no-audit", "--no-fund"]
            if prod_only:
                args.append("--omit=dev")
            rc, _, err = await _run_cmd(args, cwd=current_dir, timeout=180)
            if rc != 0:
                raise RuntimeError(f"npm install fallito: {redact_secrets(err[-300:])}")
            if target_nm.is_dir():
                if cache_nm.exists():
                    shutil.rmtree(cache_nm, ignore_errors=True)
                shutil.copytree(target_nm, cache_nm, symlinks=True)
                cache_stamp.write_text(pkg_hash, encoding="utf-8")
    return npm_exe


async def _verify_health(
    health_url: str,
    workload_id: str | None = None,
    allowed_ports: list[int] | None = None,
    timeout_s: float = 3.0,
) -> tuple[bool, str]:
    clean_url = validate_health_url(health_url, allowed_ports=allowed_ports) if health_url else ""
    if clean_url:
        last_err = "Nessuna risposta valida"
        for _ in range(10):
            try:
                async with httpx.AsyncClient(timeout=timeout_s, follow_redirects=False) as client:
                    resp = await client.get(clean_url)
                    if 200 <= resp.status_code < 400:
                        return True, f"HTTP {resp.status_code}"
                    last_err = f"HTTP {resp.status_code}"
            except Exception as exc:
                last_err = redact_secrets(str(exc))
            if workload_id:
                alive, rc = orchestrator.is_workload_alive(workload_id)
                if not alive and rc is not None:
                    return False, f"Processo terminato prematuramente (exit={rc})"
            await asyncio.sleep(0.5)
        return False, f"Healthcheck fallito su {clean_url}: {last_err}"

    if workload_id:
        await asyncio.sleep(1.2)
        alive, rc = orchestrator.is_workload_alive(workload_id)
        if not alive:
            return False, f"Processo terminato prematuramente (exit={rc})"
    return True, "OK"


async def deploy_project(slug: str, payload: dict[str, Any], allow_rollback: bool = True) -> dict[str, Any]:
    clean_slug = validate_slug(slug)
    async with _get_slug_lock(clean_slug):
        return await _deploy_project_locked(clean_slug, payload, allow_rollback=allow_rollback)


async def _deploy_project_locked(
    clean_slug: str, payload: dict[str, Any], allow_rollback: bool = True
) -> dict[str, Any]:
    proj_root = _project_root_dir(clean_slug)
    existing = store.get_project_by_slug(clean_slug)
    prev_version_for_rollback = (
        existing["version"] if (existing and existing.get("version")) else ""
    )

    releases_dir = (proj_root / "releases").resolve()
    raw_version = (payload.get("version") or "").strip()
    if not raw_version and releases_dir.exists():
        available = sorted([d.name for d in releases_dir.iterdir() if d.is_dir() and not d.name.startswith(".")], reverse=True)
        raw_version = available[0] if available else "v1"
    version = validate_version(raw_version or "v1")
    if prev_version_for_rollback == version:
        prev_version_for_rollback = existing.get("previous_version", "") if existing else ""

    wl_id = f"wl-{clean_slug}"
    release_dir = (releases_dir / version).resolve()
    if not release_dir.is_relative_to(releases_dir):
        raise PermissionError("Versione release non valida")

    current_dir = (proj_root / "current").resolve()
    candidate_dir = release_dir if release_dir.exists() else current_dir

    # Validate inputs, entrypoint, URLs, ports, and Docker manifest BEFORE stopping active workload or replacing current/
    analysis = analyze_project_dir(candidate_dir)
    proj_type = payload.get("type") or analysis["detected_type"]
    runtime = payload.get("runtime") or analysis["recommended_runtime"]
    if runtime not in {"docker", "coolify", "script"}:
        raise ValueError(f"Runtime non supportato per deploy autonomo: {runtime}")

    name = (payload.get("name") or (existing["name"] if existing else clean_slug)).strip()
    url = validate_http_url(payload.get("url") or (existing["url"] if existing else ""), allow_empty=True)
    ports = _validate_ports(payload.get("ports") or (existing["ports"] if existing else []))
    port_nums = _parse_port_numbers(ports)
    health_url = (payload.get("health_url") or "").strip()
    if health_url:
        validate_health_url(health_url, allowed_ports=port_nums)

    raw_limits = dict(payload.get("resource_limits") or analysis["recommended_limits"])
    mem_mb = max(64, min(4096, int(raw_limits.get("mem_mb") or 512)))
    cpus = max(0.1, min(4.0, float(raw_limits.get("cpus") or 0.75)))
    resource_limits = {"mem_mb": mem_mb, "cpus": cpus}

    entrypoint = (payload.get("entrypoint") or analysis["entrypoint"] or "").strip()
    if entrypoint:
        ep_resolved = (candidate_dir / entrypoint).resolve()
        if not ep_resolved.is_relative_to(candidate_dir) or (candidate_dir / entrypoint).is_symlink():
            raise PermissionError(f"Entrypoint fuori dal progetto o symlink: {entrypoint}")
        if payload.get("entrypoint") and payload.get("runtime") != "coolify" and not (candidate_dir / entrypoint).is_file():
            raise FileNotFoundError(f"Entrypoint non trovato nel bundle: {entrypoint}")

    if runtime == "script":
        if analysis["is_frontend_build"]:
            pass
        elif analysis["has_package_json"] and not analysis["has_requirements"] and entrypoint.endswith(".js"):
            if not (candidate_dir / entrypoint).is_file():
                raise FileNotFoundError(f"Entrypoint Node non trovato nel bundle: {entrypoint}")
        elif analysis["has_requirements"] or analysis["has_pyproject"] or entrypoint.endswith(".py"):
            if not entrypoint or not (candidate_dir / entrypoint).is_file():
                raise FileNotFoundError(f"Entrypoint Python non trovato nel bundle: {entrypoint}")
        else:
            raise ValueError("Impossibile determinare entrypoint/build per runtime script")

    start_command = (payload.get("start_command") or "").strip()
    description = (payload.get("description") or "").strip()
    deployed_by = (payload.get("deployed_by") or "agent").strip()

    env_encrypted, env_vars = _get_project_env_encrypted(clean_slug)
    # Agents cannot overwrite arbitrary system container names
    requested_container = (payload.get("docker_container") or "").strip()
    if requested_container and requested_container in PROTECTED_CONTAINERS:
        raise PermissionError(f"Container protetto non sovrascrivibile: {requested_container}")
    if payload.get("actor_type") in {"agent_token", "agent_key"}:
        container_name = f"mi9-{clean_slug}"
    else:
        container_name = requested_container or f"mi9-{clean_slug}"
    if not _CONTAINER_RE.match(container_name):
        raise ValueError(f"Nome container non valido: {container_name}")

    coolify_uuid = (payload.get("coolify_uuid") or "").strip()
    if runtime == "coolify" and not coolify_uuid:
        raise ValueError("Runtime 'coolify' richiede 'coolify_uuid'")

    if runtime == "docker":
        cand_compose = (
            candidate_dir / "docker-compose.yml"
            if (candidate_dir / "docker-compose.yml").is_file()
            else (candidate_dir / "compose.yml" if (candidate_dir / "compose.yml").is_file() else None)
        )
        if not cand_compose and not (candidate_dir / "Dockerfile").is_file():
            raise RuntimeError("Runtime Docker selezionato ma mancano Dockerfile e docker-compose.yml")
        if cand_compose is not None:
            _validate_compose_file(cand_compose, proj_root)

    # Detect file-vs-directory conflicts inside persistent data/ BEFORE stopping active workload
    persistent_data = (proj_root / "data").resolve()

    def _check_merge_conflicts(existing_dir: Path, incoming_dir: Path) -> None:
        if not existing_dir.is_dir() or not incoming_dir.is_dir():
            return
        for item in incoming_dir.rglob("*"):
            if item.is_symlink():
                continue
            rel = item.relative_to(incoming_dir)
            for parent in rel.parents:
                if parent == Path("."):
                    continue
                if (existing_dir / parent).is_file():
                    raise ValueError(
                        f"Conflitto dati persistenti su 'data/{parent.as_posix()}': file esistente incompatibile con directory nella nuova release"
                    )
            target = existing_dir / rel
            if (item.is_dir() and target.is_file()) or (item.is_file() and target.is_dir()):
                raise ValueError(
                    f"Conflitto dati persistenti su 'data/{rel.as_posix()}': tipo file/directory incompatibile tra dati esistenti e nuova release"
                )

    if release_dir.exists():
        cur_data_cand = current_dir / "data"
        rel_data_cand = release_dir / "data"
        if cur_data_cand.is_dir() and not cur_data_cand.is_symlink() and persistent_data.is_dir():
            _check_merge_conflicts(persistent_data, cur_data_cand)
        if rel_data_cand.is_dir() and not rel_data_cand.is_symlink():
            if persistent_data.is_dir():
                _check_merge_conflicts(persistent_data, rel_data_cand)
            if cur_data_cand.is_dir() and not cur_data_cand.is_symlink():
                _check_merge_conflicts(cur_data_cand, rel_data_cand)

    # All pre-deploy validations passed — stage release outside current/ before stopping active workload
    if release_dir.exists():
        with db.connect() as conn:
            prev_wl_row = conn.execute(
                "SELECT target, runtime, status, desired_state, resource_limits_json FROM workloads WHERE id = ?",
                (wl_id,),
            ).fetchone()
        was_running_script = orchestrator.is_workload_alive(wl_id)[0]

        staged_current = (proj_root / f".current_staging_{uuid.uuid4().hex[:8]}").resolve()
        old_current_backup: Path | None = None
        should_restore_script = False
        try:
            shutil.copytree(release_dir, staged_current)
            root_env = proj_root / ".env"
            if root_env.exists():
                shutil.copy2(root_env, staged_current / ".env")

            # Stop active script BEFORE migrating current/data so final shutdown writes are preserved
            stopped_old = await asyncio.to_thread(orchestrator.stop_background_script, wl_id)
            should_restore_script = bool(
                prev_wl_row
                and prev_wl_row["runtime"] == "script"
                and (was_running_script or (stopped_old and prev_wl_row["status"] == "running"))
            )

            if current_dir.exists():
                cur_data = current_dir / "data"
                if cur_data.is_dir() and not cur_data.is_symlink():
                    if persistent_data.is_dir():
                        _check_merge_conflicts(persistent_data, cur_data)
                    staged_data_pre = staged_current / "data"
                    if staged_data_pre.is_dir() and not staged_data_pre.is_symlink():
                        _check_merge_conflicts(cur_data, staged_data_pre)
                    persistent_data.mkdir(parents=True, exist_ok=True)
                    shutil.copytree(cur_data, persistent_data, dirs_exist_ok=True)

            staged_data = staged_current / "data"
            if persistent_data.exists() or staged_data.is_dir():
                persistent_data.mkdir(parents=True, exist_ok=True)
                if staged_data.is_symlink():
                    staged_data.unlink()
                elif staged_data.is_dir():
                    for item in staged_data.rglob("*"):
                        if item.is_symlink():
                            continue
                        rel_sub = item.relative_to(staged_data)
                        dst_item = persistent_data / rel_sub
                        if item.is_dir():
                            dst_item.mkdir(parents=True, exist_ok=True)
                        elif item.is_file() and not dst_item.exists():
                            dst_item.parent.mkdir(parents=True, exist_ok=True)
                            shutil.copy2(item, dst_item)
                    shutil.rmtree(staged_data)
                try:
                    staged_data.symlink_to(persistent_data, target_is_directory=True)
                except OSError:
                    shutil.copytree(persistent_data, staged_data, dirs_exist_ok=True)

            if current_dir.exists():
                old_current_backup = (proj_root / f".current_old_{uuid.uuid4().hex[:8]}").resolve()
                current_dir.rename(old_current_backup)
            staged_current.rename(current_dir)
            if old_current_backup is not None and old_current_backup.exists():
                old_data_link = old_current_backup / "data"
                if old_data_link.is_symlink():
                    old_data_link.unlink()
                shutil.rmtree(old_current_backup, ignore_errors=True)
        except Exception:
            staged_data_cleanup = staged_current / "data"
            if staged_data_cleanup.is_symlink():
                staged_data_cleanup.unlink()
            shutil.rmtree(staged_current, ignore_errors=True)
            if old_current_backup is not None and old_current_backup.exists() and not current_dir.exists():
                old_current_backup.rename(current_dir)
            if should_restore_script and prev_wl_row:
                try:
                    prev_limits = json.loads(prev_wl_row["resource_limits_json"] or "{}")
                    prev_argv, prev_cwd = orchestrator._build_restart_args(wl_id, prev_wl_row["target"])
                    prev_env_overrides: dict[str, str] | None = None
                    if existing and existing.get("ports"):
                        prev_ports = _parse_port_numbers(existing["ports"])
                        if prev_ports and "PORT" not in orchestrator._load_workload_env(wl_id):
                            prev_env_overrides = {"PORT": str(prev_ports[0])}
                    await asyncio.to_thread(
                        orchestrator.start_background_script,
                        wl_id,
                        prev_wl_row["target"],
                        env_overrides=prev_env_overrides,
                        resource_limits=prev_limits,
                        argv=prev_argv,
                        cwd=prev_cwd,
                    )
                except Exception as restore_exc:
                    logger.warning("Ripristino workload fallito per %s dopo rollback staging: %s", clean_slug, restore_exc)
            raise
    elif not current_dir.exists():
        current_dir.mkdir(parents=True, exist_ok=True)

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
            "env_encrypted": env_encrypted,
            "description": description,
        }
    )

    deploy_ok = True
    deploy_msg = "Deploy completato"

    try:
        if runtime == "docker":
            compose_file = (
                current_dir / "docker-compose.yml"
                if (current_dir / "docker-compose.yml").is_file()
                else (current_dir / "compose.yml" if (current_dir / "compose.yml").is_file() else None)
            )
            has_dockerfile = (current_dir / "Dockerfile").is_file()
            if not compose_file and not has_dockerfile:
                raise RuntimeError("Runtime Docker selezionato ma mancano Dockerfile e docker-compose.yml")
            if not is_demo_mode():
                if compose_file is not None:
                    _validate_compose_file(compose_file, proj_root)
                    rc, _, err = await _run_cmd(
                        ["docker", "compose", "-p", f"mi9-{clean_slug}", "up", "-d", "--build"],
                        cwd=current_dir,
                        timeout=240,
                    )
                    if rc != 0:
                        deploy_ok = False
                        deploy_msg = redact_secrets(err[-300:]) or "docker compose up fallito"
                elif has_dockerfile:
                    rc, _, err = await _run_cmd(
                        ["docker", "build", "-t", f"mi9/{clean_slug}:{version}", "."],
                        cwd=current_dir,
                        timeout=240,
                    )
                    if rc != 0:
                        deploy_ok = False
                        deploy_msg = redact_secrets(err[-300:]) or "docker build fallito"
                    else:
                        await _run_cmd(["docker", "rm", "-f", container_name], cwd=current_dir, timeout=30)
                        run_cmd = [
                            "docker",
                            "run",
                            "-d",
                            "--name",
                            container_name,
                            "--restart",
                            "unless-stopped",
                            "--cap-drop=ALL",
                            "--security-opt=no-new-privileges:true",
                            "--pids-limit=256",
                            "--memory",
                            f"{mem_mb}m",
                            "--cpus",
                            f"{cpus}",
                            "--log-opt",
                            "max-size=10m",
                            "--log-opt",
                            "max-file=3",
                            "--label",
                            "mi9.managed=true",
                            "--label",
                            f"mi9.slug={clean_slug}",
                        ]
                        if (current_dir / ".env").is_file():
                            run_cmd.extend(["--env-file", str(current_dir / ".env")])
                        for p in ports:
                            run_cmd.extend(["-p", str(p)])
                        run_cmd.append(f"mi9/{clean_slug}:{version}")
                        rc2, _, err2 = await _run_cmd(run_cmd, cwd=current_dir, timeout=45)
                        if rc2 != 0:
                            deploy_ok = False
                            deploy_msg = redact_secrets(err2[-300:]) or "docker run fallito"

        elif runtime == "coolify":
            await coolify_service.resource_action(coolify_uuid, "deploy")

        elif runtime == "script":
            await asyncio.to_thread(orchestrator.stop_background_script, wl_id)
            run_env = dict(env_vars)
            bind_port = port_nums[0] if port_nums else 0
            if bind_port:
                run_env.setdefault("PORT", str(bind_port))

            argv: list[str]
            if analysis["is_frontend_build"]:
                npm_exe = await _prepare_node_project(proj_root, current_dir, prod_only=False)
                rc_b, _, err_b = await _run_cmd([npm_exe, "run", "build"], cwd=current_dir, timeout=180)
                if rc_b != 0:
                    raise RuntimeError(f"Build frontend fallita: {redact_secrets(err_b[-300:])}")
                dist_dir = current_dir / "dist"
                if not dist_dir.is_dir():
                    dist_dir = current_dir / "build"
                if not dist_dir.is_dir():
                    raise RuntimeError("Build frontend completata ma cartella dist/build mancante")
                serve_port = bind_port or 8099
                # Write lightweight SPA server inside release directory so it's self-contained
                spa_srv = current_dir / ".mi9_spa_serve.py"
                spa_srv.write_text(
                    "import http.server, os, pathlib, socketserver, sys\n"
                    "DIST = pathlib.Path(sys.argv[1]).resolve()\n"
                    "PORT = int(sys.argv[2])\n"
                    "class H(http.server.SimpleHTTPRequestHandler):\n"
                    "    def __init__(self, *a, **kw): super().__init__(*a, directory=str(DIST), **kw)\n"
                    "    def do_GET(self):\n"
                    "        p = self.path.split('?', 1)[0]\n"
                    "        if p != '/' and not (DIST / p.lstrip('/')).exists(): self.path = '/index.html'\n"
                    "        return super().do_GET()\n"
                    "    def log_message(self, *a): pass\n"
                    "socketserver.TCPServer.allow_reuse_address = True\n"
                    "with socketserver.TCPServer(('127.0.0.1', PORT), H) as s: s.serve_forever()\n",
                    encoding="utf-8",
                )
                argv = [sys.executable, str(spa_srv), str(dist_dir), str(serve_port)]
            elif analysis["has_package_json"] and not analysis["has_requirements"] and entrypoint.endswith(".js"):
                await _prepare_node_project(proj_root, current_dir, prod_only=True)
                node_exe = shutil.which("node.exe" if os.name == "nt" else "node") or shutil.which("node")
                if not node_exe:
                    raise RuntimeError("Node.js non installato sull'ambiente di esecuzione")
                argv = [node_exe, str(current_dir / entrypoint)]
            elif analysis["has_requirements"] or analysis["has_pyproject"] or entrypoint.endswith(".py"):
                if not entrypoint or not (current_dir / entrypoint).is_file():
                    raise RuntimeError("Entrypoint Python non trovato nel bundle")
                venv_py = await _ensure_python_venv(proj_root, current_dir)
                if analysis["asgi_target"] and bind_port:
                    argv = [
                        str(venv_py),
                        "-m",
                        "uvicorn",
                        analysis["asgi_target"],
                        "--host",
                        "127.0.0.1",
                        "--port",
                        str(bind_port),
                    ]
                else:
                    argv = [str(venv_py), str(current_dir / entrypoint)]
            else:
                raise RuntimeError("Impossibile determinare entrypoint/build per runtime script")

            # Persist structured command metadata on workload so boot/crash supervisor restarts identically
            target_meta = json.dumps({"argv": argv, "cwd": str(current_dir)})
            with db.connect() as conn:
                conn.execute(
                    "UPDATE workloads SET target = ? WHERE id = ?",
                    (target_meta, wl_id),
                )
            await asyncio.to_thread(
                orchestrator.start_background_script,
                wl_id,
                str(current_dir / (entrypoint or "")),
                env_overrides=run_env,
                resource_limits=resource_limits,
                argv=argv,
                cwd=current_dir,
            )

        if deploy_ok:
            ok_health, health_msg = await _verify_health(
                health_url,
                workload_id=wl_id if runtime == "script" else None,
                allowed_ports=port_nums,
            )
            if not ok_health:
                deploy_ok = False
                deploy_msg = health_msg
    except Exception as exc:
        deploy_ok = False
        deploy_msg = redact_secrets(str(exc))

    if not deploy_ok:
        alerts_service.create_alert(
            "critical",
            f"deploy:{clean_slug}",
            f"Deploy fallito: {clean_slug} ({version})",
            deploy_msg,
        )
        if runtime == "script":
            await asyncio.to_thread(orchestrator.stop_background_script, wl_id)

        if allow_rollback and prev_version_for_rollback and (releases_dir / prev_version_for_rollback).is_dir():
            await _deploy_project_locked(
                clean_slug,
                {
                    "name": name,
                    "type": proj_type,
                    "runtime": runtime,
                    "version": prev_version_for_rollback,
                    "url": url,
                    "health_url": health_url,
                    "ports": ports,
                    "resource_limits": resource_limits,
                    "entrypoint": existing.get("entrypoint", "") if existing else "",
                    "coolify_uuid": coolify_uuid,
                    "deployed_by": "auto-rollback",
                    "description": description,
                },
                allow_rollback=False,
            )
            raise RuntimeError(
                f"Deploy {version} fallito ({deploy_msg}). Rollback automatico eseguito a {prev_version_for_rollback}."
            )

        with db.connect() as conn:
            conn.execute(
                "UPDATE projects SET status = 'error', updated_at = ? WHERE slug = ?",
                (utc_now_iso(), clean_slug),
            )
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
    clean_slug = validate_slug(slug)
    proj = store.get_project_by_slug(clean_slug)
    if proj is None:
        raise KeyError(f"Progetto non trovato: {clean_slug}")

    ver = validate_version(target_version.strip() or proj.get("previous_version", "")) if (target_version.strip() or proj.get("previous_version", "")) else ""
    if not ver:
        raise ValueError("Nessuna versione precedente disponibile per il rollback")

    proj_root = _project_root_dir(clean_slug)
    release_dir = (proj_root / "releases" / ver).resolve()
    if not release_dir.is_relative_to((proj_root / "releases").resolve()) or not release_dir.is_dir():
        raise FileNotFoundError(f"Release di rollback non trovata su disco: {ver}")

    async with _get_slug_lock(clean_slug):
        return await _deploy_project_locked(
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
                "coolify_uuid": proj.get("coolify_uuid", ""),
                "docker_container": proj.get("docker_container", ""),
                "deployed_by": deployed_by,
                "description": proj["description"],
            },
            allow_rollback=False,
        )


async def get_project_logs(slug: str, tail: int = 120) -> dict[str, Any]:
    clean_slug = validate_slug(slug)
    proj = store.get_project_by_slug(clean_slug)
    if proj is None:
        raise KeyError(f"Progetto non trovato: {clean_slug}")

    if proj.get("docker_container"):
        try:
            d = docker_service.get_container_logs(proj["docker_container"], tail=tail)
            return {"slug": clean_slug, "lines": [redact_secrets(l) for l in d["lines"]]}
        except Exception:
            pass
    wl_id = f"wl-{clean_slug}"
    lines = orchestrator.read_workload_log_tail(wl_id, tail=tail)
    if lines:
        return {"slug": clean_slug, "lines": lines}
    return {
        "slug": clean_slug,
        "lines": [f"[{proj['updated_at']}] Progetto '{proj['name']}' stato={proj['status']} ({proj['version']})"],
    }
