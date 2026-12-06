"""Tests for SQLite persistence, security hardening, audit log, and safe backup/restore."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from conftest import login_with_csrf, step_up_headers  # noqa: E402

os.environ.setdefault("DEMO_MODE", "true")

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import Settings  # noqa: E402
from app.db import db  # noqa: E402
from app.main import app  # noqa: E402
from app.security import (  # noqa: E402
    decrypt_secret_dict,
    encrypt_secret_dict,
    generate_agent_token,
    hash_password,
    login_rate_limiter,
    verify_password,
)


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(db, "_override_path", tmp_path / "sec_mi9.db")
    monkeypatch.setattr(db, "_initialized_paths", set())
    login_rate_limiter._failures.clear()
    with TestClient(app) as tc:
        yield tc


def test_scrypt_and_fernet_encryption() -> None:
    h = hash_password("super-secret-mi9")
    assert h.startswith("scrypt$")
    cfg = Settings(admin_password_hash=h, secret_key="a" * 32)
    assert verify_password("super-secret-mi9", cfg) is True
    assert verify_password("wrong", cfg) is False

    token = encrypt_secret_dict({"BOT_TOKEN": "12345:abc", "DB_PASS": "xyz"}, cfg)
    assert "12345:abc" not in token
    assert decrypt_secret_dict(token, cfg) == {"BOT_TOKEN": "12345:abc", "DB_PASS": "xyz"}


def test_fail_closed_in_production() -> None:
    bad_cfg = Settings(demo_mode="false")
    with pytest.raises(RuntimeError, match="modalità produzione/live"):
        bad_cfg.validate_production_security()

    good_cfg = Settings(
        demo_mode="false",
        admin_password_hash=hash_password("StrongMI9Pass!"),
        secret_key="x" * 40,
        agent_api_key="prod-agent-key-999",
    )
    good_cfg.validate_production_security()


def test_login_rate_limit_and_audit_log(client: TestClient) -> None:
    for _ in range(10):
        resp = client.post("/api/auth/login", json={"username": "admin", "password": "bad"})
        assert resp.status_code == 401
    blocked = client.post("/api/auth/login", json={"username": "admin", "password": "bad"})
    assert blocked.status_code == 429

    login_rate_limiter._failures.clear()
    ok = client.post("/api/auth/login", json={"username": "admin", "password": "changeme-mi9"})
    assert ok.status_code == 200

    audits = db.list_audit_logs(limit=20)
    assert any(a["action"] == "login" and a["status"] == "ok" for a in audits)
    assert any(a["action"] == "login" and a["status"] == "failed" for a in audits)


def test_scoped_revocable_agent_tokens(client: TestClient) -> None:
    raw, tok_hash, prefix = generate_agent_token()
    created = db.create_agent_token("codex-agent", tok_hash, prefix, ["projects:read"])

    # Has projects:read -> allowed
    r_ok = client.get("/api/projects", headers={"X-MI9-Key": raw})
    assert r_ok.status_code == 200

    # Lacks projects:deploy -> 403 Forbidden
    r_denied = client.post(
        "/api/agent/register",
        headers={"X-MI9-Key": raw},
        json={"name": "Blocked App", "type": "web", "runtime": "docker"},
    )
    assert r_denied.status_code == 403

    # Revoke -> 401 Unauthorized
    assert db.revoke_agent_token(created["id"]) is True
    r_revoked = client.get("/api/projects", headers={"X-MI9-Key": raw})
    assert r_revoked.status_code == 401


def test_ws_ticket_single_use_and_no_jwt_query(client: TestClient) -> None:
    login_with_csrf(client)
    ticket = client.post("/api/auth/ws-ticket", json={"scope": "terminal"}).json()["ticket"]
    assert ticket

    # Clear cookie to prove ticket alone works once
    client.cookies.clear()
    client.headers.pop("X-MI9-CSRF", None)
    with client.websocket_connect(f"/ws/terminal?ticket={ticket}") as ws:
        assert "MI9" in ws.receive_text()

    # Reusing same single-use ticket must fail
    with pytest.raises(Exception):
        with client.websocket_connect(f"/ws/terminal?ticket={ticket}"):
            pass


def test_sqlite_backup_and_confirmed_restore(client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    from app.config import get_settings

    get_settings.cache_clear()
    login_with_csrf(client)

    run_resp = client.post("/api/ops/backups/bkp-coolify/run")
    assert run_resp.status_code == 200
    assert run_resp.json()["backup"]["last_status"] == "success"

    # Without X-MI9-StepUp-Token -> 403
    no_conf = client.post("/api/ops/backups/bkp-coolify/restore")
    assert no_conf.status_code == 403

    # With server-side step-up token -> 200
    ok_conf = client.post(
        "/api/ops/backups/bkp-coolify/restore",
        headers=step_up_headers(client, "backup_restore", "bkp-coolify"),
    )
    assert ok_conf.status_code == 200
    assert ok_conf.json()["ok"] is True
    get_settings.cache_clear()
