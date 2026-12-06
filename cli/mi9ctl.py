#!/usr/bin/env python3
"""mi9ctl — Standalone CLI for deploying, inspecting, rolling back, and diagnosing MI9 Control."""

from __future__ import annotations

import argparse
import io
import json
import os
import sys
import tarfile
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

EXCLUDED_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".pytest_cache", "dist", "build"}
_SECRET_FILENAMES = {".env", "id_rsa", "id_ed25519", "mi9_ed25519", "mi9_ed25519.pub"}
_SECRET_SUFFIXES = (".pem", ".key", ".p12", ".pfx")


def _cfg(require_key: bool = True) -> tuple[str, str]:
    url = os.environ.get("MI9_URL", "http://127.0.0.1:8088").rstrip("/")
    key = os.environ.get("MI9_API_KEY", "").strip()
    if require_key and not key:
        print("ERRORE: imposta MI9_API_KEY prima di usare mi9ctl.", file=sys.stderr)
        sys.exit(2)
    return url, key


def _req(method: str, path: str, require_key: bool = True, **kwargs: Any) -> Any:
    url, key = _cfg(require_key=require_key)
    headers = dict(kwargs.pop("headers", {}) or {})
    if key:
        headers["X-MI9-Key"] = key
    with httpx.Client(timeout=kwargs.pop("timeout", 60.0)) as client:
        resp = client.request(method, f"{url}{path}", headers=headers, **kwargs)
    if resp.status_code >= 400:
        print(f"HTTP {resp.status_code}: {resp.text}", file=sys.stderr)
        sys.exit(1)
    return resp.json()


def _pack_dir(directory: Path) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for dirpath, dirnames, filenames in os.walk(directory):
            dirnames[:] = sorted(d for d in dirnames if d not in EXCLUDED_DIRS and not (Path(dirpath) / d).is_symlink())
            for fname in sorted(filenames):
                low = fname.lower()
                if low in _SECRET_FILENAMES or low.startswith(".env.") or any(low.endswith(s) for s in _SECRET_SUFFIXES):
                    continue
                full = Path(dirpath) / fname
                if full.is_symlink():
                    continue
                rel = full.relative_to(directory).as_posix()
                tf.add(full, arcname=rel, recursive=False)
    return buf.getvalue()


def _run_doctor(json_out: bool) -> int:
    health = _req("GET", "/api/health", require_key=False)
    report = _req("GET", "/api/agent/doctor", require_key=True)
    if json_out:
        print(json.dumps({"health": health, "doctor": report}, indent=2, ensure_ascii=False))
    else:
        print(f"MI9 Doctor — {health.get('server')} ({report.get('mode')}) — overall: {report.get('overall', '').upper()}")
        for chk in report.get("checks", []):
            tag = chk["status"].upper().ljust(4)
            print(f"  [{tag}] {chk['name']}: {chk['detail']}")
    overall = report.get("overall", "pass")
    return 2 if overall == "fail" else (1 if overall == "warn" else 0)


def main() -> None:
    parser = argparse.ArgumentParser(prog="mi9ctl", description="CLI operativa per Mini PC MI9")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("profile", help="Mostra specifiche, risorse libere e porte occupate su MI9")
    sub.add_parser("projects", help="Elenca i progetti registrati")
    sub.add_parser("alerts", help="Mostra gli alert attivi")

    p_doc = sub.add_parser("doctor", help="Esegue diagnostica post-installazione e runtime di MI9")
    p_doc.add_argument("--json", action="store_true", help="Output JSON")

    p_push = sub.add_parser("push", help="Carica, configura e avvia un progetto su MI9")
    p_push.add_argument("directory", help="Cartella locale del progetto")
    p_push.add_argument("--slug", required=True, help="Slug univoco progetto")
    p_push.add_argument("--name", default="", help="Nome leggibile")
    p_push.add_argument("--type", dest="project_type", default="", help="telegram_bot | api | node | web | python_script")
    p_push.add_argument("--runtime", default="", help="docker | coolify | script")
    p_push.add_argument("--version", default="", help="Etichetta versione (es. v2)")
    p_push.add_argument("--url", default="", help="URL pubblico/locale")
    p_push.add_argument("--health-url", default="", help="Endpoint HTTP healthcheck")
    p_push.add_argument("--ports", action="append", default=[], help="Mapping porta (ripetibile)")
    p_push.add_argument("--entrypoint", default="", help="File entrypoint")
    p_push.add_argument("--start-command", default="", help="Comando avvio custom")
    p_push.add_argument("--docker-container", default="", help="Nome container Docker")
    p_push.add_argument("--coolify-uuid", default="", help="UUID app/servizio Coolify")
    p_push.add_argument("--mem-mb", type=int, default=512, help="Limite memoria in MB")
    p_push.add_argument("--cpus", type=float, default=0.75, help="Limite CPU")
    p_push.add_argument("--env", action="append", default=[], help="Variabile KEY=VALUE (ripetibile)")

    p_rb = sub.add_parser("rollback", help="Esegue rollback alla versione precedente")
    p_rb.add_argument("slug")
    p_rb.add_argument("--version", default="")

    p_logs = sub.add_parser("logs", help="Legge i log di un progetto")
    p_logs.add_argument("slug")

    args = parser.parse_args()

    if args.cmd == "profile":
        print(json.dumps(_req("GET", "/api/agent/server-profile"), indent=2, ensure_ascii=False))
    elif args.cmd == "projects":
        print(json.dumps(_req("GET", "/api/projects"), indent=2, ensure_ascii=False))
    elif args.cmd == "alerts":
        print(json.dumps(_req("GET", "/api/alerts"), indent=2, ensure_ascii=False))
    elif args.cmd == "doctor":
        sys.exit(_run_doctor(args.json))
    elif args.cmd == "logs":
        data = _req("GET", f"/api/agent/projects/{quote(args.slug, safe='')}/logs")
        print("\n".join(data.get("lines", [])))
    elif args.cmd == "rollback":
        print(
            json.dumps(
                _req("POST", f"/api/agent/projects/{quote(args.slug, safe='')}/rollback", json={"version": args.version}),
                indent=2,
            )
        )
    elif args.cmd == "push":
        src = Path(args.directory).resolve()
        if not src.is_dir():
            print(f"Directory inesistente: {src}", file=sys.stderr)
            sys.exit(2)
        bundle = _pack_dir(src)
        up = _req(
            "POST",
            f"/api/agent/projects/{quote(args.slug, safe='')}/upload",
            data={"version": args.version} if args.version else {},
            files={"file": (f"{args.slug}.tar.gz", bundle, "application/gzip")},
            timeout=120.0,
        )
        if args.env:
            env_map: dict[str, str] = {}
            for item in args.env:
                if "=" in item:
                    k, v = item.split("=", 1)
                    env_map[k.strip()] = v.strip()
            _req("PUT", f"/api/agent/projects/{quote(args.slug, safe='')}/env", json={"env": env_map})
        deploy_payload: dict[str, Any] = {
            "type": args.project_type,
            "runtime": args.runtime,
            "version": up["version"],
            "url": args.url,
            "health_url": args.health_url,
            "ports": args.ports,
            "entrypoint": args.entrypoint,
            "start_command": args.start_command,
            "docker_container": args.docker_container,
            "coolify_uuid": args.coolify_uuid,
            "resource_limits": {"mem_mb": args.mem_mb, "cpus": args.cpus},
        }
        if args.name:
            deploy_payload["name"] = args.name
        dep = _req(
            "POST",
            f"/api/agent/projects/{quote(args.slug, safe='')}/deploy",
            json=deploy_payload,
            timeout=240.0,
        )
        print(json.dumps(dep, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
