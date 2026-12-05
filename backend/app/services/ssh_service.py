"""Encrypted SSH profile registry and asyncssh command/session helpers."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import asyncssh

from app.config import get_settings
from app.db import db, utc_now_iso
from app.security import decrypt_secret_dict, encrypt_secret_dict


def list_ssh_profiles() -> list[dict[str, Any]]:
    settings = get_settings()
    profiles: list[dict[str, Any]] = []
    if settings.ssh_host.strip() and settings.ssh_user.strip():
        profiles.append(
            {
                "id": "env-host",
                "name": f"Host MI9 ({settings.ssh_user}@{settings.ssh_host})",
                "host": settings.ssh_host.strip(),
                "port": settings.ssh_port,
                "username": settings.ssh_user.strip(),
                "auth_type": "key_path" if settings.ssh_key_path else "agent",
                "known_hosts_policy": "strict" if settings.ssh_known_hosts else "tofu",
                "source": "env",
                "created_at": "",
            }
        )
    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM ssh_profiles ORDER BY created_at DESC").fetchall()
    for r in rows:
        profiles.append(
            {
                "id": r["id"],
                "name": r["name"],
                "host": r["host"],
                "port": r["port"],
                "username": r["username"],
                "auth_type": r["auth_type"],
                "known_hosts_policy": r["known_hosts_policy"],
                "source": "db",
                "created_at": r["created_at"],
            }
        )
    return profiles


def create_ssh_profile(payload: dict[str, Any]) -> dict[str, Any]:
    pid = f"ssh-{uuid.uuid4().hex[:8]}"
    now = utc_now_iso()
    secret_payload = {}
    if payload.get("secret"):
        secret_payload["secret"] = payload["secret"]
    if payload.get("passphrase"):
        secret_payload["passphrase"] = payload["passphrase"]
    enc = encrypt_secret_dict(secret_payload)

    with db.connect() as conn:
        conn.execute(
            """INSERT INTO ssh_profiles (id, name, host, port, username, auth_type, secret_encrypted, known_hosts_policy, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                pid,
                payload["name"].strip(),
                payload["host"].strip(),
                int(payload.get("port", 22)),
                payload["username"].strip(),
                payload.get("auth_type", "key_path"),
                enc,
                payload.get("known_hosts_policy", "tofu"),
                now,
            ),
        )
    return next(p for p in list_ssh_profiles() if p["id"] == pid)


def delete_ssh_profile(profile_id: str) -> bool:
    if profile_id == "env-host":
        return False
    with db.connect() as conn:
        cur = conn.execute("DELETE FROM ssh_profiles WHERE id = ?", (profile_id,))
        return cur.rowcount > 0


def resolve_ssh_connection_kwargs(profile_id: str | None) -> dict[str, Any] | None:
    settings = get_settings()
    if profile_id == "env-host" or (
        not profile_id and settings.ssh_host.strip() and settings.ssh_user.strip()
    ):
        if not settings.ssh_host.strip():
            return None
        kwargs: dict[str, Any] = {
            "host": settings.ssh_host.strip(),
            "port": settings.ssh_port,
            "username": settings.ssh_user.strip() or "ubuntu",
            "known_hosts": settings.ssh_known_hosts or None,
        }
        if settings.ssh_key_path.strip() and Path(settings.ssh_key_path).exists():
            kwargs["client_keys"] = [settings.ssh_key_path.strip()]
        return kwargs

    if not profile_id:
        return None

    with db.connect() as conn:
        row = conn.execute("SELECT * FROM ssh_profiles WHERE id = ?", (profile_id,)).fetchone()
    if row is None:
        return None

    secrets = decrypt_secret_dict(row["secret_encrypted"])
    kwargs = {
        "host": row["host"],
        "port": int(row["port"]),
        "username": row["username"],
        "known_hosts": settings.ssh_known_hosts or None,
    }
    auth_type = row["auth_type"]
    secret_val = secrets.get("secret", "")
    passphrase = secrets.get("passphrase") or None
    if auth_type == "key_path" and secret_val:
        kwargs["client_keys"] = [secret_val]
        if passphrase:
            kwargs["passphrase"] = passphrase
    elif auth_type == "private_key" and secret_val:
        kwargs["client_keys"] = [asyncssh.import_private_key(secret_val, passphrase=passphrase)]
    elif auth_type == "password" and secret_val:
        kwargs["password"] = secret_val
    return kwargs


async def exec_ssh_command(command: str, profile_id: str | None = None, timeout: float = 15.0) -> tuple[int, str, str]:
    """Run a non-interactive command on the MI9 Ubuntu host via asyncssh."""
    kwargs = resolve_ssh_connection_kwargs(profile_id)
    if kwargs is None:
        raise RuntimeError("Nessun profilo SSH configurato per connettersi all'host")
    async with asyncssh.connect(**kwargs, connect_timeout=5.0) as conn:
        res = await conn.run(command, timeout=timeout)
        return res.exit_status or 0, (res.stdout or ""), (res.stderr or "")
