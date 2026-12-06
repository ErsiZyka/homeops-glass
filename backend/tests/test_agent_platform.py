"""End-to-end tests for autonomous AI agent workflow, MCP server tools, versioning, and rollback."""

from __future__ import annotations

import io
import os
import sys
import tarfile
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from conftest import login_with_csrf, step_up_headers  # noqa: E402

os.environ.setdefault("DEMO_MODE", "true")

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent
for p in (str(BACKEND_DIR), str(REPO_ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from app.config import get_settings  # noqa: E402
from app.db import db  # noqa: E402
from app.main import app  # noqa: E402
from app.security import login_rate_limiter  # noqa: E402
from app.services import orchestrator  # noqa: E402
from mcp_server.mi9_mcp_server import (  # noqa: E402
    build_project_tarball,
    inspect_local_project,
    mcp as mi9_mcp,
)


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

    monkeypatch.setattr(db, "_override_path", data_dir / "agent_mi9.db")
    monkeypatch.setattr(db, "_initialized_paths", set())
    login_rate_limiter._failures.clear()

    with TestClient(app) as tc:
        yield tc
    orchestrator.shutdown_scheduler()
    get_settings.cache_clear()


def test_mcp_server_tool_registry_and_local_analyzer(tmp_path: Path) -> None:
    sample = tmp_path / "my-bot"
    sample.mkdir()
    (sample / "requirements.txt").write_text("aiogram==3.15.0\n", encoding="utf-8")
    (sample / "bot.py").write_text("print('hi')\n", encoding="utf-8")

    info = inspect_local_project(sample)
    assert info["has_requirements"] is True
    assert info["recommended_runtime"] == "script"

    # Verify all 13 MCP tools are registered on MCPServer instance
    tool_names = set(mi9_mcp._tool_manager._tools.keys())
    assert {
        "mi9_get_server_profile",
        "mi9_analyze_local_project",
        "mi9_upload_project",
        "mi9_set_project_env",
        "mi9_deploy_project",
        "mi9_rollback_project",
        "mi9_list_projects",
        "mi9_get_project_status",
        "mi9_get_project_logs",
        "mi9_list_coolify",
        "mi9_coolify_action",
        "mi9_list_docker",
        "mi9_list_alerts",
    }.issubset(tool_names)


def test_full_autonomous_agent_deploy_and_rollback(client: TestClient, tmp_path: Path) -> None:
    # 1. Admin logs in and issues a scoped revocable agent token
    login_with_csrf(client)
    scopes = client.get("/api/security/scopes").json()["scopes"]
    assert "projects:deploy" in scopes

    tok_resp = client.post(
        "/api/security/tokens",
        json={
            "name": "codex-deployer",
            "scopes": [
                "server:read",
                "files:write",
                "env:write",
                "projects:read",
                "projects:deploy",
                "projects:rollback",
                "logs:read",
            ],
        },
    )
    assert tok_resp.status_code == 200
    raw_token = tok_resp.json()["token"]
    token_id = tok_resp.json()["meta"]["id"]
    client.cookies.clear()
    client.headers.pop("X-MI9-CSRF", None)

    headers = {"X-MI9-Key": raw_token}

    # 2. Agent inspects MI9 server profile
    prof = client.get("/api/agent/server-profile", headers=headers)
    assert prof.status_code == 200
    assert "occupied_ports" in prof.json()
    assert prof.json()["resources"]["ram_total_gb"] > 0

    # 3. Create local project v1 (minimal stdlib test bot) and pack via MCP tarball helper
    local_src = tmp_path / "src_bot"
    local_src.mkdir()
    (local_src / "bot.py").write_text(
        "import os, time\nprint('BOT_V1_BOOT', os.environ.get('BOT_MODE', ''), flush=True)\ntime.sleep(8)\n",
        encoding="utf-8",
    )
    tar_v1 = build_project_tarball(local_src)

    # Zip-slip archive must be rejected with 403
    bad_buf = io.BytesIO()
    with tarfile.open(fileobj=bad_buf, mode="w:gz") as tf:
        ti = tarfile.TarInfo("../../evil.txt")
        ti.size = 4
        tf.addfile(ti, io.BytesIO(b"evil"))
    bad_up = client.post(
        "/api/agent/projects/smart-bot/upload",
        headers=headers,
        data={"version": "v1"},
        files={"file": ("evil.tar.gz", bad_buf.getvalue(), "application/gzip")},
    )
    assert bad_up.status_code == 403

    # Upload v1
    up1 = client.post(
        "/api/agent/projects/smart-bot/upload",
        headers=headers,
        data={"version": "v1"},
        files={"file": ("smart-bot.tar.gz", tar_v1, "application/gzip")},
    )
    assert up1.status_code == 200
    assert up1.json()["analysis"]["detected_type"] == "python_script"

    # 4. Configure encrypted .env
    env_resp = client.put(
        "/api/agent/projects/smart-bot/env",
        headers=headers,
        json={"env": {"BOT_MODE": "prod-v1", "SECRET_TOKEN": "tok-123"}},
    )
    assert env_resp.status_code == 200

    # 5. Deploy v1
    dep1 = client.post(
        "/api/agent/projects/smart-bot/deploy",
        headers=headers,
        json={"name": "Smart Bot", "version": "v1", "resource_limits": {"mem_mb": 256}},
    )
    assert dep1.status_code == 200
    assert dep1.json()["project"]["version"] == "v1"

    time.sleep(0.4)
    logs1 = client.get("/api/agent/projects/smart-bot/logs", headers=headers).json()["lines"]
    assert any("BOT_V1_BOOT prod-v1" in line for line in logs1)

    # 6. Upload & deploy v2, then rollback to v1
    (local_src / "bot.py").write_text(
        "import time\nprint('BOT_V2_BOOT', flush=True)\ntime.sleep(8)\n",
        encoding="utf-8",
    )
    tar_v2 = build_project_tarball(local_src)
    assert client.post(
        "/api/agent/projects/smart-bot/upload",
        headers=headers,
        data={"version": "v2"},
        files={"file": ("smart-bot.tar.gz", tar_v2, "application/gzip")},
    ).status_code == 200

    dep2 = client.post(
        "/api/agent/projects/smart-bot/deploy",
        headers=headers,
        json={"name": "Smart Bot", "version": "v2"},
    )
    assert dep2.status_code == 200
    assert dep2.json()["project"]["version"] == "v2"
    assert dep2.json()["project"]["previous_version"] == "v1"

    rb = client.post("/api/agent/projects/smart-bot/rollback", headers=headers, json={})
    assert rb.status_code == 200
    assert rb.json()["project"]["version"] == "v1"

    # Stop background bot cleanly
    orchestrator.stop_background_script("wl-smart-bot")

    # 7. Admin verifies audit log & revokes token -> subsequent agent call fails 401
    login_with_csrf(client)
    audits = client.get("/api/security/audit", params={"actor": "codex-deployer"}).json()["logs"]
    actions = {a["action"] for a in audits}
    assert {"agent_server_profile", "agent_upload", "agent_env_set", "agent_deploy", "agent_rollback"}.issubset(actions)

    assert client.delete(
        f"/api/security/tokens/{token_id}",
        headers=step_up_headers(client, "token_revoke", token_id),
    ).status_code == 200
    client.cookies.clear()
    client.headers.pop("X-MI9-CSRF", None)
    assert client.get("/api/agent/server-profile", headers=headers).status_code == 401
