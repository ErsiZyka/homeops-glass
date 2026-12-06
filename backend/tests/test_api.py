"""Backend API & WebSocket verification suite for MI9 Control."""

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

from app.db import db  # noqa: E402
from app.main import app  # noqa: E402
from app.security import login_rate_limiter  # noqa: E402


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(db, "_override_path", tmp_path / "test_mi9.db")
    monkeypatch.setattr(db, "_initialized_paths", set())
    login_rate_limiter._failures.clear()
    with TestClient(app) as tc:
        yield tc


def _login(client: TestClient) -> None:
    resp = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": "changeme-mi9"},
    )
    assert resp.status_code == 200
    assert resp.json()["authenticated"] is True
    client.headers.update({"X-MI9-CSRF": resp.json()["csrf_token"]})


def test_health_and_auth_guard(client: TestClient) -> None:
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    unauth = client.get("/api/system/overview")
    assert unauth.status_code == 401

    bad = client.post("/api/auth/login", json={"username": "admin", "password": "wrong"})
    assert bad.status_code == 401

    _login(client)
    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["username"] == "admin"

    out = client.post("/api/auth/logout")
    assert out.status_code == 200
    assert client.get("/api/system/overview").status_code == 401


def test_telemetry_and_hardware_checklist(client: TestClient) -> None:
    _login(client)
    snap = client.get("/api/system/overview")
    assert snap.status_code == 200
    body = snap.json()
    assert body["cpu"]["model"] == "AMD Ryzen 5 7640HS"
    assert len(body["cpu"]["per_thread"]) == 12
    assert body["memory"]["total_gb"] == 16.0

    hist = client.get("/api/system/history")
    assert hist.status_code == 200
    assert len(hist.json()["points"]) >= 1

    specs = client.get("/api/system/specs")
    assert specs.status_code == 200
    assert len(specs.json()["checklist"]) == 5

    upd = client.put(
        "/api/system/specs/checklist/ram-type-freq",
        json={"verified": True, "notes": "DDR5 5600 MT/s Dual Channel"},
    )
    assert upd.status_code == 200
    assert upd.json()["verified"] is True
    assert "5600" in upd.json()["notes"]


def test_docker_and_coolify(client: TestClient) -> None:
    _login(client)
    docker_list = client.get("/api/docker/containers")
    assert docker_list.status_code == 200
    containers = docker_list.json()["containers"]
    assert len(containers) >= 5

    cid = containers[0]["id"]
    act = client.post(f"/api/docker/containers/{cid}/restart")
    assert act.status_code == 200

    logs = client.get(f"/api/docker/containers/{cid}/logs")
    assert logs.status_code == 200
    assert isinstance(logs.json()["lines"], list)

    cool = client.get("/api/coolify/overview")
    assert cool.status_code == 200
    resources = cool.json()["resources"]
    assert len(resources) >= 3
    dep = client.post(f"/api/coolify/resources/{resources[0]['uuid']}/deploy")
    assert dep.status_code == 200


def test_agent_registration_and_workloads(client: TestClient) -> None:
    reg = client.post(
        "/api/agent/register",
        headers={"X-MI9-Key": "changeme-agent-key"},
        json={
            "name": "Bot Notifiche Prezzi",
            "slug": "bot-prezzi",
            "type": "telegram_bot",
            "runtime": "docker",
            "path": "/srv/projects/bot-prezzi",
            "url": "https://prezzi.mi9.local",
            "docker_container": "tg-bot-server",
            "description": "Bot deployato automaticamente dall'agente",
        },
    )
    assert reg.status_code == 200
    proj_id = reg.json()["project"]["id"]

    _login(client)
    projects = client.get("/api/projects").json()["projects"]
    assert any(p["slug"] == "bot-prezzi" for p in projects)

    workloads = client.get("/api/workloads").json()["workloads"]
    assert any(w["id"] == "wl-bot-prezzi" for w in workloads)

    run_wl = client.post("/api/workloads/wl-bot-prezzi/restart")
    assert run_wl.status_code == 200

    deleted = client.delete(
        f"/api/projects/{proj_id}",
        headers=step_up_headers(client, "project_delete", proj_id),
    )
    assert deleted.status_code == 200


def test_ai_ops_and_terminal_ws(client: TestClient) -> None:
    _login(client)
    ai = client.get("/api/ai/status")
    assert ai.status_code == 200
    assert ai.json()["memory_budget"]["total_gb"] == 16.0

    prompt = client.post(
        "/api/ai/test",
        json={"model": "qwen2.5:3b-instruct", "prompt": "Test salute MI9"},
    )
    assert prompt.status_code == 200
    assert prompt.json()["response"]

    unload = client.post("/api/ai/unload", json={"model": "qwen2.5:3b-instruct"})
    assert unload.status_code == 200

    ops = client.get("/api/ops/overview")
    assert ops.status_code == 200
    bkp_id = ops.json()["backups"][0]["id"]
    run_bkp = client.post(f"/api/ops/backups/{bkp_id}/run")
    assert run_bkp.status_code == 200

    link = client.post(
        "/api/ops/links",
        json={"name": "Grafana", "url": "http://localhost:3001", "category": "Altro"},
    )
    assert link.status_code == 200
    lid = link.json()["link"]["id"]
    assert client.delete(f"/api/ops/links/{lid}").status_code == 200

    ticket = client.post("/api/auth/ws-ticket", json={"scope": "terminal"}).json()["ticket"]
    with client.websocket_connect(f"/ws/terminal?ticket={ticket}") as ws:
        banner = ws.receive_text()
        assert "MI9" in banner or "mi9" in banner
        ws.send_text("pwd\r")
        chunks = [ws.receive_text() for _ in range(6)]
        out = "".join(chunks)
        assert "/srv/projects" in out
