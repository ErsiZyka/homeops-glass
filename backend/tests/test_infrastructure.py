"""Tests for File Manager confinement, Coolify API, SSH profiles, and Processes/Systemd."""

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

from app.config import get_settings  # noqa: E402
from app.db import db  # noqa: E402
from app.main import app  # noqa: E402
from app.security import login_rate_limiter  # noqa: E402
from app.services import system_monitor  # noqa: E402


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    proj_dir = tmp_path / "projects"
    data_dir = tmp_path / "data"
    proj_dir.mkdir()
    data_dir.mkdir()
    monkeypatch.setenv("PROJECTS_DIR", str(proj_dir))
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("ALLOWED_FILE_ROOTS", str(proj_dir))
    get_settings.cache_clear()

    monkeypatch.setattr(db, "_override_path", data_dir / "infra_mi9.db")
    monkeypatch.setattr(db, "_initialized_paths", set())
    login_rate_limiter._failures.clear()

    with TestClient(app) as tc:
        login_with_csrf(tc)
        yield tc
    get_settings.cache_clear()


def test_file_manager_crud_and_jail(client: TestClient, tmp_path: Path) -> None:
    proj_root = tmp_path / "projects"

    roots = client.get("/api/files/roots").json()["roots"]
    assert len(roots) == 1

    # Path traversal blocked -> 403
    trav = client.get("/api/files/list", params={"path": str(proj_root.parent)})
    assert trav.status_code == 403
    trav2 = client.get("/api/files/read", params={"path": "../../etc/passwd"})
    assert trav2.status_code == 403

    # Mkdir, write, read, upload, download
    mk = client.post("/api/files/mkdir", json={"path": "demo-app"})
    assert mk.status_code == 200

    wr = client.put("/api/files/write", json={"path": "demo-app/.env", "content": "PORT=3000\n"})
    assert wr.status_code == 200

    rd = client.get("/api/files/read", params={"path": "demo-app/.env"})
    assert rd.status_code == 200
    assert "PORT=3000" in rd.json()["content"]

    up = client.post(
        "/api/files/upload",
        data={"directory": "demo-app"},
        files={"file": ("hello.txt", b"ciao mi9", "text/plain")},
    )
    assert up.status_code == 200

    dl = client.get("/api/files/download", params={"path": "demo-app/hello.txt"})
    assert dl.status_code == 200
    assert dl.content == b"ciao mi9"

    # Delete requires step-up token
    no_conf = client.delete("/api/files/delete", params={"path": "demo-app/hello.txt"})
    assert no_conf.status_code == 403
    ok_del = client.delete(
        "/api/files/delete",
        params={"path": "demo-app/hello.txt"},
        headers=step_up_headers(client, "file_delete", "demo-app/hello.txt"),
    )
    assert ok_del.status_code == 200


def test_coolify_databases_logs_envs_and_provisioning(client: TestClient) -> None:
    ov = client.get("/api/coolify/overview").json()
    kinds = {r["kind"] for r in ov["resources"]}
    assert {"application", "service", "database"}.issubset(kinds)

    logs = client.get("/api/coolify/resources/app-portfolio-web/logs").json()
    assert len(logs["lines"]) >= 1

    envs_before = client.get("/api/coolify/resources/app-portfolio-web/envs").json()["envs"]
    assert any(e["key"] == "PORT" for e in envs_before)

    set_env = client.post(
        "/api/coolify/resources/app-portfolio-web/envs",
        json={"key": "LOG_LEVEL", "value": "info"},
    )
    assert set_env.status_code == 200

    deps = client.get("/api/coolify/deployments").json()["deployments"]
    assert len(deps) >= 1

    created = client.post(
        "/api/coolify/applications",
        json={"name": "mi9-blog", "git_repository": "github.com/user/blog", "domains": "https://blog.mi9.local"},
    )
    assert created.status_code == 200
    assert created.json()["name"] == "mi9-blog"


def test_ssh_profiles_and_processes_guard(client: TestClient) -> None:
    prof = client.post(
        "/api/ssh/profiles",
        json={
            "name": "MI9 Host LAN",
            "host": "192.168.1.50",
            "port": 22,
            "username": "ubuntu",
            "auth_type": "password",
            "secret": "my-ssh-pass",
        },
    )
    assert prof.status_code == 200
    pid = prof.json()["profile"]["id"]
    listed = client.get("/api/ssh/profiles").json()["profiles"]
    assert any(p["id"] == pid for p in listed)
    assert "secret" not in str(listed)

    ssh_test = client.post(f"/api/ssh/profiles/{pid}/test")
    assert ssh_test.status_code == 200
    assert ssh_test.json()["ok"] is True
    assert client.post("/api/ssh/profiles/does-not-exist/test").status_code == 404

    assert client.delete(
        f"/api/ssh/profiles/{pid}",
        headers=step_up_headers(client, "ssh_profile_delete", pid),
    ).status_code == 200

    procs = client.get("/api/processes").json()["processes"]
    assert len(procs) >= 1

    # Protected PID 1 must be 403 even with step-up token
    kill_init = client.post(
        "/api/processes/1/signal",
        headers=step_up_headers(client, "process_signal", "1"),
        json={"signal": "SIGTERM"},
    )
    assert kill_init.status_code == 403

    svcs = client.get("/api/services/systemd").json()
    assert svcs["available"] is True
    assert len(svcs["services"]) >= 1
    svc_logs = client.get("/api/services/systemd/docker.service/logs").json()
    assert len(svc_logs["lines"]) >= 1


def test_backup_job_crud_project_env_editor_and_live_specs(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1. Invalid cron rejected 400
    bad_bkp = client.post(
        "/api/ops/backups",
        json={
            "name": "Bad Cron Backup",
            "database_type": "sqlite",
            "strategy": "sqlite_platform",
            "schedule_cron": "not a cron",
        },
    )
    assert bad_bkp.status_code == 400

    # 2. Valid backup creation + step-up deletion guard
    ok_bkp = client.post(
        "/api/ops/backups",
        json={
            "name": "Nightly SQLite Backup",
            "database_type": "sqlite",
            "strategy": "sqlite_platform",
            "schedule_cron": "0 3 * * *",
            "retention_days": 7,
        },
    )
    assert ok_bkp.status_code == 200
    job_id = ok_bkp.json()["backup"]["id"]

    # Delete without step-up rejected 403
    assert client.delete(f"/api/ops/backups/{job_id}").status_code == 403
    del_ok = client.delete(
        f"/api/ops/backups/{job_id}",
        headers=step_up_headers(client, "backup_delete", job_id),
    )
    assert del_ok.status_code == 200
    assert del_ok.json()["deleted"] is True

    # 3. Admin project .env viewer & editor (strictly admin cookie, not agent keys)
    reg = client.post(
        "/api/agent/register",
        headers={"X-MI9-Key": "changeme-agent-key"},
        json={
            "name": "Env Editor App",
            "slug": "env-editor-app",
            "type": "api",
            "runtime": "script",
        },
    )
    assert reg.status_code == 200

    put_env = client.put(
        "/api/projects/env-editor-app/env",
        json={"env": {"API_SECRET": "top-secret-xyz", "PORT": "9090"}},
    )
    assert put_env.status_code == 200
    assert put_env.json()["keys_count"] == 2

    get_env = client.get("/api/projects/env-editor-app/env")
    assert get_env.status_code == 200
    items = {item["key"]: item["value"] for item in get_env.json()["env"]}
    assert items == {"API_SECRET": "top-secret-xyz", "PORT": "9090"}
    assert client.get("/api/projects/unknown-slug/env").status_code == 404

    # Agent key cannot read decrypted admin .env endpoint without session cookie
    saved_csrf = client.headers.pop("X-MI9-CSRF", None)
    saved_cookies = dict(client.cookies)
    client.cookies.clear()
    agent_denied = client.get(
        "/api/projects/env-editor-app/env",
        headers={"X-MI9-Key": "changeme-agent-key"},
    )
    assert agent_denied.status_code == 401
    for k, v in saved_cookies.items():
        client.cookies.set(k, v)
    if saved_csrf:
        client.headers["X-MI9-CSRF"] = saved_csrf

    # 4. Dynamic hardware specs when DEMO_MODE=false reflect real host instead of hardcoded MI9
    monkeypatch.setenv("DEMO_MODE", "false")
    get_settings.cache_clear()
    try:
        live_specs = system_monitor.get_hardware_specs()
        comp_names = {row["component"]: row["spec"] for row in live_specs["specs"]}
        assert "Hostname" in comp_names
        assert "RAM Totale" in comp_names
        assert "Modello" not in comp_names  # Only in demo MI9_SPEC_ROWS
    finally:
        monkeypatch.setenv("DEMO_MODE", "true")
        get_settings.cache_clear()
