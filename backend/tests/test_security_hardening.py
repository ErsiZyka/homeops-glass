"""Comprehensive regression tests for advanced security hardening across MI9 Control."""

from __future__ import annotations

import io
import os
import stat
import sys
import tarfile
import time
import zipfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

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
from app.security import login_rate_limiter, step_up_rate_limiter  # noqa: E402
from app.services import ai_service, orchestrator  # noqa: E402
from mcp_server.mi9_mcp_server import build_project_tarball  # noqa: E402


@pytest.fixture()
def sec_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    proj_dir = tmp_path / "projects"
    data_dir = tmp_path / "data"
    proj_dir.mkdir()
    data_dir.mkdir()
    monkeypatch.setenv("PROJECTS_DIR", str(proj_dir))
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("ALLOWED_FILE_ROOTS", "")
    monkeypatch.setenv("SECRET_KEY", "unit-test-super-secret-key-at-least-32-chars")
    monkeypatch.setenv("ADMIN_PASSWORD", "changeme-mi9")
    monkeypatch.setenv("COOLIFY_API_TOKEN", "coolify-top-secret-token")
    monkeypatch.setattr(db, "_override_path", data_dir / "sec_hardening.db")
    monkeypatch.setattr(db, "_initialized_paths", set())
    login_rate_limiter._failures.clear()
    step_up_rate_limiter._failures.clear()
    get_settings.cache_clear()
    with TestClient(app) as tc:
        yield tc, proj_dir, data_dir
    get_settings.cache_clear()


def _create_agent_token(
    client: TestClient,
    name: str,
    scopes: list[str],
    allowed_slugs: list[str] | None = None,
) -> str:
    payload: dict = {"name": name, "scopes": scopes}
    if allowed_slugs is not None:
        payload["allowed_slugs"] = allowed_slugs
    resp = client.post("/api/security/tokens", json=payload)
    assert resp.status_code == 200, resp.text
    return resp.json()["token"]


def test_step_up_csrf_origin_and_jwt_revocation(sec_env) -> None:
    client, proj_dir, _ = sec_env
    csrf = login_with_csrf(client)

    target_file = proj_dir / "demo.txt"
    target_file.write_text("hello", encoding="utf-8")

    # 1. Foreign Origin on cookie-authenticated POST must fail 403
    bad_origin = client.post(
        "/api/files/mkdir",
        headers={"Origin": "https://evil.attacker.invalid", "X-MI9-CSRF": csrf},
        json={"path": str(proj_dir / "evil_dir")},
    )
    assert bad_origin.status_code == 403

    # 2. Missing X-MI9-CSRF on cookie mutation must fail 403
    client_headers_saved = client.headers.pop("X-MI9-CSRF", None)
    no_csrf = client.post("/api/files/mkdir", json={"path": str(proj_dir / "nocsrf_dir")})
    assert no_csrf.status_code == 403
    if client_headers_saved:
        client.headers["X-MI9-CSRF"] = client_headers_saved

    # 3. Deprecated X-MI9-Confirm header must NOT authorize destructive operations
    legacy_del = client.delete(
        f"/api/files/delete?path={target_file}",
        headers={"X-MI9-Confirm": "true"},
    )
    assert legacy_del.status_code == 403
    assert target_file.exists()

    # 4. Wrong password on step-up returns 401
    bad_su = client.post(
        "/api/auth/step-up",
        json={"password": "wrong-password", "action": "file_delete", "resource": str(target_file)},
    )
    assert bad_su.status_code == 401

    # 5. Step-up bound to wrong resource must fail 403
    wrong_res_headers = step_up_headers(client, "file_delete", str(proj_dir / "other.txt"))
    mismatch_del = client.delete(f"/api/files/delete?path={target_file}", headers=wrong_res_headers)
    assert mismatch_del.status_code == 403

    # 6. Correct step-up succeeds once, then replay is rejected (single-use)
    ok_headers = step_up_headers(client, "file_delete", str(target_file))
    ok_del = client.delete(f"/api/files/delete?path={target_file}", headers=ok_headers)
    assert ok_del.status_code == 200
    assert not target_file.exists()

    target_file.write_text("reborn", encoding="utf-8")
    replay_del = client.delete(f"/api/files/delete?path={target_file}", headers=ok_headers)
    assert replay_del.status_code == 403

    # 7. Logout revokes JWT jti immediately
    saved_cookie = client.cookies.get("mi9_session")
    assert saved_cookie
    logout_resp = client.post("/api/auth/logout")
    assert logout_resp.status_code == 200
    client.cookies.set("mi9_session", saved_cookie)
    after_logout = client.get("/api/auth/me")
    assert after_logout.status_code == 401


def test_agent_scope_wildcard_blocked_and_slug_acl_enforced(sec_env) -> None:
    client, _, _ = sec_env
    login_with_csrf(client)

    # Wildcard scope "*" must be rejected
    bad_tok = client.post("/api/security/tokens", json={"name": "wild", "scopes": ["*"]})
    assert bad_tok.status_code == 400

    # Token scoped only to "allowed-app"
    tok = _create_agent_token(
        client,
        name="scoped-bot",
        scopes=["files:write", "env:write", "projects:deploy", "projects:read", "logs:read"],
        allowed_slugs=["allowed-app"],
    )
    client.cookies.clear()
    client.headers.pop("X-MI9-CSRF", None)
    ah = {"X-MI9-Key": tok}

    # Build minimal tarball
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        data = b"print('hi')\n"
        ti = tarfile.TarInfo("app.py")
        ti.size = len(data)
        tf.addfile(ti, io.BytesIO(data))
    tar_bytes = buf.getvalue()

    # Forbidden slug rejected everywhere
    up_denied = client.post(
        "/api/agent/projects/other-app/upload",
        headers=ah,
        data={"version": "v1"},
        files={"file": ("app.tar.gz", tar_bytes, "application/gzip")},
    )
    assert up_denied.status_code == 403

    env_denied = client.put(
        "/api/agent/projects/other-app/env",
        headers=ah,
        json={"env": {"FOO": "bar"}},
    )
    assert env_denied.status_code == 403

    dep_denied = client.post(
        "/api/agent/projects/other-app/deploy",
        headers=ah,
        json={"name": "Other", "runtime": "script", "type": "python_script"},
    )
    assert dep_denied.status_code == 403

    # Allowed slug succeeds on upload
    up_ok = client.post(
        "/api/agent/projects/allowed-app/upload",
        headers=ah,
        data={"version": "v1"},
        files={"file": ("app.tar.gz", tar_bytes, "application/gzip")},
    )
    assert up_ok.status_code == 200


def test_agent_protected_containers_and_sensitive_files_isolation(sec_env) -> None:
    client, proj_dir, data_dir = sec_env
    login_with_csrf(client)
    tok = _create_agent_token(
        client,
        name="docker-and-files-agent",
        scopes=["files:read", "files:write", "docker:control", "logs:read"],
    )
    client.cookies.clear()
    client.headers.pop("X-MI9-CSRF", None)
    ah = {"X-MI9-Key": tok}

    # Agent cannot stop or read logs of protected system containers (demo _MOCK_CONTAINERS)
    stop_dash = client.post("/api/docker/containers/mi9-dashboard/stop", headers=ah)
    assert stop_dash.status_code == 403
    logs_cool = client.get("/api/docker/containers/coolify/logs", headers=ah)
    assert logs_cool.status_code == 403

    # Agent cannot read/write .env, private keys, or backup directory
    env_file = proj_dir / "bot" / ".env"
    env_file.parent.mkdir(parents=True)
    env_file.write_text("SECRET=123\n", encoding="utf-8")

    read_env = client.get(f"/api/files/read?path={env_file}", headers=ah)
    assert read_env.status_code == 403

    write_key = client.put(
        "/api/files/write",
        headers=ah,
        json={"path": str(proj_dir / "bot" / "tls.key"), "content": "PRIVATE"},
    )
    assert write_key.status_code == 403

    bkp_dir = data_dir / "backups"
    bkp_dir.mkdir(parents=True, exist_ok=True)
    read_bkp = client.get(f"/api/files/list?path={bkp_dir}", headers=ah)
    assert read_bkp.status_code == 403


def test_traversal_zip_symlink_size_cap_and_ssrf_blocked(sec_env, monkeypatch: pytest.MonkeyPatch) -> None:
    client, proj_dir, _ = sec_env
    login_with_csrf(client)
    tok = _create_agent_token(
        client,
        name="upload-sec-agent",
        scopes=["files:write", "env:write", "projects:deploy"],
    )
    ah = {"X-MI9-Key": tok}

    # 1. Invalid version string with traversal
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        ti = tarfile.TarInfo("app.py")
        ti.size = 1
        tf.addfile(ti, io.BytesIO(b"\n"))
    bad_ver = client.post(
        "/api/agent/projects/sec-app/upload",
        headers=ah,
        data={"version": "../escape"},
        files={"file": ("app.tar.gz", buf.getvalue(), "application/gzip")},
    )
    assert bad_ver.status_code in {400, 403}

    # 2. ZIP containing symlink entry must be rejected (403)
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w") as zf:
        zi = zipfile.ZipInfo("link.txt")
        zi.create_system = 3
        zi.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(zi, "/etc/passwd")
    bad_zip = client.post(
        "/api/agent/projects/sec-app/upload",
        headers=ah,
        data={"version": "v1"},
        files={"file": ("evil.zip", zbuf.getvalue(), "application/zip")},
    )
    assert bad_zip.status_code == 403

    # 3. Upload size cap enforced with 413
    monkeypatch.setenv("MAX_UPLOAD_MB", "1")
    get_settings.cache_clear()
    too_big = b"A" * (1024 * 1024 + 128)
    big_resp = client.post(
        "/api/agent/projects/sec-app/upload",
        headers=ah,
        data={"version": "v1"},
        files={"file": ("big.tar.gz", too_big, "application/gzip")},
    )
    assert big_resp.status_code == 413
    monkeypatch.delenv("MAX_UPLOAD_MB", raising=False)
    get_settings.cache_clear()

    # 4. SSRF health_url & unsafe javascript: URL blocked
    ok_up = client.post(
        "/api/agent/projects/sec-app/upload",
        headers=ah,
        data={"version": "v1"},
        files={"file": ("app.tar.gz", buf.getvalue(), "application/gzip")},
    )
    assert ok_up.status_code == 200

    for ssrf_url in (
        "http://169.254.169.254/latest/meta-data/",
        "http://127.0.0.1:8088/api/health",
        "http://10.0.0.5:8000/health",
    ):
        dep_ssrf = client.post(
            "/api/agent/projects/sec-app/deploy",
            headers=ah,
            json={
                "name": "Sec App",
                "runtime": "script",
                "type": "python_script",
                "entrypoint": "app.py",
                "health_url": ssrf_url,
            },
        )
        assert dep_ssrf.status_code == 400, f"Expected 400 for {ssrf_url}, got {dep_ssrf.status_code}"

    # 5. Entrypoint traversal blocked
    dep_ep = client.post(
        "/api/agent/projects/sec-app/deploy",
        headers=ah,
        json={
            "name": "Sec App",
            "runtime": "script",
            "type": "python_script",
            "entrypoint": "../../outside.py",
        },
    )
    assert dep_ep.status_code in {400, 403}

    # 6. Unsafe javascript: URL in project url rejected
    dep_xss = client.post(
        "/api/agent/projects/sec-app/deploy",
        headers=ah,
        json={
            "name": "Sec App",
            "runtime": "script",
            "type": "python_script",
            "url": "javascript:alert(1)",
        },
    )
    assert dep_xss.status_code == 400

    # 7. SPA fallback path traversal cannot read repo files
    spa_trav = client.get("/..%2fbackend/app/config.py")
    assert spa_trav.status_code in {200, 403, 404}
    assert "class Settings" not in spa_trav.text


def test_orchestrator_env_isolation_and_tarball_filtering(sec_env, tmp_path: Path) -> None:
    client, proj_dir, _ = sec_env
    login_with_csrf(client)
    tok = _create_agent_token(
        client,
        name="env-iso-agent",
        scopes=["files:write", "env:write", "projects:deploy", "logs:read"],
    )
    ah = {"X-MI9-Key": tok}

    # Verify build_project_tarball excludes .env, node_modules, .venv, symlinks and has NO duplicate paths
    src = tmp_path / "src_tar_check"
    src.mkdir()
    (src / "main.py").write_text(
        "import os, time\n"
        "print('HAS_SECRET_KEY=', 'SECRET_KEY' in os.environ, flush=True)\n"
        "print('HAS_COOLIFY=', 'COOLIFY_API_TOKEN' in os.environ, flush=True)\n"
        "print('APP_VAR=', os.environ.get('MY_APP_VAR', ''), flush=True)\n"
        "time.sleep(2)\n",
        encoding="utf-8",
    )
    (src / ".env").write_text("LEAK=should-not-pack\n", encoding="utf-8")
    nm = src / "node_modules" / "pkg"
    nm.mkdir(parents=True)
    (nm / "index.js").write_text("module.exports={};", encoding="utf-8")

    tar_bytes = build_project_tarball(src)
    with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:gz") as tf:
        names = [m.name for m in tf.getmembers()]
        assert len(names) == len(set(names)), f"Duplicate entries in tarball: {names}"
        assert "main.py" in names
        assert ".env" not in names
        assert not any("node_modules" in n for n in names)

    up = client.post(
        "/api/agent/projects/env-iso/upload",
        headers=ah,
        data={"version": "v1"},
        files={"file": ("env-iso.tar.gz", tar_bytes, "application/gzip")},
    )
    assert up.status_code == 200

    env_resp = client.put(
        "/api/agent/projects/env-iso/env",
        headers=ah,
        json={"env": {"MY_APP_VAR": "safe-value-42"}},
    )
    assert env_resp.status_code == 200

    dep = client.post(
        "/api/agent/projects/env-iso/deploy",
        headers=ah,
        json={
            "name": "Env Iso",
            "runtime": "script",
            "type": "python_script",
            "entrypoint": "main.py",
        },
    )
    assert dep.status_code == 200, dep.text

    try:
        deadline = time.time() + 4.0
        joined = ""
        while time.time() < deadline:
            logs = client.get("/api/agent/projects/env-iso/logs", headers=ah)
            joined = "\n".join(logs.json().get("lines", []))
            if "APP_VAR=" in joined:
                break
            time.sleep(0.25)
        assert "HAS_SECRET_KEY= False" in joined
        assert "HAS_COOLIFY= False" in joined
        assert "APP_VAR= safe-value-42" in joined
    finally:
        orchestrator.stop_background_script("wl-env-iso")


@pytest.mark.anyio
async def test_ai_service_live_mode_never_fakes_response_on_ollama_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEMO_MODE", "false")
    get_settings.cache_clear()
    try:
        mock_resp = MagicMock()
        mock_resp.status_code = 500
        mock_resp.json.return_value = {"error": "model failed"}

        class _FakeClient:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

            async def post(self, *args, **kwargs):
                return mock_resp

        monkeypatch.setattr(ai_service.httpx, "AsyncClient", _FakeClient)
        with pytest.raises(RuntimeError):
            await ai_service.test_prompt("qwen2.5:3b-instruct", "Ciao")
    finally:
        monkeypatch.setenv("DEMO_MODE", "true")
        get_settings.cache_clear()
