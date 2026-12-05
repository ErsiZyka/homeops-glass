#!/usr/bin/env python3
"""mi9ctl — Standalone CLI for deploying, inspecting, and rolling back projects on MI9."""

from __future__ import annotations

import argparse
import io
import json
import os
import sys
import tarfile
from pathlib import Path
from typing import Any

import httpx

EXCLUDED_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".pytest_cache", "dist"}


def _cfg() -> tuple[str, str]:
    url = os.environ.get("MI9_URL", "http://127.0.0.1:8088").rstrip("/")
    key = os.environ.get("MI9_API_KEY", "")
    if not key:
        print("ERRORE: imposta MI9_API_KEY prima di usare mi9ctl.", file=sys.stderr)
        sys.exit(2)
    return url, key


def _req(method: str, path: str, **kwargs: Any) -> Any:
    url, key = _cfg()
    headers = {"X-MI9-Key": key, **(kwargs.pop("headers", {}) or {})}
    with httpx.Client(timeout=kwargs.pop("timeout", 60.0)) as client:
        resp = client.request(method, f"{url}{path}", headers=headers, **kwargs)
    if resp.status_code >= 400:
        print(f"HTTP {resp.status_code}: {resp.text}", file=sys.stderr)
        sys.exit(1)
    return resp.json()


def _pack_dir(directory: Path) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for p in directory.rglob("*"):
            rel = p.relative_to(directory)
            if any(part in EXCLUDED_DIRS for part in rel.parts):
                continue
            tf.add(p, arcname=str(rel))
    return buf.getvalue()


def main() -> None:
    parser = argparse.ArgumentParser(prog="mi9ctl", description="CLI operativa per Mini PC MI9")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("profile", help="Mostra specifiche, risorse libere e porte occupate su MI9")
    sub.add_parser("projects", help="Elenca i progetti registrati")
    sub.add_parser("alerts", help="Mostra gli alert attivi")

    p_push = sub.add_parser("push", help="Carica, configura e avvia un progetto su MI9")
    p_push.add_argument("directory", help="Cartella locale del progetto")
    p_push.add_argument("--slug", required=True, help="Slug univoco progetto")
    p_push.add_argument("--name", default="", help="Nome leggibile")
    p_push.add_argument("--runtime", default="", help="docker | coolify | script | systemd")
    p_push.add_argument("--version", default="", help="Etichetta versione (es. v2)")
    p_push.add_argument("--url", default="", help="URL pubblico/locale")
    p_push.add_argument("--health-url", default="", help="Endpoint HTTP healthcheck")
    p_push.add_argument("--mem-mb", type=int, default=512, help="Limite memoria in MB")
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
    elif args.cmd == "logs":
        data = _req("GET", f"/api/agent/projects/{args.slug}/logs")
        print("\n".join(data.get("lines", [])))
    elif args.cmd == "rollback":
        print(json.dumps(_req("POST", f"/api/agent/projects/{args.slug}/rollback", json={"version": args.version}), indent=2))
    elif args.cmd == "push":
        src = Path(args.directory).resolve()
        if not src.is_dir():
            print(f"Directory inesistente: {src}", file=sys.stderr)
            sys.exit(2)
        bundle = _pack_dir(src)
        up = _req(
            "POST",
            f"/api/agent/projects/{args.slug}/upload",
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
            _req("PUT", f"/api/agent/projects/{args.slug}/env", json={"env": env_map})
        dep = _req(
            "POST",
            f"/api/agent/projects/{args.slug}/deploy",
            json={
                "name": args.name or args.slug,
                "runtime": args.runtime,
                "version": up["version"],
                "url": args.url,
                "health_url": args.health_url,
                "resource_limits": {"mem_mb": args.mem_mb},
            },
            timeout=180.0,
        )
        print(json.dumps(dep, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
