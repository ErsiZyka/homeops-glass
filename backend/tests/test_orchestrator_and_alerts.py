"""Tests for persistent background runner, APScheduler, alerts engine, and platform snapshots."""

from __future__ import annotations

import os
import sys
import time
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
from app.services import alerts_service  # noqa: E402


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

    monkeypatch.setattr(db, "_override_path", data_dir / "orch_mi9.db")
    monkeypatch.setattr(db, "_initialized_paths", set())
    login_rate_limiter._failures.clear()

    with TestClient(app) as tc:
        login_with_csrf(tc)
        yield tc
    get_settings.cache_clear()


def test_real_background_python_script_lifecycle(client: TestClient, tmp_path: Path) -> None:
    script = tmp_path / "projects" / "worker_loop.py"
    script.write_text(
        "import time, sys\nprint('WORKER_STARTED', flush=True)\ntime.sleep(10)\n",
        encoding="utf-8",
    )

    created = client.post(
        "/api/workloads",
        json={
            "name": "Real BG Worker",
            "category": "python_script",
            "runtime": "script",
            "target": str(script),
            "schedule": "Ogni minuto",
            "schedule_cron": "* * * * *",
            "auto_restart": True,
            "resource_limits": {"mem_mb": 256},
        },
    )
    assert created.status_code == 200
    wid = created.json()["workload"]["id"]

    started = client.post(f"/api/workloads/{wid}/start")
    assert started.status_code == 200
    wl = started.json()["workload"]
    assert wl["status"] == "running"
    assert isinstance(wl["pid"], int) and wl["pid"] > 0

    time.sleep(0.4)
    logs = client.get(f"/api/workloads/{wid}/logs").json()["lines"]
    assert any("WORKER_STARTED" in line for line in logs)

    stopped = client.post(f"/api/workloads/{wid}/stop")
    assert stopped.status_code == 200
    assert stopped.json()["workload"]["status"] == "stopped"


def test_alerts_and_platform_snapshot_restore(client: TestClient) -> None:
    a1 = alerts_service.create_alert("warning", "test", "Alta RAM", "RAM al 90%")
    a2 = alerts_service.create_alert("warning", "test", "Alta RAM", "RAM al 91%")
    assert a1["id"] == a2["id"]  # deduplicated

    listed = client.get("/api/alerts").json()["alerts"]
    assert any(a["id"] == a1["id"] for a in listed)

    ack = client.post(f"/api/alerts/{a1['id']}/ack")
    assert ack.status_code == 200
    assert all(a["id"] != a1["id"] for a in client.get("/api/alerts").json()["alerts"])

    eval_resp = client.post("/api/alerts/evaluate")
    assert eval_resp.status_code == 200

    info = client.get("/api/platform/info").json()
    assert info["version"] == "2.0.0"

    snap = client.post("/api/platform/snapshot").json()
    assert snap["ok"] is True
    snap_name = snap["name"]

    # Restore requires server-side step-up token
    assert client.post("/api/platform/restore", json={"name": snap_name}).status_code == 403
    restored = client.post(
        "/api/platform/restore",
        headers=step_up_headers(client, "platform_restore", "*"),
        json={"name": snap_name},
    )
    assert restored.status_code == 200
    assert restored.json()["restored"] == snap_name
